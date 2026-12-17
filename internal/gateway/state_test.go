package gateway

import (
	"github.com/yantandeta0791/argus/internal/audit"
	"github.com/yantandeta0791/argus/internal/config"
	"testing"
	"time"
)

type discard struct{}

func (discard) Write(audit.Event) error { return nil }
func TestExpiryAndVolume(t *testing.T) {
	c, _ := config.Parse([]byte("limits: {volume: {mode: enforce}, burst: {max_calls: 500, max_distinct_tools: 2}}"))
	for _, mode := range []string{"enforce", "shadow"} {
		c.Limits.Volume.Mode = mode
		g := New(c, discard{})
		call := func(id string, n int) error {
			h, e := g.BeginCall(t.Context(), Session{ID: id, CallerID: id}, "x", nil)
			if e != nil {
				t.Fatal(e)
			}
			_, e = g.CompleteCall(t.Context(), h, string(make([]byte, n)))
			return e
		}
		for range 10 {
			if call("a", 1) != nil {
				t.Fatal("warmup")
			}
		}
		if call("b", 2000) != nil || (call("a", 2000) == Denied("volume")) != (mode == "enforce") {
			t.Fatal(mode)
		}
		for range 65 {
			call("a", 2000)
		}
		if call("a", 2000) != nil {
			t.Fatal("locked out")
		}
		g.BeginCall(t.Context(), Session{ID: "a"}, "x", nil)
		g.prune(time.Now().Add(25 * time.Hour))
		if len(g.started)+len(g.active)+len(g.taint)+len(g.windows)+len(g.sizes) != 0 {
			t.Fatal("stale state")
		}
		for i := range capacity {
			g.started[string(rune(i))] = time.Now()
		}
		if g.StartSession(Session{ID: "new"}) == nil {
			t.Fatal("capacity")
		}
	}
}
