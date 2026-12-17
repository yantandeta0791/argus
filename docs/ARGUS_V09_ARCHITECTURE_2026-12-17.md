# Argus v0.9 Architecture Specification

**Date:** 2026-12-17  
**Baseline:** `v0.8.0` (`98e9235`)  
## Approved implementation decision

The user approved a pure-Go rewrite. The Go SDK, REST v1 and MCP proxy replace the proposed in-process Python adapters. The host calls Tracker.Charge or POST /v1/spend/charge before model execution. There is no embedded LLMRouter. Successful gate decisions share one durable record. See [migration](MIGRATION_V09.md) and [current configuration](configuration.md).

## Historical proposal

The remaining design and diagrams document the original proposal. The implementation decision above supersedes conflicting runtime, adapter, audit and spending details.

**Scope:** Strictly defensive runtime security enforcement, tamper-evident auditing, offline control verification, and policy replay for AI agents.

---

## Interactive Archify Diagrams

All three standalone interactive HTML diagrams live in one folder and support click-to-drill-down navigation, header Back links, dark/light themes, pan/zoom, guided views, and Semantic Passport inspection (click any node or flow to read design contracts and sample payloads).

1. **[System Architecture Overview](../.archify/architecture-argus-v09-20261217-085800/argus-v09-system.html)** (`architecture`) — Full v0.9 runtime, trust boundaries, shared policy evaluator, Audit v2 daemon, LLMRouter fail-closed spend control, and offline `verify`/`replay` control plane. Includes 3 guided views (`Live Enforcement`, `Audit v2 & LLM Spend`, `Verify & Replay`) and drilldowns to the diagrams below.
2. **[Unified Call Contract & Gate Lifecycle](../.archify/architecture-argus-v09-20261217-085800/argus-v09-gate-flow.html)** (`workflow`) — End-to-end `begin_call` / `complete_call` / `fail_call` flow through pre-gate `call_requested`, the 6 ordered pre-call gates, post-call taint commit and sanitization, fail-closed denials, and Audit v2 commit.
3. **[Audit v2, Verify & Replay Evidence Pipeline](../.archify/architecture-argus-v09-20261217-085800/argus-v09-verify-replay.html)** (`dataflow`) — Lineage from live entry points, `argus.yaml`, and `expectations.yaml` through strict config linting, Audit v2 storage, the shared side-effect-free evaluator, `argus replay`, and `argus verify` CI outputs.

---

## 1. Executive Decision & Core Principle

Argus v0.9 makes existing runtime controls provably reachable through shipped entry points, then builds offline verification and replay on top of them. It introduces no offensive capability, no probabilistic detection models, and no new policy language.

**Non-negotiable release rule:** No control is certified, extended, or documented as enforced until an integration test proves it fires through a shipped entry point (LangChain, CrewAI, AutoGen, FastMCP, REST v1, `ToolRunner`).

**Ordered delivery phases:**
1. **Phase 0:** Control reachability & runtime contracts (blocking prerequisites)
2. **Phase 1:** Audit Schema v2 & durable hash-chain integrity
3. **Phase 2:** Offline control validator (`argus verify`)
4. **Phase 3:** Shared evaluator & offline policy replay (`argus replay`)
5. **Phase 4:** Deterministic burst limits

If a phase slips, the release slips. Nothing deferred to v0.10 moves into v0.9.

**Pre-call gate order invariant:**

```text
identity -> burst -> provenance -> permission -> declared egress -> HITL
```

HITL executes last so human operators never review a call that a deterministic gate blocks.

---

## 2. Verified v0.8.0 Baseline Defects

Three-way static inspection and live reproduction against `98e9235` identified nine concrete gaps that must be closed before certification:

| ID | Defect | v0.8.0 Evidence | Observed Impact | Fix Phase |
|---|---|---|---|---|
| **B1** | Provenance resets immediately post-call; `ContextVar` cannot propagate from child tasks/threads | `argus/adapters/langchain.py:73-78`, `crewai.py:96-101`, `autogen.py:64-69`, `mcp.py:115-122` | Restricted tool call after untrusted read succeeds through adapters | Phase 0 |
| **B2** | `ArgusMCPMiddleware` not callable on real FastMCP; `structured_content` unredacted; resources ungated | `argus/adapters/mcp.py:64, 83-88` | Handshake fails on FastMCP 2.14.7 / 3.4.16 / 4.2.10; secret leaks in structured payloads | Phase 0 |
| **B3** | Frequency gate always submits `value=1.0`; volume gate triggers on 1 byte *less* | `argus/security/gateway.py:374-378`, `argus/security/anomaly/detector.py:188-205` | 5,000 burst calls produce zero alerts; steady outputs false-block | Phase 0 & 4 |
| **B4** | Egress allowlist runs post-call and requires optional `skill_manifest` no caller passes | `argus/security/gateway.py:645-651`, `argus/security/egress/checker.py:75` | Egress enforcement unreachable from all shipped entry points | Phase 0 |
| **B5** | REST rejects HITL tools with HTTP 503; webhook HITL is synchronous I/O | `argus/cli/serve.py:62-82`, `argus/security/hitl.py:242` | Webhook HITL unreachable over REST; removing guard blocks event loop | Phase 0 |
| **B6** | Audit lacks timestamps, write ACKs, block records, restart chain continuity; logs raw HITL inputs | `argus/security/audit/log_process.py:21-41`, `chain.py:22-45`, `gateway.py:458, 470` | `audit --since` drops all rows; 70 KB events silently lost; restarts look like tampering; secrets leak in HITL logs | Phase 1 |
| **B7** | Config fails open on typos; `max_delegation_depth` ignored without registry; `spend.profiles` crashes | `argus/llm/config.py:64-65, 301-303` | Misspelled `rbca:` silently disables RBAC | Phase 0 |
| **B8** | Corpus runner catches `Exception: pass` as pass; unregistered callers keep claimed role | `argus/security/adversarial.py:145-150`, `argus/security/identity.py` | Detector `RuntimeError` scores 16/16; `resolve_role("ghost", "admin")` returns `admin` | Phase 0 |
| **B9** | Unpriced models default to `0.0` cost | `argus/llm/router.py:98`, `argus/llm/tracker.py:69-91` | New or gated models (e.g., Gemini Titanium) silently bypass hard spend caps | Phase 0 |

---

## 3. Phase 0 — Control Reachability & Runtime Contracts

### 3.1 Unified Call Contract

Replace split `pre_tool_call` / `post_tool_call` adapter invocations with a single handle-bound lifecycle:

```python
handle: CallHandle = gateway.begin_call(session, tool_name, tool_input)
clean_output = gateway.complete_call(handle, output)
gateway.fail_call(handle, error)
```

- `CallHandle` is single-use and binds `call_id`, `session_id`, `caller_id`, `effective_role`, `requested_role`, and `hop_depth`.
- All Python adapters (LangChain, CrewAI, AutoGen), FastMCP middleware, `ToolRunner`, and REST v1 adopt this contract.
- `pre_tool_call` and `post_tool_call` remain as deprecated shims bound to a default session (scheduled for removal in v0.10).

### 3.2 Provenance & Session Taint Contract (B1)

- **Gateway-owned state:** Taint lives in `SecurityGateway` keyed by `session_id` (not solely in `ContextVar`), surviving `asyncio` child tasks and copied-context worker threads.
- **Taint commit timing:** Both `complete_call` and `fail_call` taint the session *before* returning any output or error text to the model when `tools.<name>.output_trust` is `untrusted` (the default; `trusted` requires explicit opt-in).
- **Evaluation:** A tainted session always evaluates as `untrusted_retrieval`. Untainted sessions keep existing equality checks (so `system` does not satisfy `user_originated`).
- **Clearance:** A new user message does **not** clear taint because prior untrusted content remains in the LLM context. Only creating a new session or calling host-only `session.clear_taint(actor, reason)` clears it; `clear_taint` is audited and never exposed over REST or MCP.
- **Delegation:** `session.delegate(child_caller)` creates a child context that shares the parent's taint and increments `hop_depth = parent.hop_depth + 1`.
- **Adapter scoping:** Each `wrap_tools(...)` call creates one session by default; multi-user hosts must pass one `Session` per conversation.

### 3.3 Trusted Identity Contract (Registry, REST v1, MCP)

- **Registry enforcement:** When an agent registry is configured, any unknown `caller_id` is denied (fixes `resolve_role` fallback). In-process calls without a `caller_id` retain the host-supplied role and are audited with `identity_source: "host_declared"`.
- **REST authentication:** Bearer tokens map `token -> client -> allowed caller_ids -> registry role`. `argus.yaml` stores the token's environment variable name, never the raw token value.
- **Loopback guard:** When no REST clients are configured, `argus serve` binds to loopback (`127.0.0.1` / `::1`) only with one configured principal. Binding any non-loopback address without auth refuses to start.
- **REST request validation:** Mismatched `agent_role` or `caller_id` returns `403`. Client-supplied `hop_depth` may only increase depth; client-supplied `provenance` may only add taint.
- **REST v1 endpoints:**
  - `POST /v1/sessions` — issues server-generated session IDs (unknown or expired IDs are denied, preventing silent taint reset on restart)
  - `POST /v1/tool-calls` — runs `begin_call`, returns `call_id`
  - `POST /v1/tool-calls/{call_id}/output` — runs `complete_call`, returns sanitized output
  - `POST /v1/tool-calls/{call_id}/error` — runs `fail_call`
  - Legacy `POST /tool-call` is deprecated (one session per principal; documented that restart resets its session taint).
- **MCP identity:** `wrap_mcp_server(..., identity=...)` requires an explicit `identity` argument: either a static principal (shared session across clients) or a resolver returning `(caller_id, session_id)`.

### 3.4 Pre-Call Declared Egress Contract (B4)

- Renamed **declared egress** and explicitly documented as pre-call declaration enforcement—not OS/network-layer isolation (does not stop HTTP redirects, DNS rebinding, or raw sockets).
- Runs pre-call inside `begin_call` using `argus.yaml`, making it reachable from every adapter:
  - `tools.<name>.egress`: list of fixed hosts or `"none"` (validated against `egress.allowlist` at config load).
  - `tools.<name>.egress_args`: list of input field names holding URLs or hosts (validated per call).
- When `egress.enforce: true`, undeclared tools, missing named fields, and unparsable hosts fail closed. Hosts match exactly after normalization; IP literals must be explicitly allowlisted.
- Remove the unreachable post-call `skill_manifest` egress check.

### 3.5 Additional Phase 0 Repairs

- **B2 (MCP):** Inherit/implement real FastMCP middleware interface; scan and redact both `content` and `structured_content`; gate resource and prompt reads; block unscannable binary/opaque content unless the tool opts in.
- **B3 (Anomaly):** Delete the inert frequency z-score gate (replaced by deterministic burst limits in Phase 4). Convert the volume gate to one-sided spike detection with a deviation floor of `max(measured_stdev, 0.10 * baseline, 64 bytes)` (starting defaults).
- **B5 (Webhook HITL):** Execute signed webhook approvals on a bounded worker pool; deny fail-closed when the pool is full. Guard session and counter state with a single lock never held across network I/O or human wait.
- **B7 (Strict config):** Unknown top-level or nested keys fail startup (excluding scalar metadata under `policy:` and `x-` extension keys). Make `max_delegation_depth` independent of registry presence; fix `spend.profiles` parsing.
- **B8 (Corpus):** Assert exact expected exception types and redaction diffs in `argus/security/adversarial.py`.
- **B9 (Fail-closed model pricing):** Add optional `models.pricing` overrides (`input_per_1m`, `output_per_1m`) in `argus.yaml`. When any spend cap (`per_task_usd`, `per_session_usd`, `per_day_usd`) is active and neither LiteLLM nor `models.pricing` provides a rate for the resolved model, fail closed instead of recording `0.0`.

### 3.6 Phase 0 Acceptance Criteria

- Untrusted read followed by restricted call is blocked across LangChain, CrewAI, AutoGen, FastMCP, REST v1, and `ToolRunner`, including async-task and worker-thread executions.
- CI completes a real client handshake on FastMCP `2.14.7`, `3.4.16`, and `4.2.10` with zero secret leaks across `content` and `structured_content`.
- REST `/health` responds while a webhook HITL approval is pending.
- A detector raising `RuntimeError` scores `0/16` in the adversarial corpus.
- A `rbca:` typo or unpriced model under an active spend cap fails startup.

---

## 4. Phase 1 — Audit Schema v2 & Durable Integrity

### 4.1 Schema & Event Types

Every tool call writes `call_requested` **before** Gate 1 executes, followed by one decision event per evaluated gate, completion/failure, and session/taint lifecycle events:

```json
{
  "schema_version": 2,
  "seq": 42,
  "timestamp": "2026-12-17T14:00:00.123456Z",
  "event": "call_requested",
  "call_id": "call_01J...",
  "session_id": "sess_94A...",
  "tool_name": "send_email",
  "requested_role": "researcher",
  "effective_role": "researcher",
  "caller_id": "research-agent",
  "identity_source": "registry",
  "hop_depth": 1,
  "max_delegation_depth": 3,
  "declared_provenance": "user_originated",
  "tainted": true,
  "taint_source_call_id": "call_01H...",
  "policy_fingerprint": "sha256:...",
  "policy_mode": "enforce",
  "input_bytes": 184,
  "prev_hash": "...",
  "entry_hash": "..."
}
```

- **Privacy invariant:** Raw tool inputs and outputs are never written to `audit.jsonl`, including on HITL approval/denial records. Only `input_bytes` / `output_bytes` are stored.
- **Canonical policy fingerprint:** Computed as SHA-256 over the normalized effective policy plus evaluator version, excluding secret values. `policy.hash` in YAML becomes a display label only and cannot override the computed fingerprint.

### 4.2 Durability, Restart Continuity & Truncation Detection

- **Write-flush-ACK:** The audit daemon assigns `timestamp` and monotonic `seq`, appends and flushes to disk, updates in-memory chain head *only after successful write*, and returns an ACK over the Unix socket. Missing ACK, write failure, or oversized payload raises `AuditUnavailableError` (fail-closed).
- **Restart continuity:** On startup against an existing v2 file, the daemon reads and verifies the last valid entry to resume `prev_hash` and `seq`. A torn or corrupted tail starts a new segment marked with a `chain_break` event. Existing v0.8 (v1) logs remain untouched.
- **Head checkpoints:** Persist latest `seq:entry_hash` in a companion checkpoint file and expose `argus audit --verify-chain --expect-head <seq>:<hash>` for verification against an externally stored head. (Document explicitly that a local-only checkpoint cannot defend against an attacker with write access to both files.)

### 4.3 Phase 1 Acceptance Criteria

- Hash chain verifies cleanly across process restarts.
- Deleting the trailing record is detected against the checkpoint head.
- Full-disk write error blocks the tool call (`AuditUnavailableError`).
- Oversized (70 KB) event fails loudly instead of dropping silently.
- `argus audit --since` accurately filters `audit.jsonl` rows by daemon timestamp.

---

## 5. Phase 2 — Offline Control Validation (`argus verify`)

```bash
argus verify --config argus.yaml [--expect expectations.yaml] \
             [--format text|json] [--require rest,mcp]
```

- **Execution model:** Runs completely offline against a temporary audit log and local webhook stub—never executes real tools or contacts external networks.
- **Checks performed:**
  1. Strict `argus.yaml` lint (catches fail-open typos, missing egress declarations, unpriced capped models).
  2. Built-in control fixtures across gateway gates (identity, burst, provenance, RBAC, declared egress, HITL, PromptShield, SecretRedactor, volume gate) and engine controls (spend-cap `ABORT`).
  3. Shipped entry-point reachability checks (adapters, REST v1, FastMCP).
  4. Audit chain verification (`verify_chain` exposed via CLI).
  5. User-authored policy intent assertions (`expectations.yaml`):

```yaml
expectations:
  - id: reader-cannot-send-after-taint
    caller_id: research-agent
    tool: send_email
    session: tainted
    expect:
      outcome: block
      gate: provenance
```

- **Reporting & exit codes:**
  - Every result records `control`, `entry_point`, `layer` (`gateway` or `engine`), and `status` (`pass`, `fail`, `error`, `shadow`, `not_configured`, `skipped`). Only `pass` certifies enforcement.
  - Exit `0`: no failures/errors. Exit `1`: failed control, failed expectation, or a `--require`d entry point skipped. Exit `2`: config or runtime error.
- **Acceptance criteria:** Disabling any single control causes its own fixture to fail; any unexpected exception reports `error` (never `pass`).

---

## 6. Phase 3 — Shared Evaluator & Offline Policy Replay (`argus replay`)

```bash
argus replay --audit audit.jsonl --policy candidate.yaml \
             [--format text|json] [--fail-on newly_allowed,newly_blocked]
```

- **Single evaluator:** Extract pure, side-effect-free `argus/policy/evaluator.py` covering **delegation depth, provenance/taint, and Casbin RBAC**. Both live `SecurityGateway` and `argus replay` call this exact function so replay cannot drift from runtime enforcement.
- **Taint recomputation:** Replays `call_requested`, `call_completed`, `call_failed`, and `taint_cleared` events per session using the candidate policy's `tools.<name>.output_trust`.
- **Classification:** Each historical call is classified as `unchanged`, `newly_blocked`, `newly_allowed`, or `not_replayable`.
- **Explicit honesty boundaries:**
  - v1 (v0.8) audit records report `not_replayable`.
  - Candidate changes to HITL, declared egress, burst limits, volume anomaly, PromptShield, or SecretRedactor are explicitly listed as not evaluated (raw payloads are not logged).
  - Broken audit chains exit `2` unless explicitly overridden.
  - Report header states that replay compares recorded calls and does not model changed agent trajectories under a new policy.
- **Acceptance criteria:** Replaying an Audit v2 log against its own original policy reproduces 100% of recorded decisions for delegation, provenance, and RBAC.

---

## 7. Phase 4 — Deterministic Burst Limits

```yaml
limits:
  burst:
    mode: shadow          # default; set to enforce to block
    window_seconds: 60
    max_calls: 100
    max_distinct_tools: 12
```

- **Scope & accounting:** Tracked per `caller_id` across sessions (so opening fresh sessions does not reset caps; calls without a `caller_id` fall back to `session_id`). Attempts denied by other gates count toward the window; attempts blocked by burst itself do **not** count, allowing retry loops to recover once the window slides.
- **Validation & shadow interaction:** Both `max_calls` and `max_distinct_tools` are required whenever `limits.burst` is present. Global `policy.mode: shadow` forces burst into shadow mode.
- **State:** Bounded in-memory per-caller rolling windows guarded by the Phase 0 non-I/O state lock (reset on restart; cross-process persistence deferred to v0.10).
- **Acceptance criteria:** Call `max_calls + 1` blocks through both REST v1 and MCP; concurrent calls cannot exceed the cap; shadow mode records `would_block` without blocking.

---

## 8. Frontier Cyber Model Readiness (Gemini Titanium)

Google DeepMind's **Gemini Titanium** (launched `2026-12-16`; `$6/M` input, `$30/M` output) is gated behind Google Cloud's **Fairwind Beacon** vetting program. Argus does not block v0.9 on Titanium access, but aligns with it in two ways:

1. **Runtime governance for vetted deployments:** Organizations qualifying for Fairwind Beacon need deterministic containment (session taint, declared egress, burst caps, audited HITL, fail-closed spend caps)—the exact controls shipped in v0.9 Phases 0–4.
2. **Selective LiteLLM routing (post-vetting):** `LLMRouter` (`argus/llm/router.py`) already routes per-state and per-task models via LiteLLM. Once vetted, Titanium can be routed exclusively to high-leverage defensive states (`VERIFY`/`REFLECT`, patch drafting, SecOps `audit.jsonl` triage, or v0.10 offline AI red-teaming of `SecurityGateway`), backed by Phase 0's **B9 `models.pricing` fail-closed spend control**.

---

## 9. Breaking Changes, Migration & Deferred v0.10 Roadmap

### Breaking changes (`v0.8.0` -> `v0.9.0`)
- Unknown YAML keys in `argus.yaml` fail startup (previously silently ignored).
- Unregistered `caller_id` values are denied when a registry is configured (previously fell back to claimed role).
- `wrap_mcp_server` requires an explicit `identity` argument.
- `egress.enforce: true` blocks tools without an explicit `egress` / `egress_args` declaration.
- Persistent session taint blocks restricted calls after any default (`untrusted`) tool read until operators explicitly classify safe tools as `output_trust: trusted`.
- Spend caps fail closed on unpriced models unless `models.pricing` is declared.
- REST `argus serve` refuses non-loopback binds without configured bearer-token clients.

### Explicitly deferred to v0.10
- **OPA/Rego interoperability** — reconcile `README.md:563-567` and `docs/policy-shadow-mode.md:106` in the first v0.9 PR (matching `docs/market-analysis-2026.md:47`, which notes OPA should follow a stable action schema and test corpus—Audit v2, `evaluator.py`, and `verify` establish that foundation). Also update `docs/provenance.md` and `docs/egress-enforcement.md`.
- SQLite/external shared state, anomaly baseline persistence (`ANOM-08`), and multi-worker `argus serve`.
- Session-level sensitivity labels for trusted-read-to-external-send flows.
- Evaluation of Markov sequence models (`ANOM-07`) against Audit v2 corpora.
- SARIF export and expanded OWASP reporting (retain existing `owasp_ref` in v0.9).
- LlamaIndex adapter (`ADPT-08`) on the unified call contract, and removal of deprecated shims / legacy `/tool-call`.
- Unscheduled backlog: Redis/Qdrant memory, OCI skill registry, Ollama validation.

---

## 10. Architectural Trade-Offs (Pros & Cons)

**Pros**
- Closes every verified gap between documented claims and actual runtime behavior across shipped adapters.
- `argus verify` produces reproducible CI evidence through real entry points rather than mocked unit tests.
- Single evaluator eliminates policy drift between live enforcement and `argus replay`.
- Keeps 100% of v0.9 controls deterministic, explainable, and low-dependency.

**Cons**
- Breaking upgrade for loose v0.8 configs; requires explicit migration notes and `output_trust` tuning.
- Heavy repair investment up front (Phases 0–1) before new headline CLI features appear.
- Write-flush-ACK audit delivery adds per-call latency (must benchmark in Phase 1).
- Still does not provide OS/container network isolation or multi-host shared state in v0.9; REST relies on the authenticated host to separate end-user sessions faithfully.
