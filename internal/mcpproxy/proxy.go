package mcpproxy

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"github.com/yantandeta0791/argus/internal/audit"
	"github.com/yantandeta0791/argus/internal/gateway"
	"github.com/yantandeta0791/argus/internal/server"
	"io"
	"net/http"
	"os"
	"os/exec"
	"reflect"
	"strings"
	"sync"
	"time"
)

type RPC map[string]any
type Forward func(context.Context, RPC) (RPC, error)
type Proxy struct {
	Gateway  *gateway.SecurityGateway
	Identity gateway.Session
	Next     Forward
}

func Decode(r io.Reader) (RPC, error) {
	var m RPC
	d := json.NewDecoder(r)
	d.UseNumber()
	if d.Decode(&m) != nil || m == nil || d.Decode(new(any)) != io.EOF {
		return nil, errors.New("invalid RPC")
	}
	return m, nil
}
func (p Proxy) Call(ctx context.Context, m RPC) RPC {
	deny := RPC{"jsonrpc": "2.0", "id": m["id"], "error": RPC{"code": -32000, "message": "request denied"}}
	if p.Identity.ID == "" || p.Identity.CallerID == "" && p.Identity.Role == "" || m["jsonrpc"] != "2.0" {
		return deny
	}
	switch m["id"].(type) {
	case nil, string, json.Number, float64, int:
	default:
		deny["id"] = nil
		return deny
	}
	method, _ := m["method"].(string)
	if method == "" {
		return deny
	}
	params, _ := m["params"].(map[string]any)
	if nested, ok := m["params"].(RPC); ok {
		params = nested
	}
	name := method
	var input any = params
	gated := false
	switch method {
	case "tools/call":
		if _, ok := params["task"]; ok || params == nil {
			deny["error"] = RPC{"code": -32602, "message": "invalid parameters"}
			return deny
		}
		name, _ = params["name"].(string)
		input = params["arguments"]
		gated = true
	case "resources/read", "prompts/get":
		gated = true
	case "initialize", "notifications/initialized", "ping", "tools/list", "resources/list", "resources/templates/list", "prompts/list":
	default:
		deny["error"] = RPC{"code": -32601, "message": "method not found"}
		return deny
	}
	var h *gateway.CallHandle
	var err error
	event := audit.Event{Event: "mcp_requested", ToolName: method, SessionID: p.Identity.ID, CallerID: p.Identity.CallerID, CallID: gateway.ID()}
	if gated {
		h, err = p.Gateway.BeginCall(ctx, p.Identity, name, input)
	} else {
		err = p.Gateway.Record(event)
	}
	if err != nil {
		return deny
	}
	resp, err := p.Next(ctx, m)
	notification := method == "notifications/initialized" && m["id"] == nil
	key := "result"
	if resp["error"] != nil {
		key = "error"
	}
	raw, exists := resp[key]
	var safe any
	if err != nil || !exists && !notification {
		if gated {
			_ = p.Gateway.FailCall(ctx, h, errors.New("upstream failed"))
		} else {
			event.Event = "mcp_failed"
			_ = p.Gateway.Record(event)
		}
		return deny
	}
	if gated && key == "result" {
		safe, err = p.Gateway.CompleteCall(ctx, h, raw)
	} else {
		b, e := json.Marshal(raw)
		if e == nil {
			d := json.NewDecoder(bytes.NewReader(b))
			d.UseNumber()
			e = d.Decode(&safe)
		}
		err = e
		if err == nil {
			safe, err = p.Gateway.Scan(safe, false)
		}
		if gated {
			if p.Gateway.FailCall(ctx, h, errors.New("upstream error")) != nil {
				return deny
			}
		} else {
			event.Event = "mcp_completed"
			event.Outcome = "allow"
			if err != nil {
				event.Outcome = "block"
			} else if key == "error" {
				event.Outcome = "error"
			}
			if p.Gateway.Record(event) != nil {
				return deny
			}
		}
	}
	if err != nil {
		return deny
	}
	if notification {
		return nil
	}
	if method == "initialize" {
		result, _ := safe.(map[string]any)
		caps, _ := result["capabilities"].(map[string]any)
		delete(caps, "tasks")
	}
	return RPC{"jsonrpc": "2.0", "id": m["id"], key: safe}
}

type sessionKey struct{}
type sessionHeaders struct{ in, out http.Header }

func (p Proxy) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	if r.Method != "POST" {
		w.Header().Set("Allow", "POST")
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	if !server.Safe(w, r, "") {
		return
	}
	r = r.WithContext(context.WithValue(r.Context(), sessionKey{}, sessionHeaders{r.Header, w.Header()}))
	m, e := Decode(http.MaxBytesReader(w, r.Body, 4<<20))
	if e != nil {
		http.Error(w, "invalid RPC", 400)
		return
	}
	resp := p.Call(r.Context(), m)
	if resp == nil {
		w.WriteHeader(202)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(resp)
}
func HTTP(url string) Forward {
	client := http.Client{Timeout: 60 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	return func(ctx context.Context, m RPC) (RPC, error) {
		b, e := json.Marshal(m)
		if e != nil {
			return nil, e
		}
		r, e := http.NewRequestWithContext(ctx, "POST", url, bytes.NewReader(b))
		if e != nil {
			return nil, e
		}
		r.Header.Set("Content-Type", "application/json")
		r.Header.Set("Accept", "application/json, text/event-stream")
		headers, _ := ctx.Value(sessionKey{}).(sessionHeaders)
		for _, k := range []string{"Mcp-Session-Id", "Mcp-Protocol-Version"} {
			if v := headers.in.Get(k); v != "" {
				r.Header.Set(k, v)
			}
		}
		resp, e := client.Do(r)
		if e != nil {
			return nil, e
		}
		defer resp.Body.Close()
		if resp.StatusCode/100 != 2 {
			return nil, errors.New("upstream HTTP failure")
		}
		if id := resp.Header.Get("Mcp-Session-Id"); id != "" && headers.out != nil {
			headers.out.Set("Mcp-Session-Id", id)
		}
		if resp.StatusCode == 202 {
			return nil, nil
		}
		body := io.LimitReader(resp.Body, 8<<20)
		if strings.HasPrefix(resp.Header.Get("Content-Type"), "text/event-stream") {
			sc := bufio.NewScanner(body)
			sc.Buffer(nil, 8<<20)
			var lines []string
			for sc.Scan() {
				line := sc.Text()
				if strings.HasPrefix(line, "data:") {
					lines = append(lines, strings.TrimPrefix(line, "data:"))
				}
				if line == "" && len(lines) > 0 {
					msg, e := Decode(strings.NewReader(strings.Join(lines, "\n")))
					if e != nil {
						return nil, e
					}
					lines = nil
					if msg["method"] == nil && reflect.DeepEqual(msg["id"], m["id"]) {
						return msg, nil
					}
				}
			}
			return nil, io.ErrUnexpectedEOF
		}
		msg, e := Decode(body)
		if e == nil && !reflect.DeepEqual(msg["id"], m["id"]) {
			return nil, errors.New("unexpected RPC id")
		}
		return msg, e
	}
}
func Stdio(p Proxy, args []string) error {
	return StdioContext(context.Background(), p, args)
}
func StdioContext(ctx context.Context, p Proxy, args []string) error {
	if len(args) == 0 {
		return errors.New("missing child command")
	}
	cmd := exec.CommandContext(ctx, args[0], args[1:]...)
	in, e := cmd.StdinPipe()
	if e != nil {
		return e
	}
	out, e := cmd.StdoutPipe()
	if e != nil {
		return e
	}
	if e = cmd.Start(); e != nil {
		return e
	}
	defer func() { in.Close(); cmd.Process.Kill(); cmd.Wait() }()
	p.Next = multiplex(out, in)
	enc := json.NewEncoder(os.Stdout)
	type readLine struct {
		data []byte
		err  error
	}
	lines := make(chan readLine)
	go func() {
		defer close(lines)
		sc := bufio.NewScanner(os.Stdin)
		sc.Buffer(nil, 8<<20)
		for sc.Scan() {
			line := bytes.Clone(sc.Bytes())
			select {
			case lines <- readLine{data: line}:
			case <-ctx.Done():
				return
			}
		}
		if err := sc.Err(); err != nil {
			select {
			case lines <- readLine{err: err}:
			case <-ctx.Done():
			}
		}
	}()
	var wg sync.WaitGroup
	var output sync.Mutex
	var writeErr error
	slots := make(chan struct{}, 32)
	dispatch := func(m RPC) {
		r := p.Call(ctx, m)
		if r != nil {
			output.Lock()
			defer output.Unlock()
			if writeErr == nil {
				writeErr = enc.Encode(r)
			}
		}
	}
	defer wg.Wait()
	for {
		select {
		case <-ctx.Done():
			wg.Wait()
			return nil
		case item, ok := <-lines:
			if !ok {
				wg.Wait()
				return writeErr
			}
			if item.err != nil {
				wg.Wait()
				if ctx.Err() != nil {
					return nil
				}
				return item.err
			}
			m, e := Decode(bytes.NewReader(item.data))
			if e != nil {
				wg.Wait()
				return e
			}
			if m["method"] == "initialize" || m["id"] == nil {
				wg.Wait()
				dispatch(m)
				continue
			}
			select {
			case slots <- struct{}{}:
				wg.Go(func() { defer func() { <-slots }(); dispatch(m) })
			case <-ctx.Done():
				wg.Wait()
				return nil
			}
		}
	}
}

func multiplex(out io.Reader, in io.Writer) Forward {
	var mu, write sync.Mutex
	pending := map[any]chan RPC{}
	done := make(chan struct{})
	send := func(m RPC) error { write.Lock(); defer write.Unlock(); return json.NewEncoder(in).Encode(m) }
	go func() {
		defer close(done)
		sc := bufio.NewScanner(out)
		sc.Buffer(nil, 8<<20)
		for sc.Scan() {
			msg, e := Decode(bytes.NewReader(sc.Bytes()))
			if e != nil {
				return
			}
			id, ok := msg["id"]
			if !ok {
				continue
			}
			switch id.(type) {
			case string, json.Number:
			default:
				return
			}
			if method, ok := msg["method"]; ok {
				reply := RPC{"jsonrpc": "2.0", "id": id}
				if method == "ping" {
					reply["result"] = RPC{}
				} else {
					reply["error"] = RPC{"code": -32601, "message": "method not found"}
				}
				if send(reply) != nil {
					return
				}
				continue
			}
			mu.Lock()
			ch := pending[id]
			if ch != nil {
				ch <- msg
				delete(pending, id)
			}
			mu.Unlock()
		}
	}()
	return func(ctx context.Context, m RPC) (RPC, error) {
		id, ok := m["id"]
		if !ok {
			return nil, send(m)
		}
		ch := make(chan RPC, 1)
		mu.Lock()
		if pending[id] != nil {
			mu.Unlock()
			return nil, errors.New("duplicate id")
		}
		pending[id] = ch
		mu.Unlock()
		defer func() {
			mu.Lock()
			if pending[id] == ch {
				delete(pending, id)
			}
			mu.Unlock()
		}()
		if err := send(m); err != nil {
			return nil, err
		}
		select {
		case msg := <-ch:
			return msg, nil
		case <-done:
			select {
			case msg := <-ch:
				return msg, nil
			default:
				return nil, io.EOF
			}
		case <-ctx.Done():
			return nil, ctx.Err()
		}
	}
}
