package spend

import (
	"errors"
	"github.com/yantandeta0791/argus/internal/config"
	"math/big"
	"strconv"
	"sync"
	"time"
)

var ErrAbort = errors.New("ABORT")

const maxTasksPerSession = 256

type Tracker struct {
	Config    config.Config
	mu        sync.Mutex
	totals    map[[3]string]*big.Rat
	taskCount map[string]int
}

func (t *Tracker) EvictSession(session string) {
	if session == "" {
		return
	}
	t.mu.Lock()
	defer t.mu.Unlock()
	delete(t.totals, [3]string{"session", session})
	for k := range t.totals {
		if k[0] == "task" && k[2] == session {
			delete(t.totals, k)
		}
	}
	delete(t.taskCount, session)
}

func (t *Tracker) Charge(task, session, model string, in, out int) error {
	t.mu.Lock()
	defer t.mu.Unlock()
	p, ok := t.Config.Models.Pricing[model]
	if !ok || in < 0 || out < 0 {
		return ErrAbort
	}
	decimal := func(v float64) *big.Rat {
		r, _ := new(big.Rat).SetString(strconv.FormatFloat(v, 'f', -1, 64))
		return r
	}
	cost := func(n int, rate float64) *big.Rat {
		return new(big.Rat).Mul(big.NewRat(int64(n), 1000000), decimal(rate))
	}
	sum := new(big.Rat).Add(cost(in, p.In), cost(out, p.Out))
	if t.totals == nil {
		t.totals = map[[3]string]*big.Rat{}
	}
	if t.taskCount == nil {
		t.taskCount = map[string]int{}
	}
	today := time.Now().UTC().Format(time.DateOnly)
	for k := range t.totals {
		if k[0] == "day" && k[1] != today {
			delete(t.totals, k)
		}
	}
	c := t.Config.Spend
	if profile, ok := c.Profiles[task]; ok {
		stricter := func(a, b *float64) *float64 {
			if b != nil && (a == nil || *a > *b) {
				return b
			}
			return a
		}
		c.Task = stricter(c.Task, profile.Task)
		c.Session = stricter(c.Session, profile.Session)
		c.Day = stricter(c.Day, profile.Day)
	}
	taskKey := [3]string{"task", task, session}
	if c.Task != nil && t.totals[taskKey] == nil && t.taskCount[session] >= maxTasksPerSession {
		return ErrAbort
	}
	limits := map[[3]string]*float64{taskKey: c.Task, {"session", session}: c.Session, {"day", today}: c.Day}
	for k, l := range limits {
		if l == nil {
			continue
		}
		cur := t.totals[k]
		if cur == nil {
			cur = new(big.Rat)
		}
		if new(big.Rat).Add(cur, sum).Cmp(decimal(*l)) > 0 {
			return ErrAbort
		}
	}
	for k, l := range limits {
		if l != nil {
			if t.totals[k] == nil {
				t.totals[k] = new(big.Rat)
				if k[0] == "task" {
					t.taskCount[session]++
				}
			}
			t.totals[k].Add(t.totals[k], sum)
		}
	}
	return nil
}
