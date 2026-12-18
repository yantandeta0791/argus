# Configuration

Run `argus config validate` from the project directory, or `argus config validate path/to/argus.yaml`. Unknown root and section fields are errors. The full schema is in [schema.py](../argus/policy/schema.py). Load policies in Python with `argus.policy.config.load_gateway_config(raw)`.

```yaml
policy:
  name: workspace
  version: "1"
  mode: enforce
models:
  default: openai/gpt-4o-mini
  states: {COMMIT: null}
  tasks: {}
spend:
  per_task_usd: 1
  per_session_usd: 2
  per_day_usd: 5
  profiles:
    small: {per_day_usd: 1}
rbac:
  roles:
    agent:
      allow:
        - list_workspace
        - tool: read_*
          allowed_paths: ["/srv/docs/*"]
          denied_paths: ["/srv/docs/private/*"]
          arg_patterns: {format: "text|json"}
        - tool: fetch_doc
          allowed_hosts: ["docs.example.org"]
          denied_hosts: ["admin.example.org"]
      deny: ["delete_*"]
agents:
  max_delegation_depth: 3
  registry: {}
tools:
  fetch_doc:
    require_approval: true
    provenance_required: user_originated
hitl:
  timeout_seconds: 30
secrets:
  patterns: ['INTERNAL-[0-9]{6}']
prompt_shield:
  patterns: ['override local policy']
egress:
  allowlist: ["docs.example.org"]
  enforce: true
anomaly:
  enabled: true
  window_seconds: 60
  min_observations: 10
  min_rate_per_second: 6
  min_egress_chars: 1024
  max_calls_per_window: 60
  max_callers: 1024
  spike_multiplier: 2
  warn_z: 2
  escalate_z: 3
  block_z: 4
```

## Policy

The CLI uses role `agent`. Only registered tools can execute. A policy grant does not load code. `enforce` denies absent grants, `shadow` records permission and provenance denials as `would_block` and `permissive` explicitly grants unmatched actions. Explicit deny still wins in permissive mode. SDK users can also select `PolicyConfig(permissive=True)`.

Tool names support case-sensitive shell globs in RBAC and `tools`. Exact approval or provenance settings override globs for that setting. Otherwise any matching approval requirement applies and all matching specific provenance requirements must hold.

Paths are expanded and resolved before matching. Matching ignores case on macOS and Windows. Path grants apply to path arguments, including file URIs. When path arguments are absent, inferred paths outside content fields can supply a target. Explicitly null optional path fields allow a call with no target. Path denials also inspect other fields for sensitive paths and traversal. Use canonical path globs, including for home directories and symlink targets. Hosts are lowercased and IP literals canonicalized. A role constraint applies across its grants. An allow rule applies only to that grant.

| Constraint | Allow rule or role | Deny rule |
|---|---|---|
| `allowed_paths` or `paths`, `allowed_hosts` | Every target must match. A target is required except for explicitly null optional paths. | Any matching target triggers the predicate. |
| `denied_paths`, `denied_hosts` | Any matching target fails the grant. | Any matching target triggers the predicate. |
| `arg_patterns` | Each named argument must exist and every leaf must fully match. | Search individual leaves and space-joined arguments, including multiline text. |

Within a deny rule, the two path lists form one set of matching paths and the two host lists form one set of matching hosts. Separate predicate groups must all match. Use separate rules for independent denials. Arguments over 131,072 characters and regex timeouts fail closed.

When SDK and registry depth limits are both supplied, the lower value wins. A registry entry such as `worker: {role: agent}` maps a caller ID to its role. The bundled CLI supplies no caller ID. Use an adapter or authenticated sidecar for registry-based calls. Detector windows use in-process state with least-recently-used caller eviction. They reset on restart.

## Models and costs

Model selection uses a task override, then a state entry, then the default. The CLI task ID is `cli-run`. A null state skips the call unless a task override applies. Provider keys include `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` and `AZURE_API_KEY`. Configure provider endpoints through the provider environment. Never commit credentials.

`ARGUS_SPEND_PROFILE` selects a named set of caps in place of the flat caps. Omitted limits are disabled. The CLI records provider-reported costs in the UTC daily ledger at `<trace-dir>/memory.db`. Runs sharing the directory share the total. One writer should own a trace directory at a time. Unreported charges and separate directories are outside this limit. Budget checks happen at state boundaries.

Optional `otel` accepts `exporter`, `endpoint` and `headers`. Header values can reference environment variables. Trace and security streams use the run or serve output directory.

## REST sidecar

Install the `rest` extra. Add a token mapping with its value supplied through the environment.

```yaml
auth_tokens:
  "${ARGUS_WORKER_TOKEN}": {caller_id: worker, role: agent}
```

Alternatively set `ARGUS_SERVE_AUTH_TOKENS` to a JSON object with the same token-to-principal structure. It takes precedence. Run `argus serve --config argus.yaml`. The default address is `127.0.0.1:8080`. The CLI requires credentials unless explicitly started with `--insecure-allow-unauthenticated`. `build_app(gateway)` is unauthenticated by default for embedded use. Protect network traffic with TLS.

Send `Authorization: Bearer <token>` on POST requests. Authenticated identity overrides request role and caller fields. The caller supplies hop depth and provenance. A standalone request cannot establish a trusted user turn. [Provenance-restricted actions](provenance.md) require an active SDK turn. Health at `GET /` is public.

1. POST `/authorize` with `{"tool_name":"list_workspace","tool_input":{}}`. Execute locally only after an allow.
2. POST `/filter` with the returned `decision_id` and `tool_output`. Use only the filtered output. The ID is single-use, principal-bound, local to one process and valid for five minutes. At most 128 decisions per caller and 4,096 in total can be pending. Anonymous requests share one quota.
3. For combined evaluation, POST `/tool-call` with the authorization fields and optional `tool_output`. This endpoint evaluates data supplied by the caller. It cannot prevent work already performed by the client.
