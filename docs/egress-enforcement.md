# Destination checks

```yaml
egress:
  allowlist: ["api.example.org", "docs.example.org"]
  enforce: true
```

A nonempty allowlist or enabled enforcement activates input inspection. The gateway traverses typed and nested arguments for URLs including HTTP(S), WS(S), FTP and scheme-relative references and recognizes hostname and URL fields such as `host`, `hostname`, `endpoint`, `url` and `uri`. It checks multiple URLs within a single value, handles camelCase and snake_case field names and normalizes internationalized names and IP literals before matching exact allowlist entries. Local file URIs are decoded for filesystem rules. Remote file authorities also receive host checks. Ports and paths do not restrict access. Enforced empty lists reject detected destinations.

With `enforce: false`, an unlisted destination produces a violation event and execution can proceed. With enforcement enabled, an unlisted input host raises `EgressViolationError` before execution. If a skill manifest is supplied, its declared destinations are checked after execution too.

A tool can construct destinations internally or follow redirects. DNS changes, network traffic, subprocesses and encoded destinations are outside this inspection. Enforce network restrictions with a proxy, firewall or network policy. For REST use `/authorize` before any outbound operation.
