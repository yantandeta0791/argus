# Security model

Trusted hosts authenticate callers, retain session IDs, supply provenance and charge model usage. Always wait for authorization before execution and release only the filtered response. A host that skips the gateway can bypass its controls. Declared egress checks require separate network enforcement.

The gateway checks identity and depth, burst, provenance, permissions, declared egress and approval in order. Untrusted completions and failures taint the session. The host can clear taint with an audited actor and reason. Pattern matching cannot detect every injection or credential. Treat opaque binary exceptions as trusted paths.

Restrict audit directory access and store independent head checkpoints. Local hashes alone cannot detect replacement of both files. Use separate processes for separate MCP identities. Loopback access trusts local processes. Terminate TLS at the service boundary, list non-loopback hostnames in `rest.allowed_hosts` (`GET /health` is exempt), and close finished REST sessions via `DELETE /v1/sessions/{id}` (idle timeout 30m, max TTL 24h).
