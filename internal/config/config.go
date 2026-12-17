package config

import (
	"bytes"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"gopkg.in/yaml.v3"
	"io"
	"math"
	"net"
	"net/url"
	"os"
	"regexp"
	"slices"
	"strings"
)

type Rule struct{ Role, Tool, Effect string }
type Tool struct {
	OutputTrust string `yaml:"output_trust"`
	Requires    string `yaml:"requires_provenance"`
	Approval    bool   `yaml:"require_approval"`
	Binary      bool   `yaml:"allow_binary"`
	Egress      any
	Args        []string `yaml:"egress_args"`
}
type Client struct {
	Token string   `yaml:"token_env"`
	IDs   []string `yaml:"caller_ids"`
}
type Burst struct {
	Mode     string
	Window   int `yaml:"window_seconds"`
	Calls    int `yaml:"max_calls"`
	Distinct int `yaml:"max_distinct_tools"`
}
type Price struct {
	In  float64 `yaml:"input_per_1m"`
	Out float64 `yaml:"output_per_1m"`
}
type Caps struct {
	Task    *float64 `yaml:"per_task_usd"`
	Session *float64 `yaml:"per_session_usd"`
	Day     *float64 `yaml:"per_day_usd"`
}
type Config struct {
	Policy struct{ Mode string }
	Agents map[string]string
	Depth  *int `yaml:"max_delegation_depth"`
	RBAC   struct{ Rules []Rule }
	Tools  map[string]Tool
	Egress struct {
		Allowlist []string
		Enforce   bool
	}
	Secrets struct{ Patterns []string }
	Limits  struct {
		Burst  *Burst
		Volume struct{ Mode string }
	}
	Hitl struct {
		URL     string `yaml:"webhook_url"`
		Secret  string `yaml:"secret_env"`
		Timeout int    `yaml:"timeout_seconds"`
		Workers int
	}
	Rest struct {
		Bind         string
		AllowedHosts []string `yaml:"allowed_hosts"`
		Clients      map[string]Client
	}
	Models struct {
		Default       string
		States, Tasks map[string]string
		Pricing       map[string]Price
	}
	Spend struct {
		Caps     `yaml:",inline"`
		Profiles map[string]Caps
	}
}

func (c Config) PolicyFingerprint() string {
	b, _ := json.Marshal(c)
	return fmt.Sprintf("sha256:%x", sha256.Sum256(append([]byte("argus/v0.9.0/1\n"), b...)))
}
func Host(s string) string {
	if ip := net.ParseIP(s); ip != nil {
		return ip.String()
	}
	if !strings.Contains(s, "://") {
		s = "https://" + s
	}
	u, e := url.Parse(s)
	if e != nil || u.User != nil || u.Scheme != "https" && u.Scheme != "http" {
		return ""
	}
	h := strings.TrimSuffix(strings.ToLower(u.Hostname()), ".")
	if ip := net.ParseIP(h); ip != nil {
		return ip.String()
	}
	for _, part := range strings.Split(h, ".") {
		if part == "" || strings.HasPrefix(part, "-") || strings.HasSuffix(part, "-") {
			return ""
		}
		for _, r := range part {
			if !(r >= 'a' && r <= 'z' || r >= '0' && r <= '9' || r == '-') {
				return ""
			}
		}
	}
	return h
}
func Load(path string) (Config, error) {
	b, e := os.ReadFile(path)
	if e != nil {
		return Config{}, e
	}
	return Parse(b)
}
func clean(n *yaml.Node, path string) error {
	if n.Kind == yaml.AliasNode {
		return fmt.Errorf("aliases unsupported")
	}
	if n.Kind != yaml.MappingNode {
		for _, v := range n.Content {
			if e := clean(v, path); e != nil {
				return e
			}
		}
		return nil
	}
	if strings.HasPrefix(path, "/models/pricing/") && len(n.Content) != 4 {
		return fmt.Errorf("both pricing rates required")
	}
	out := n.Content[:0]
	for i := 0; i < len(n.Content); i += 2 {
		k, v := n.Content[i], n.Content[i+1]
		dynamic := slices.Contains([]string{"/agents", "/tools", "/models/states", "/models/tasks", "/models/pricing", "/rest/clients", "/spend/profiles"}, path)
		if !dynamic && strings.HasPrefix(k.Value, "x-") || path == "/policy" && k.Value != "mode" && v.Kind == yaml.ScalarNode {
			continue
		}
		if path == "/limits/burst" && k.Value == "window_seconds" && v.Value == "0" {
			return fmt.Errorf("invalid burst window")
		}
		if k.Tag != "!!str" || v.Tag == "!!null" && path != "/models/states" && path != "/spend" {
			return fmt.Errorf("invalid key or null at %s/%s", path, k.Value)
		}
		if e := clean(v, path+"/"+k.Value); e != nil {
			return e
		}
		if path == "" && k.Value == "rbac" && (len(v.Content) == 0 || v.Content[0].Value != "rules") {
			return fmt.Errorf("empty rbac")
		}
		out = append(out, k, v)
	}
	n.Content = out
	return nil
}
func Parse(b []byte) (Config, error) {
	var c Config
	var n yaml.Node
	d := yaml.NewDecoder(bytes.NewReader(b))
	if d.Decode(&n) != nil || d.Decode(new(yaml.Node)) != io.EOF {
		return c, fmt.Errorf("expected one YAML document")
	}
	if len(n.Content) != 1 || n.Content[0].Kind != yaml.MappingNode {
		return c, fmt.Errorf("expected policy mapping")
	}
	if e := clean(&n, ""); e != nil {
		return c, e
	}
	b, e := yaml.Marshal(&n)
	if e != nil {
		return c, e
	}
	depth := 3
	c.Depth = &depth
	c.Limits.Volume.Mode = "shadow"
	c.Policy.Mode = "enforce"
	c.Rest.Bind = "127.0.0.1:8080"
	c.Hitl.Timeout = 30
	c.Hitl.Workers = 4
	d = yaml.NewDecoder(bytes.NewReader(b))
	d.KnownFields(true)
	if e = d.Decode(&c); e != nil {
		return c, e
	}
	return c, c.validate()
}
func (c *Config) validate() error {
	mode := func(s string) bool { return s == "enforce" || s == "shadow" }
	for i, p := range c.Secrets.Patterns {
		if _, err := regexp.Compile(p); err != nil || p == "" {
			return fmt.Errorf("invalid secrets.patterns[%d]", i)
		}
	}
	if !mode(c.Limits.Volume.Mode) {
		return fmt.Errorf("invalid volume mode")
	}
	if c.Hitl.URL != "" {
		u, err := url.Parse(c.Hitl.URL)
		if err != nil || Host(c.Hitl.URL) == "" || u.Scheme != "https" && !(u.Scheme == "http" && (net.ParseIP(u.Hostname()).IsLoopback() || u.Hostname() == "localhost")) {
			return fmt.Errorf("non-loopback HITL requires HTTPS")
		}
	}
	if c.Hitl.Workers < 1 || c.Hitl.Workers > 4096 || c.Hitl.Timeout < 1 || c.Hitl.Timeout > 86400 {
		return fmt.Errorf("invalid approval settings")
	}
	if !mode(c.Policy.Mode) || c.Depth != nil && *c.Depth < 0 {
		return fmt.Errorf("invalid policy or depth")
	}
	if b := c.Limits.Burst; b != nil {
		if b.Mode != "" && !mode(b.Mode) {
			return fmt.Errorf("invalid burst mode")
		}
		if b.Mode == "" || c.Policy.Mode == "shadow" {
			b.Mode = "shadow"
		}
		if b.Window == 0 {
			b.Window = 60
		}
		if !mode(b.Mode) || b.Window < 1 || b.Window > 86400*365 || b.Calls < 1 || b.Distinct < 1 {
			return fmt.Errorf("invalid burst limits")
		}
	}
	for id, r := range c.Agents {
		if id == "" || r == "" {
			return fmt.Errorf("invalid principal")
		}
	}
	for i, h := range c.Rest.AllowedHosts {
		h = Host(h)
		if h == "" {
			return fmt.Errorf("invalid rest.allowed_hosts[%d]", i)
		}
		c.Rest.AllowedHosts[i] = h
	}
	for _, cl := range c.Rest.Clients {
		if cl.Token == "" || len(cl.IDs) == 0 {
			return fmt.Errorf("invalid client")
		}
		for _, id := range cl.IDs {
			if c.Agents[id] == "" {
				return fmt.Errorf("unknown client principal")
			}
		}
	}
	for _, r := range c.RBAC.Rules {
		if r.Role == "" || r.Tool == "" || r.Effect != "allow" && r.Effect != "deny" {
			return fmt.Errorf("invalid RBAC rule")
		}
	}
	for i, h := range c.Egress.Allowlist {
		h = Host(h)
		if h == "" {
			return fmt.Errorf("invalid allowlist")
		}
		c.Egress.Allowlist[i] = h
	}
	slices.Sort(c.Egress.Allowlist)
	for name, t := range c.Tools {
		if t.OutputTrust == "" {
			t.OutputTrust = "untrusted"
		}
		if name == "" || t.OutputTrust != "trusted" && t.OutputTrust != "untrusted" || !slices.Contains([]string{"", "user_originated", "system", "untrusted_retrieval"}, t.Requires) {
			return fmt.Errorf("invalid tool %s", name)
		}
		if t.Approval && (Host(c.Hitl.URL) == "" || !strings.Contains(c.Hitl.URL, "://") || c.Hitl.Secret == "" || c.Hitl.Timeout < 1 || c.Hitl.Timeout > 86400 || c.Hitl.Workers < 1 || c.Hitl.Workers > 4096) {
			return fmt.Errorf("invalid HITL")
		}
		bad := fmt.Errorf("invalid egress for %s", name)
		switch x := t.Egress.(type) {
		case nil:
			if c.Egress.Enforce && len(t.Args) == 0 {
				return bad
			}
		case string:
			if x != "none" || len(t.Args) > 0 {
				return bad
			}
		case []any:
			if len(x) == 0 {
				return bad
			}
			for i, v := range x {
				s, _ := v.(string)
				h := Host(s)
				if !slices.Contains(c.Egress.Allowlist, h) {
					return bad
				}
				x[i] = h
			}
		default:
			return bad
		}
		c.Tools[name] = t
	}
	for _, p := range c.Models.Pricing {
		if !(p.In >= 0 && p.Out >= 0) || math.IsInf(p.In+p.Out, 0) {
			return fmt.Errorf("invalid pricing")
		}
	}
	caps := []Caps{c.Spend.Caps}
	for _, v := range c.Spend.Profiles {
		caps = append(caps, v)
	}
	for _, v := range caps {
		for _, cap := range []*float64{v.Task, v.Session, v.Day} {
			if cap == nil {
				continue
			}
			if !(*cap >= 0) || math.IsInf(*cap, 0) {
				return fmt.Errorf("invalid spend limit")
			}
			for _, m := range []map[string]string{{"default": c.Models.Default}, c.Models.States, c.Models.Tasks} {
				for k, id := range m {
					if id == "" && k != "default" {
						continue
					}
					if _, ok := c.Models.Pricing[id]; !ok {
						return fmt.Errorf("unpriced model %q", id)
					}
				}
			}
		}
	}
	return nil
}
