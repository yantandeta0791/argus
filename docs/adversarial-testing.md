# Offline validation

Run `argus verify --config argus.yaml --require rest,mcp --expect expectations.yaml`. Built-in probes use isolated fixture tools, temporary audit storage and a signed loopback approval stub. REST uses the configured bind and credentials. Add expectations to exercise actual policy decisions.

```yaml
expectations:
  - id: allowed-url
    caller_id: research-agent
    tool: fetch
    input: {url: "https://example.org"}
    expect: {outcome: allow}
  - id: denied-url
    caller_id: research-agent
    tool: fetch
    input: {url: "https://other.invalid"}
    expect: {outcome: block, gate: egress}
```

The corpus covers prompt attacks, credential formats, Unicode obfuscation and benign controls. Run `go test -race -count=1 ./...` for protocol and recovery regressions. A shadow result records detection without blocking. A not_configured result gives no assurance for that control.
