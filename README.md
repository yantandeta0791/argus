# Argus v0.9 · Go

Argus checks proposed agent calls, filters results, and records decisions in a durable JSONL chain. The Go SDK, REST service and MCP proxy use the same gateway. The Go migration replaces the Python runtime. Hosts using Python frameworks can integrate over REST or MCP. The previous Python imports, provider router and legacy endpoint are unavailable.

```sh
go build -o /tmp/argus ./cmd/argus
/tmp/argus demo
/tmp/argus verify --config argus.yaml --require rest,mcp
/tmp/argus serve --config argus.yaml
```

The sample policy binds a single research principal to loopback. Any local client can use that identity. For other binds configure `rest.clients` with a mapping such as `frontend: {token_env: ARGUS_TOKEN, caller_ids: [research-agent]}` and provide TLS at the service boundary. Use `Authorization: Bearer ...`. Compose uses host networking to preserve loopback and needs host networking support. Run a single process per policy state.

## Migrating from v0.8

Replace Python adapters and LLMRouter with the Go SDK, REST v1 or MCP and explicit spend charges. Move permissions to `rbac.rules`, `policy_mode` to `policy.mode` and `egress_allowlist` to `egress.allowlist`. Start a fresh audit file. See the [migration guide](docs/MIGRATION_V09.md).

## Call flow

Send JSON POST requests with `Content-Type: application/json`. Before each model invocation POST `{"session_id":"…","task_id":"…","model":"example","input_tokens":100,"output_tokens":200}` to `/v1/spend/charge`. Proceed only on success. Each task budget is scoped to a session and task ID. Use a new session for a new run.


1. POST `{"caller_id":"research-agent"}` to `/v1/sessions`. Keep the returned `session_id` for one conversation. Sessions expire after 24 hours or a restart.
2. POST `{"session_id":"…","tool_name":"read","tool_input":{}}` to `/v1/tool-calls`. Execute only after success. A 403 denies the call. Audit failure returns 503.
3. POST `{"session_id":"…","output":"…"}` to `/v1/tool-calls/{call_id}/output` and use only the returned output. On failure post `{"session_id":"…","error":"…"}` to the corresponding `/error` endpoint. Error details are discarded.

For Go, import `github.com/yantandeta0791/argus/pkg/argus`. Load policy with `Load`, open a private file with `OpenAudit`, and pass both to `New`. Keep the configuration immutable. Use `Session` with a unique ID and explicit provenance. Call `BeginCall` before execution and consume the handle once with `CompleteCall` or `FailCall`. Only the host can call `ClearTaint`. Reserve spend through `Tracker.Charge` before model execution using upper bounds for input and output. Rates are USD per million tokens. Counters live in memory and daily limits use UTC.

For MCP, run `argus mcp-proxy --caller-id research-agent -- child-command args` or use `--bind 127.0.0.1:8081 --upstream http://127.0.0.1:8082/mcp` for JSON POST. One static identity shares one session. Use separate processes for separate trust boundaries. Stdio multiplexes requests and answers upstream pings. HTTP accepts JSON and SSE responses and relays MCP session headers. Task methods and asynchronous tool calls are disabled. Policies use the tool name, `resources/read` or `prompts/get`. Binary output requires `allow_binary: true`.

Approval tools require an environment secret named by `hitl.secret_env`. Validate `X-Argus-Signature` as `sha256=<hex>` HMAC-SHA256 over the exact POST body and reply HTTP 200 with `{"approved":true}`. The body includes redacted input and a SHA-256 digest. See [approvals](docs/webhook-hitl.md). Missing secrets, busy workers and timeouts deny approval.

## Verification and audit

```sh
argus audit --file audit.jsonl --verify-chain
argus audit --since 2026-12-17T00:00:00Z --shadow-summary
argus replay --audit audit.jsonl --policy argus.yaml --fail-on newly_allowed
argus verify --config argus.yaml --expect expectations.yaml --format json
```

The offline suite uses isolated fixture tools, a temporary log, a signed approval stub and the configured REST identity settings. Use [expectations](docs/adversarial-testing.md) to test real permissions and arguments. Only pass certifies a fixture. Exit 1 indicates failed checks or selected replay changes. Exit 2 indicates invalid configuration or runtime failure.

Each append syncs the file and replaces `audit.jsonl.head` before acknowledgment. Store `seq:entry_hash` externally and pass it to `--expect-head`. Anyone able to rewrite both local files can replace the chain. Damaged logs move to a `.broken-*` segment on restart. Keep v1 logs separate. For a single writer across processes run `argus auditd --socket /private/path/argus.sock` and pass the same `--socket` to each client. Use a restricted directory.

Replay compares only identity/depth, provenance and permissions on recorded requests. It cannot predict different agent trajectories. Payloads are absent. Use [shadow mode](docs/policy-shadow-mode.md), [provenance](docs/provenance.md) and [declared egress](docs/egress-enforcement.md) to plan rollout. OPA/Rego is deferred to v0.10.
