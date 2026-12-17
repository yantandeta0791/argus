package replay

import (
	"github.com/yantandeta0791/argus/internal/audit"
	"github.com/yantandeta0791/argus/internal/config"
	"github.com/yantandeta0791/argus/internal/policy"
)

const Scope = "Recorded calls only. Changed agent trajectories are not modeled. Not evaluated: HITL, declared egress, burst, volume, PromptShield, SecretRedactor."

type Result struct {
	ID    string `json:"call_id"`
	Class string `json:"classification"`
}

func Run(rows []audit.Event, c config.Config) []Result {
	taint := map[string]string{}
	idx := map[string]int{}
	candidate := map[string]bool{}
	var out []Result
	for _, e := range rows {
		id := e.CallID
		s := e.SessionID
		if e.SchemaVersion != 2 {
			out = append(out, Result{id, "not_replayable"})
			continue
		}
		switch e.Event {
		case "call_failed", "call_completed":
			if c.Tools[e.ToolName].OutputTrust != "trusted" {
				taint[s] = id
			}
		case "taint_cleared":
			delete(taint, s)
		case "call_requested":
			if e.DeclaredProvenance == "untrusted_retrieval" {
				taint[s] = id
			}
			d := policy.Evaluate(policy.Request{Role: e.RequestedRole, Caller: e.CallerID, Tool: e.ToolName, Depth: e.HopDepth, Provenance: e.DeclaredProvenance, Tainted: taint[s] != ""}, c)
			candidate[id] = d.Identity && (c.Policy.Mode == "shadow" || d.Provenance && d.Permission)
			idx[id] = len(out)
			out = append(out, Result{id, "not_replayable"})
		case "gate_decision":
			i, ok := idx[id]
			if !ok {
				continue
			}
			if e.Gate == "burst" || e.Gate == "egress" || e.Gate == "hitl" {
				if e.Outcome == "block" {
					out[i].Class = "not_replayable"
				}
				continue
			}
			if e.Outcome != "block" && e.Gate != "permission" && e.Gate != "all" {
				continue
			}
			allowed := e.Outcome != "block"
			class := "unchanged"
			if allowed != candidate[id] {
				if allowed {
					class = "newly_blocked"
				} else {
					class = "newly_allowed"
				}
			}
			out[i].Class = class
		}
	}
	return out
}
