package server

import (
	"crypto/sha256"
	"crypto/subtle"
	"encoding/json"
	"errors"
	"github.com/yantandeta0791/argus/internal/audit"
	"github.com/yantandeta0791/argus/internal/config"
	"github.com/yantandeta0791/argus/internal/gateway"
	"github.com/yantandeta0791/argus/internal/spend"
	"io"
	"mime"
	"net"
	"net/http"
	"net/url"
	"os"
	"slices"
	"strconv"
	"sync"
	"time"
)

func Safe(w http.ResponseWriter, r *http.Request, bind string, allowedHosts ...string) bool {
	host, _, err := net.SplitHostPort(r.Host)
	if err != nil {
		host = r.Host
	}
	normHost := config.Host(host)
	configured, _, _ := net.SplitHostPort(bind)
	normConfigured := config.Host(configured)
	local := func(h string) bool { return h == "localhost" || net.ParseIP(h).IsLoopback() }
	isWildcard := normConfigured == "" || normConfigured == "0.0.0.0" || normConfigured == "::"
	hostAllowed := local(normHost) || (!isWildcard && normHost == normConfigured) || slices.Contains(allowedHosts, normHost)
	if normHost == "" || !hostAllowed {
		http.Error(w, "invalid host", 403)
		return false
	}
	if origins := r.Header.Values("Origin"); len(origins) > 0 {
		u, e := url.Parse(origins[0])
		if len(origins) != 1 || e != nil || u.User != nil || !local(u.Hostname()) || u.Scheme != "https" && u.Scheme != "http" {
			http.Error(w, "invalid origin", 403)
			return false
		}
	}
	if r.Method == "POST" {
		typ, _, err := mime.ParseMediaType(r.Header.Get("Content-Type"))
		if err != nil || typ != "application/json" {
			http.Error(w, "JSON required", 415)
			return false
		}
	}
	return true
}

type request struct {
	Task  string `json:"task_id"`
	Model string `json:"model"`
	In    *int   `json:"input_tokens"`
	Out   *int   `json:"output_tokens"`

	Caller            string `json:"caller_id"`
	Role              string `json:"agent_role"`
	ID                string `json:"session_id"`
	Tool              string `json:"tool_name"`
	Input             any    `json:"tool_input"`
	Output            any
	Error, Provenance string
	Depth             *int `json:"hop_depth"`
}

const (
	maxSessionsTotal     = 4096
	maxSessionsPerClient = 1024
	sessionMaxTTL        = 24 * time.Hour
	sessionIdleTTL       = 30 * time.Minute
)

type session struct {
	gateway.Session
	client   string
	expiry   time.Time
	idleTill time.Time
	calls    map[string]*gateway.CallHandle
}

func New(c config.Config, g *gateway.SecurityGateway) (http.Handler, error) {
	invalid := errors.New("invalid REST identity or bind")
	_, port, bindErr := net.SplitHostPort(c.Rest.Bind)
	_, portErr := strconv.ParseUint(port, 10, 16)
	if bindErr != nil || portErr != nil {
		return nil, invalid
	}
	tokens := map[[32]byte]string{}
	local := ""
	if len(c.Rest.Clients) == 0 {
		host, _, err := net.SplitHostPort(c.Rest.Bind)
		if err != nil || !net.ParseIP(host).IsLoopback() || len(c.Agents) != 1 {
			return nil, invalid
		}
		for id := range c.Agents {
			local = id
		}
	}
	for name, cl := range c.Rest.Clients {
		v := os.Getenv(cl.Token)
		if name == "" || v == "" || tokens[sha256.Sum256([]byte("Bearer "+v))] != "" {
			return nil, invalid
		}
		tokens[sha256.Sum256([]byte("Bearer "+v))] = name
	}
	tr := spend.Tracker{Config: c}
	var reset time.Time
	var count int
	var mu sync.Mutex
	sessions := map[string]*session{}
	clientCounts := map[string]int{}
	evictExpired := func(now time.Time) []string {
		var expired []string
		for k, v := range sessions {
			if now.After(v.expiry) || now.After(v.idleTill) {
				delete(sessions, k)
				clientCounts[v.client]--
				if clientCounts[v.client] <= 0 {
					delete(clientCounts, v.client)
				}
				expired = append(expired, k)
			}
		}
		return expired
	}
	cleanupSessions := func(ids []string) {
		for _, id := range ids {
			tr.EvictSession(id)
			g.CloseSession(id)
		}
	}
	authClient := func(r *http.Request) (string, bool) {
		client := ""
		hash := sha256.Sum256([]byte(r.Header.Get("Authorization")))
		for token, name := range tokens {
			if subtle.ConstantTimeCompare(hash[:], token[:]) == 1 {
				client = name
			}
		}
		if local == "" && client == "" {
			return "", false
		}
		return client, true
	}
	mux := http.NewServeMux()
	mux.HandleFunc("GET /health", func(w http.ResponseWriter, r *http.Request) { io.WriteString(w, "ok") })
	mux.HandleFunc("DELETE /v1/sessions/{id}", func(w http.ResponseWriter, r *http.Request) {
		client, ok := authClient(r)
		if !ok {
			if g.Record(audit.Event{Event: "identity_denied", Outcome: "block", Gate: "identity"}) != nil {
				http.Error(w, "audit unavailable", 503)
				return
			}
			http.Error(w, "denied", 403)
			return
		}
		id := r.PathValue("id")
		mu.Lock()
		s := sessions[id]
		if s == nil || s.client != client {
			mu.Unlock()
			http.Error(w, "not found", 404)
			return
		}
		delete(sessions, id)
		clientCounts[s.client]--
		if clientCounts[s.client] <= 0 {
			delete(clientCounts, s.client)
		}
		mu.Unlock()
		cleanupSessions([]string{id})
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(map[string]any{"closed": true})
	})
	handle := func(w http.ResponseWriter, r *http.Request) {
		deny := func() { http.Error(w, "denied", 403) }
		reject := func() {
			if g.Record(audit.Event{Event: "identity_denied", Outcome: "block", Gate: "identity"}) != nil {
				http.Error(w, "audit unavailable", 503)
				return
			}
			deny()
		}
		client, ok := authClient(r)
		if !ok {
			reject()
			return
		}
		var q request
		d := json.NewDecoder(http.MaxBytesReader(w, r.Body, 1<<20))
		d.DisallowUnknownFields()
		d.UseNumber()
		if d.Decode(&q) != nil || d.Decode(new(any)) != io.EOF {
			http.Error(w, "invalid request", 400)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		send := func(k string, v any) { json.NewEncoder(w).Encode(map[string]any{k: v}) }
		if r.URL.Path == "/v1/sessions" {
			mu.Lock()
			now := time.Now()
			expired := evictExpired(now)
			if now.After(reset) {
				reset = now.Add(time.Second)
				count = 0
			}
			count++
			full := count > 100 || len(sessions) >= maxSessionsTotal || (client != "" && clientCounts[client] >= maxSessionsPerClient)
			mu.Unlock()
			cleanupSessions(expired)
			if full {
				http.Error(w, "session limit", 429)
				return
			}
			if q.Caller == "" {
				q.Caller = local
			}
			role := c.Agents[q.Caller]
			if role == "" || q.Role != "" && q.Role != role || q.Caller != local && !slices.Contains(c.Rest.Clients[client].IDs, q.Caller) {
				reject()
				return
			}
			now = time.Now()
			s := &session{Session: gateway.Session{ID: gateway.ID(), CallerID: q.Caller, Role: role, Provenance: "user_originated"}, client: client, expiry: now.Add(sessionMaxTTL), idleTill: now.Add(sessionIdleTTL), calls: map[string]*gateway.CallHandle{}}
			if q.Depth != nil {
				if *q.Depth < 0 {
					reject()
					return
				}
				s.HopDepth = *q.Depth
			}
			if q.Provenance == "untrusted_retrieval" {
				s.Provenance = q.Provenance
			} else if q.Provenance != "" && q.Provenance != "user_originated" {
				reject()
				return
			}
			if g.StartSession(s.Session) != nil {
				http.Error(w, "audit unavailable", 503)
				return
			}
			mu.Lock()
			expired = evictExpired(time.Now())
			if len(sessions) >= maxSessionsTotal || (client != "" && clientCounts[client] >= maxSessionsPerClient) {
				mu.Unlock()
				cleanupSessions(append(expired, s.ID))
				http.Error(w, "session limit", 429)
				return
			}
			sessions[s.ID] = s
			clientCounts[client]++
			mu.Unlock()
			cleanupSessions(expired)
			send("session_id", s.ID)
			return
		}
		mu.Lock()
		now := time.Now()
		s := sessions[q.ID]
		if s != nil && (now.After(s.expiry) || now.After(s.idleTill)) {
			delete(sessions, q.ID)
			clientCounts[s.client]--
			if clientCounts[s.client] <= 0 {
				delete(clientCounts, s.client)
			}
			mu.Unlock()
			cleanupSessions([]string{q.ID})
			reject()
			return
		}
		if s == nil || s.client != client || q.Caller != "" && q.Caller != s.CallerID || q.Role != "" && q.Role != s.Role || q.Depth != nil && *q.Depth < s.HopDepth || q.Provenance != "" && q.Provenance != "untrusted_retrieval" {
			mu.Unlock()
			reject()
			return
		}
		s.idleTill = now.Add(sessionIdleTTL)
		if q.Depth != nil {
			s.HopDepth = *q.Depth
		}
		if q.Provenance != "" {
			s.Provenance = q.Provenance
		}
		snapshot := s.Session
		id := r.PathValue("id")
		for key, handle := range s.calls {
			if handle.Expired() {
				delete(s.calls, key)
			}
		}
		h := s.calls[id]
		delete(s.calls, id)
		mu.Unlock()
		var err error
		var out any
		if r.URL.Path == "/v1/spend/charge" {
			if q.Task == "" || q.In == nil || q.Out == nil || tr.Charge(q.Task, snapshot.ID, q.Model, *q.In, *q.Out) != nil {
				deny()
				return
			}
			send("charged", true)
			return
		}
		if id == "" {
			h, err = g.BeginCall(r.Context(), snapshot, q.Tool, q.Input)
			if err == nil {
				id = h.Metadata().CallID
				mu.Lock()
				s.calls[id] = h
				mu.Unlock()
				send("call_id", id)
				return
			}
		} else if h == nil {
			reject()
			return
		} else if r.Pattern == "POST /v1/tool-calls/{id}/error" {
			err = g.FailCall(r.Context(), h, errors.New(q.Error))
		} else {
			out, err = g.CompleteCall(r.Context(), h, q.Output)
		}
		if errors.Is(err, audit.ErrAuditUnavailable) {
			http.Error(w, "audit unavailable", 503)
			return
		}
		if err != nil {
			deny()
			return
		}
		send("output", out)
	}
	for _, path := range []string{"/v1/spend/charge", "/v1/sessions", "/v1/tool-calls", "/v1/tool-calls/{id}/output", "/v1/tool-calls/{id}/error"} {
		mux.HandleFunc("POST "+path, handle)
	}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == "GET" && r.URL.Path == "/health" {
			mux.ServeHTTP(w, r)
			return
		}
		if Safe(w, r, c.Rest.Bind, c.Rest.AllowedHosts...) {
			mux.ServeHTTP(w, r)
		}
	}), nil
}
