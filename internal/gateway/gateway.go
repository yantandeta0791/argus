package gateway

import (
	"bytes"
	"context"
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/yantandeta0791/argus/internal/audit"
	"github.com/yantandeta0791/argus/internal/config"
	"github.com/yantandeta0791/argus/internal/policy"
	"maps"
	"math"
	"net/http"
	"os"
	"regexp"
	"slices"
	"sync"
	"time"
)

type Session struct {
	ID, CallerID, Role, Provenance string
	HopDepth                       int
}

func (s Session) Delegate(child string) Session {
	s.CallerID = child
	s.Role = ""
	s.HopDepth++
	return s
}
func ID() string { var b [16]byte; rand.Read(b[:]); return hex.EncodeToString(b[:]) }

type CallHandle struct {
	event   audit.Event
	created time.Time
}

func (h *CallHandle) Expired() bool { return time.Since(h.created) > time.Hour }

func (h *CallHandle) Metadata() audit.Event { return h.event }

type Denied string

func (d Denied) Error() string { return "blocked by " + string(d) }

var ErrHandle = errors.New("invalid or consumed handle")

type attempt struct {
	at   time.Time
	tool string
}
type baseline struct {
	at      time.Time
	samples []float64
}

const capacity = 8192

func (g *SecurityGateway) Record(e audit.Event) error {
	e.PolicyFingerprint = g.fp
	return g.log.Write(e)
}
func (g *SecurityGateway) prune(now time.Time) {
	if now.Before(g.sweep) {
		return
	}
	g.sweep = now.Add(time.Minute)
	for id, at := range g.started {
		if now.Sub(at) > 24*time.Hour && g.order[id] == nil {
			delete(g.started, id)
			delete(g.taint, id)
		}
	}
	for h, at := range g.active {
		if now.Sub(at) > time.Hour {
			delete(g.active, h)
		}
	}
	for k, w := range g.windows {
		if len(w) == 0 || now.Sub(w[len(w)-1].at) > time.Duration(g.c.Limits.Burst.Window)*time.Second {
			delete(g.windows, k)
		}
	}
	for k, b := range g.sizes {
		if now.Sub(b.at) > time.Hour {
			delete(g.sizes, k)
		}
	}
}

type SecurityGateway struct {
	c        config.Config
	log      audit.Sink
	fp       string
	pool     chan struct{}
	mu       sync.Mutex
	order    map[string]chan struct{}
	patterns []*regexp.Regexp
	sweep    time.Time
	started  map[string]time.Time
	active   map[*CallHandle]time.Time
	taint    map[string]string
	windows  map[string][]attempt
	sizes    map[[2]string]baseline
}

func New(c config.Config, l audit.Sink) *SecurityGateway {
	var patterns []*regexp.Regexp
	for _, p := range c.Secrets.Patterns {
		patterns = append(patterns, regexp.MustCompile(p))
	}
	return &SecurityGateway{patterns: patterns, order: map[string]chan struct{}{}, started: map[string]time.Time{}, c: c, log: l, fp: c.PolicyFingerprint(), pool: make(chan struct{}, c.Hitl.Workers), active: map[*CallHandle]time.Time{}, taint: map[string]string{}, windows: map[string][]attempt{}, sizes: map[[2]string]baseline{}}
}

// Sequence state transitions and their audit records per session. The state
// mutex is released before waiting for a previous transition or writing.
func (g *SecurityGateway) transition(id string) func() {
	g.mu.Lock()
	prev := g.order[id]
	done := make(chan struct{})
	g.order[id] = done
	g.mu.Unlock()
	if prev != nil {
		<-prev
	}
	return func() {
		g.mu.Lock()
		if g.order[id] == done {
			delete(g.order, id)
		}
		g.mu.Unlock()
		close(done)
	}
}
func (g *SecurityGateway) StartSession(s Session) error {
	end := g.transition(s.ID)
	defer end()
	return g.start(s)
}
func (g *SecurityGateway) CloseSession(id string) {
	if id == "" {
		return
	}
	end := g.transition(id)
	defer end()
	g.mu.Lock()
	delete(g.started, id)
	delete(g.taint, id)
	delete(g.windows, "session:"+id)
	for h := range g.active {
		if h.event.SessionID == id {
			delete(g.active, h)
		}
	}
	g.mu.Unlock()
}
func (g *SecurityGateway) start(s Session) error {
	g.mu.Lock()
	now := time.Now()
	g.prune(now)
	_, exists := g.started[s.ID]
	if !exists && len(g.started) >= capacity {
		g.mu.Unlock()
		return Denied("capacity")
	}
	g.started[s.ID] = now
	g.mu.Unlock()
	if exists {
		return nil
	}
	if err := g.log.Write(audit.Event{Event: "session_started", SessionID: s.ID, CallerID: s.CallerID, RequestedRole: s.Role, HopDepth: s.HopDepth, DeclaredProvenance: s.Provenance, PolicyFingerprint: g.fp, PolicyMode: g.c.Policy.Mode}); err != nil {
		g.mu.Lock()
		delete(g.started, s.ID)
		g.mu.Unlock()
		return err
	}
	return nil
}
func (g *SecurityGateway) burst(s Session, tool string) bool {
	b := g.c.Limits.Burst
	if b == nil {
		return true
	}
	key := "caller:" + s.CallerID
	if s.CallerID == "" {
		key = "session:" + s.ID
	}
	now := time.Now()
	cut := now.Add(-time.Duration(b.Window) * time.Second)
	w := g.windows[key]
	if w == nil && len(g.windows) >= capacity {
		return false
	}
	for len(w) > 0 && !w[0].at.After(cut) {
		w = w[1:]
	}
	seen := map[string]bool{tool: true}
	for _, a := range w {
		seen[a.tool] = true
	}
	ok := len(w) < b.Calls && len(seen) <= b.Distinct
	if ok || b.Mode == "shadow" || g.c.Policy.Mode == "shadow" {
		w = append(w, attempt{now, tool})
		if len(w) > b.Calls {
			w = w[1:]
		}
	}
	g.windows[key] = w
	return ok
}
func (g *SecurityGateway) approve(ctx context.Context, e audit.Event, input any) bool {
	select {
	case g.pool <- struct{}{}:
	default:
		return false
	}
	defer func() { <-g.pool }()
	h := g.c.Hitl
	key := os.Getenv(h.Secret)
	if key == "" {
		return false
	}
	raw, err := json.Marshal(input)
	if err != nil {
		return false
	}
	safe, err := scan(input, true, g.patterns, false)
	if err != nil {
		return false
	}
	b, err := json.Marshal(struct {
		audit.Event
		Input  any    `json:"tool_input"`
		Digest string `json:"input_sha256"`
	}{e, safe, fmt.Sprintf("%x", sha256.Sum256(raw))})
	if err != nil {
		return false
	}
	mac := hmac.New(sha256.New, []byte(key))
	mac.Write(b)
	req, err := http.NewRequestWithContext(ctx, "POST", h.URL, bytes.NewReader(b))
	if err != nil {
		return false
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("X-Argus-Signature", "sha256="+hex.EncodeToString(mac.Sum(nil)))
	client := http.Client{Timeout: time.Duration(h.Timeout) * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	resp, err := client.Do(req)
	if err != nil {
		return false
	}
	defer resp.Body.Close()
	var a struct {
		Approved bool
		Decision string
	}
	return resp.StatusCode == 200 && json.NewDecoder(resp.Body).Decode(&a) == nil && (a.Decision == "approve" || a.Decision == "" && a.Approved)
}
func (g *SecurityGateway) ClearTaint(ctx context.Context, id, actor, reason string) error {
	if actor == "" || reason == "" {
		return Denied("clear")
	}
	end := g.transition(id)
	defer end()
	g.mu.Lock()
	source := g.taint[id]
	g.mu.Unlock()
	if err := g.log.Write(audit.Event{Event: "taint_cleared", SessionID: id, Actor: actor, Reason: reason, TaintSourceCallID: source, PolicyFingerprint: g.fp}); err != nil {
		return err
	}
	g.mu.Lock()
	defer g.mu.Unlock()
	if g.taint[id] == source {
		delete(g.taint, id)
	}
	return nil
}
func (g *SecurityGateway) BeginCall(ctx context.Context, s Session, name string, input any) (*CallHandle, error) {
	x, n, err := normalize(input)
	if err != nil {
		return nil, err
	}
	c := g.c
	e := audit.Event{Event: "call_requested", SessionID: s.ID, CallID: ID(), CallerID: s.CallerID, RequestedRole: s.Role, ToolName: name, InputBytes: n, DeclaredProvenance: s.Provenance, HopDepth: s.HopDepth, MaxDelegationDepth: c.Depth, PolicyFingerprint: g.fp, PolicyMode: c.Policy.Mode}
	end := g.transition(s.ID)
	if err := g.start(s); err != nil {
		end()
		return nil, err
	}
	g.mu.Lock()
	if s.Provenance == "untrusted_retrieval" {
		g.taint[s.ID] = e.CallID
	}
	e.TaintSourceCallID = g.taint[s.ID]
	e.Tainted = e.TaintSourceCallID != ""
	g.mu.Unlock()
	d := policy.Evaluate(policy.Request{Caller: s.CallerID, Role: s.Role, Tool: name, Depth: s.HopDepth, Provenance: s.Provenance, Tainted: e.Tainted}, c)
	e.EffectiveRole = d.Role
	e.IdentitySource = d.Source
	err = g.log.Write(e)
	end()
	if err != nil {
		return nil, err
	}
	g.mu.Lock()
	within := g.burst(s, name)
	g.mu.Unlock()
	t := c.Tools[name]
	decisions := map[string]string{}
	for _, gate := range []string{"identity", "burst", "provenance", "permission", "egress", "hitl"} {
		ok := true
		shadow := c.Policy.Mode == "shadow"
		switch gate {
		case "identity":
			ok = d.Identity && s.ID != "" && name != ""
			shadow = false
		case "burst":
			ok = within
			shadow = shadow || c.Limits.Burst != nil && c.Limits.Burst.Mode == "shadow"
		case "provenance":
			ok = d.Provenance
		case "permission":
			ok = d.Permission
		case "egress":
			if c.Egress.Enforce {
				ok = t.Egress != nil || len(t.Args) > 0
				m, _ := x.(map[string]any)
				for _, k := range t.Args {
					v, _ := m[k].(string)
					host := config.Host(v)
					ok = ok && slices.Contains(c.Egress.Allowlist, host)
					if hosts, has := t.Egress.([]any); has {
						ok = ok && slices.Contains(hosts, any(host))
					}
				}
			}
		case "hitl":
			shadow = false
			if t.Approval {
				ok = g.approve(ctx, e, x)
			}
		}
		a := e
		a.Event = "gate_decision"
		a.Gate = gate
		a.Outcome = "allow"
		if !ok {
			a.Outcome = "block"
			if shadow {
				a.Outcome = "would_block"
			}
		}
		decisions[gate] = a.Outcome
		if ok && gate != "hitl" {
			continue
		}
		if ok {
			a.Gate = "all"
		}
		a.Decisions = maps.Clone(decisions)
		if err = g.log.Write(a); err != nil {
			return nil, err
		}
		if !ok && !shadow {
			return nil, Denied(gate)
		}
	}
	if ctx.Err() != nil {
		return nil, ctx.Err()
	}
	h := &CallHandle{e, time.Now()}
	g.mu.Lock()
	if len(g.active) >= capacity {
		g.mu.Unlock()
		return nil, Denied("capacity")
	}
	g.active[h] = time.Now()
	g.mu.Unlock()
	return h, nil
}
func (g *SecurityGateway) finish(h *CallHandle, x any, failed bool) (any, error) {
	g.mu.Lock()
	if time.Since(g.active[h]) > time.Hour {
		delete(g.active, h)
		g.mu.Unlock()
		return nil, ErrHandle
	}
	delete(g.active, h)
	g.mu.Unlock()
	end := g.transition(h.event.SessionID)
	defer end()
	g.mu.Lock()
	e := h.event
	t := g.c.Tools[e.ToolName]
	if t.OutputTrust != "trusted" {
		g.taint[e.SessionID] = e.CallID
	}
	e.TaintSourceCallID = g.taint[e.SessionID]
	e.Tainted = e.TaintSourceCallID != ""
	g.mu.Unlock()
	y, n, err := normalize(x)
	e.OutputBytes = n
	e.Event = "call_completed"
	if failed {
		e.Event = "call_failed"
	}

	if err == nil {
		y, err = g.Scan(y, t.Binary)
	}
	if err == nil && !failed {
		g.mu.Lock()
		key := [2]string{e.CallerID, e.ToolName}
		b, exists := g.sizes[key]
		var sum, sq float64
		for _, v := range b.samples {
			sum += v
			sq += v * v
		}
		count := float64(len(b.samples))
		mean := sum / max(1, count)
		e.Outcome = "allow"
		if count >= 10 && float64(n)-mean > 3*max(64, .1*mean, math.Sqrt(max(0, sq/count-mean*mean))) {
			if g.c.Limits.Volume.Mode == "enforce" && g.c.Policy.Mode != "shadow" {
				err = Denied("volume")
			} else {
				e.Outcome = "would_block"
				e.Gate = "volume"
			}
		}
		if exists || len(g.sizes) < capacity {
			if count >= 64 {
				b.samples = b.samples[1:]
			}
			b.samples = append(b.samples, float64(n))
			b.at = time.Now()
			g.sizes[key] = b
		} else if g.c.Limits.Volume.Mode == "enforce" {
			err = Denied("capacity")
		}
		g.mu.Unlock()
	}
	if e.Outcome == "" {
		e.Outcome = "allow"
	}
	if err != nil {
		e.Outcome = "block"
		e.Gate = "output"
		if err == Denied("volume") {
			e.Gate = "volume"
		}
		if errors.Is(err, ErrInjection) {
			e.OWASPRef = "LLM01"
		}
	}
	if a := g.log.Write(e); a != nil {
		return nil, a
	}
	if t.OutputTrust != "trusted" {
		e.Event = "taint_set"
		e.Gate = ""
		e.Outcome = ""
		if a := g.log.Write(e); a != nil {
			return nil, a
		}
	}
	if err != nil {
		return nil, err
	}
	return y, nil
}
func (g *SecurityGateway) CompleteCall(ctx context.Context, h *CallHandle, x any) (any, error) {
	return g.finish(h, x, false)
}
func (g *SecurityGateway) FailCall(ctx context.Context, h *CallHandle, err error) error {
	msg := ""
	if err != nil {
		msg = err.Error()
	}
	_, e := g.finish(h, msg, true)
	return e
}
