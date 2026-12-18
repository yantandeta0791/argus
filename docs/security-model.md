# Security model

## Trust boundary

The application owns configuration, identity, session boundaries, tool registration and execution. Give the agent only mediated tools. Python wrappers cannot isolate hostile in-process code, prevent direct socket or filesystem use, or protect a raw tool retained elsewhere. Use separate processes, OS permissions, restricted credentials and network controls for those boundaries.

## Before execution

1. **Identity and delegation** resolve a registered caller and enforce maximum hop depth. A nonempty registry rejects missing or unknown callers.
2. **Provenance** checks the active instruction source for restricted tools.
3. **Permission** evaluates role, tool globs and argument predicates. Deny wins. Empty grants deny under enforcement.
4. **Egress** examines recognized URL and hostname arguments before the tool can run.
5. **Frequency** counts attempts in the trailing second. By default, the learned detector starts scoring at six attempts per second with a minimum standard deviation of two. A separate burst check uses a reference of 12 attempts per second and blocks at 20 under the default thresholds, including after baseline expiry. Only normal observations update the baseline. A separate optional hard cap counts all attempts in the configured sliding window. WARN records a decision. ESCALATE requests approval or surfaces an escalation. BLOCK prevents execution.
6. **Approval** combines an anomaly escalation and any required tool approval. Only after all gates pass does the gateway send `tool_call_pre`.

Use `SecurityGateway.execute` for async execution of a callable accepting the input as keyword arguments. The SDK also provides paired `pre_tool_call` and `post_tool_call` methods and async `apre_tool_call` and `apost_tool_call`. Pair calls sequentially in the same execution context. Async methods dispatch blocking gateway work to threads.

## After execution

PromptShield checks string keys and values for normalized injection patterns. SecretRedactor masks recognized credentials, email addresses and sensitive fields. These detectors can miss encoded or novel data and can flag benign content. Text longer than 1,048,576 characters fails the shield. Custom patterns use time-limited matching. The gateway retains clean standard value types and NumPy arrays. Structured objects such as documents and dataclasses can become plain containers. Excluded Pydantic fields are inspected and omitted from returned mappings. Invalid UTF-8 strings and nesting beyond 128 levels are rejected. It decodes bytes as UTF-8 with replacement. Uninspectable and cyclic payloads fail closed. FastMCP applies the same checks to tools, embedded resources, `resources/read` and `prompts/get`. Grant the latter two method names explicitly in restrictive policies.

The volume detector tracks cleaned output size separately for each caller and tool. Scoring starts at 1,024 characters by default. The standard deviation has a floor of 4,096 characters or one quarter of the prior moving average, whichever is larger. With default thresholds, blocking requires an increase of at least 16,384 characters. Warning samples update the baseline at half weight. Escalations and blocks do not update it. A block or denied volume escalation replaces the output with a suppression message. A supplied skill manifest also undergoes a destination check. The gateway then records `tool_call_post`. A post-call failure can suppress a result but cannot reverse external side effects.

## Evidence and recovery

The local audit daemon recovers the last digest on startup, locks the log, restricts the log and socket to mode 0600 and accepts newline-delimited records up to 4 MiB. It acknowledges an append after flush and fsync. A missing ACK, timeout or error raises `AuditUnavailableError`. A timeout may occur after a successful append. Investigate before retrying a side effect.

```sh
argus audit verify runs/audit.jsonl
argus audit --log runs/audit.jsonl --type permission --severity HIGH
```

On upgrade, each legacy v0.8.0 genesis reset produces a historical break. For logs up to 8 KiB, startup checks all links and warns about legacy resets. For larger logs, startup checks the final link against the canonical SHA-256 digest of the penultimate record. Recovery reads at most two records plus a partial block. An attacker who rewrites both records or changes only the final payload can evade this check. Use a trusted external checkpoint for tail integrity. Run full verification to detect historical breaks and invalid links. A torn last line stops startup. Preserve the original file and restore a verified complete prefix from trusted evidence before restarting. The daemon closes on parent pipe EOF, including after SIGKILL.

Each entry links to the previous entry's canonical SHA-256 digest. The chain alone cannot detect removal of a suffix, modification of the final record or an attacker rewriting the entire chain. Pass a trusted callback as `verify_chain(path, checkpoint=callback)` to receive the verified head digest for external signing, storage or comparison. Protect the external record separately. Local `security.jsonl` is a best-effort event stream. The durable ACK applies to the audit log only.

Skill verification rejects symlinks, bytecode and cache directories. Protect the manifest and verify before loading code. A hash supplied by the same untrusted party as the code cannot establish authorship.
