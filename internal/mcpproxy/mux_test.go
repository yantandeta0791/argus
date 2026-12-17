package mcpproxy

import (
	"encoding/json"
	"net"
	"testing"
	"time"
)

func TestServerRequests(t *testing.T) {
	a, b := net.Pipe()
	defer a.Close()
	defer b.Close()
	a.SetDeadline(time.Now().Add(3 * time.Second))
	b.SetDeadline(time.Now().Add(3 * time.Second))
	next := multiplex(a, a)
	done := make(chan bool, 2)
	for _, id := range []string{"a", "b"} {
		go func() { m, e := next(t.Context(), RPC{"id": id}); done <- e == nil && m["result"] == id }()
	}
	d := json.NewDecoder(b)
	enc := json.NewEncoder(b)
	for range 2 {
		if d.Decode(new(RPC)) != nil {
			t.Fatal("request")
		}
	}
	for _, method := range []string{"ping", "roots/list", "sampling/createMessage"} {
		enc.Encode(RPC{"method": method, "id": "a"})
		var reply RPC
		if d.Decode(&reply) != nil || (reply["error"] != nil) != (method != "ping") {
			t.Fatal(method)
		}
	}
	for _, id := range []string{"b", "a"} {
		enc.Encode(RPC{"id": id, "result": id})
		if !<-done {
			t.Fatal(id)
		}
	}
}
