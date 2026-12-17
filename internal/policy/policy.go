package policy

import "github.com/yantandeta0791/argus/internal/config"

type Request struct {
	Caller, Role, Tool, Provenance string
	Depth                          int
	Tainted                        bool
}
type Decision struct {
	Role, Source                     string
	Identity, Provenance, Permission bool
}

func Evaluate(r Request, c config.Config) Decision {
	d := Decision{Role: r.Role, Source: "host_declared", Identity: r.Depth >= 0 && (c.Depth == nil || r.Depth <= *c.Depth)}
	if r.Caller != "" && c.Agents != nil {
		d.Source = "registry"
		d.Role = c.Agents[r.Caller]
		d.Identity = d.Identity && d.Role != "" && (r.Role == "" || r.Role == d.Role)
	}
	if r.Tainted {
		r.Provenance = "untrusted_retrieval"
	}
	p := c.Tools[r.Tool].Requires
	d.Provenance = p == "" || p == r.Provenance
	d.Permission = c.RBAC.Rules == nil
	for _, rule := range c.RBAC.Rules {
		if (rule.Role == "*" || rule.Role == d.Role) && (rule.Tool == "*" || rule.Tool == r.Tool) {
			d.Permission = rule.Effect == "allow"
			if !d.Permission {
				break
			}
		}
	}
	return d
}
