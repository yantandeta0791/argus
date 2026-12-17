package main

import (
	"context"
	_ "embed"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"github.com/yantandeta0791/argus/internal/audit"
	"github.com/yantandeta0791/argus/internal/config"
	"github.com/yantandeta0791/argus/internal/gateway"
	"github.com/yantandeta0791/argus/internal/mcpproxy"
	"github.com/yantandeta0791/argus/internal/replay"
	"github.com/yantandeta0791/argus/internal/server"
	"github.com/yantandeta0791/argus/internal/verify"
	"net"
	"net/http"
	"os"
	"os/signal"
	"slices"
	"strings"
	"syscall"
	"time"
)

//go:embed demo.yaml
var demo []byte

func main()          { os.Exit(run(os.Args[1:])) }
func fail(e any) int { fmt.Fprintln(os.Stderr, e); return 2 }
func run(args []string) int {
	if len(args) == 0 {
		return fail("usage: argus serve|mcp-proxy|audit|auditd|verify|replay|demo")
	}
	cmd := args[0]
	f := flag.NewFlagSet(cmd, flag.ContinueOnError)
	var cfg, file, format string
	for _, k := range []string{"config", "policy"} {
		f.StringVar(&cfg, k, "argus.yaml", "policy file")
	}
	for _, k := range []string{"audit", "file"} {
		f.StringVar(&file, k, "audit.jsonl", "audit file")
	}
	f.StringVar(&format, "format", "text", "text or json")
	socket := f.String("socket", "", "audit socket")
	expect := f.String("expect", "", "expectations YAML")
	require := f.String("require", "", "entry points")
	on := f.String("fail-on", "", "classes")
	broken := f.Bool("allow-broken-chain", false, "override integrity failure")
	chain := f.Bool("verify-chain", false, "verify audit")
	head := f.String("expect-head", "", "external checkpoint")
	since := f.String("since", "", "RFC3339")
	summary := f.Bool("shadow-summary", false, "count shadow decisions")
	bind := f.String("bind", "", "listen address")
	caller := f.String("caller-id", "", "MCP principal")
	role := f.String("role", "", "MCP role")
	up := f.String("upstream", "", "HTTP MCP endpoint")
	if f.Parse(args[1:]) != nil || format != "text" && format != "json" {
		return 2
	}
	emit := func(v any) {
		if format == "json" {
			json.NewEncoder(os.Stdout).Encode(v)
		} else {
			fmt.Printf("%+v\n", v)
		}
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	if cmd == "replay" && *on != "" {
		for _, v := range strings.Split(*on, ",") {
			if !slices.Contains([]string{"unchanged", "newly_allowed", "newly_blocked", "not_replayable"}, v) {
				return fail("invalid --fail-on class: " + v)
			}
		}
	}
	if cmd == "auditd" {
		l, e := audit.Listen(*socket)
		if e != nil {
			return fail(e)
		}
		defer l.Close()
		if e = os.Chmod(*socket, 0600); e != nil {
			return fail(e)
		}
		w, e := audit.Open(file)
		if e != nil {
			return fail(e)
		}
		defer w.Close()
		context.AfterFunc(ctx, func() { l.Close() })
		if err := audit.Serve(l, w); err != nil && !errors.Is(err, net.ErrClosed) {
			return fail(err)
		}
		return 0
	}
	if cmd == "audit" {
		if *chain || *head != "" {
			if e := audit.VerifyChain(file, *head); e != nil {
				return fail(e)
			}
			if *since == "" && !*summary {
				emit("verified")
				return 0
			}
		}
		rows, e := audit.Read(file)
		if e != nil {
			return fail(e)
		}
		var start time.Time
		if *since != "" {
			start, e = time.Parse(time.RFC3339Nano, *since)
			if e != nil {
				return fail(e)
			}
		}
		counts := map[string]int{}
		for _, a := range rows {
			stamp, _ := time.Parse(time.RFC3339Nano, a.Timestamp)
			if stamp.Before(start) {
				continue
			}
			if !*summary {
				emit(a)
			} else if a.Outcome == "would_block" {
				counts[a.Gate]++
			}
		}
		if *summary {
			emit(counts)
		}
		return 0
	}
	var c config.Config
	var e error
	if cmd == "demo" {
		c, e = config.Parse(demo)
	} else {
		c, e = config.Load(cfg)
	}
	if e != nil {
		if cmd == "verify" && format == "json" {
			emit([]verify.Result{{Control: "config", Entry: "sdk", Layer: "gateway", Status: "error", Reason: e.Error()}})
		}
		return fail(e)
	}
	switch cmd {
	case "demo", "verify":
		results, code := verify.Run(c, *expect, *require)
		if format == "json" {
			emit(results)
		} else {
			for _, r := range results {
				emit(r)
			}
		}
		return code
	case "replay":
		rows, e := audit.Read(file)
		if e != nil && (!*broken || len(rows) == 0) {
			return fail(e)
		}
		legacy := len(rows) > 0
		for _, row := range rows {
			if row.SchemaVersion > 1 || row.EntryHash != "" && row.Seq > 0 {
				legacy = false
				break
			}
		}
		if !legacy {
			if e = audit.VerifyChain(file, ""); e != nil && !*broken {
				return fail(e)
			}
		}
		results := replay.Run(rows, c)
		if !slices.ContainsFunc(results, func(r replay.Result) bool { return r.Class != "not_replayable" }) {
			fmt.Fprintln(os.Stderr, "warning: zero replayable calls")
		}
		code := 0
		if format == "json" {
			emit(map[string]any{"scope": replay.Scope, "calls": results})
		} else {
			fmt.Println(replay.Scope)
		}
		for _, r := range results {
			if format == "text" {
				emit(r)
			}
			if slices.Contains(strings.Split(*on, ","), r.Class) {
				code = 1
			}
		}
		return code
	case "serve", "mcp-proxy":
		var sink audit.Sink = audit.Socket(*socket)
		if *socket == "" {
			w, e := audit.Open(file)
			if e != nil {
				return fail(e)
			}
			defer w.Close()
			sink = w
		}
		g := gateway.New(c, sink)
		var h http.Handler
		if cmd == "serve" {
			if *bind != "" {
				c.Rest.Bind = *bind
			}
			*bind = c.Rest.Bind
			h, e = server.New(c, g)
			if e != nil {
				return fail(e)
			}
		} else {
			if *caller == "" && *role == "" || *caller != "" && c.Agents != nil && (c.Agents[*caller] == "" || *role != "" && c.Agents[*caller] != *role) {
				return fail("explicit valid MCP identity required")
			}
			p := mcpproxy.Proxy{Gateway: g, Identity: gateway.Session{ID: gateway.ID(), CallerID: *caller, Role: *role, Provenance: "user_originated"}}
			if *up == "" {
				if e = mcpproxy.StdioContext(ctx, p, f.Args()); e != nil {
					return fail(e)
				}
				return 0
			}
			host, _, e := net.SplitHostPort(*bind)
			if e != nil || !net.ParseIP(host).IsLoopback() {
				return fail("static MCP identity requires loopback --bind")
			}
			p.Next = mcpproxy.HTTP(*up)
			h = p
		}
		srv := http.Server{Addr: *bind, Handler: h, ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 15 * time.Second, IdleTimeout: 60 * time.Second}
		done := make(chan error, 1)
		go func() { done <- srv.ListenAndServe() }()
		select {
		case err := <-done:
			return fail(err)
		case <-ctx.Done():
			timeout, cancel := context.WithTimeout(context.Background(), 15*time.Second)
			defer cancel()
			if err := srv.Shutdown(timeout); err != nil {
				srv.Close()
				return fail(err)
			}
			return 0
		}
	}
	return fail("unknown command")
}
