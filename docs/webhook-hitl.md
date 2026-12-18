# Webhook approvals

```yaml
tools:
  publish:
    require_approval: true
hitl:
  webhook_url: "${APPROVAL_URL}"
  webhook_secret: "${APPROVAL_SIGNING_KEY}"
  webhook_timeout_seconds: 30
  require_signed_response: true
```

Configure a trusted HTTPS responder and grant the caller permission independently. Missing referenced environment variables fail config loading. The gateway sends a JSON POST including `request_id`, `tool_name`, redacted `tool_input`, `caller_id`, `hop_depth`, `max_depth`, `provenance`, optional anomaly context and Unix `expires_at`. Treat all arguments as untrusted. Redaction can remove information needed for approval. Deny when context is insufficient.

With a secret configured, requests carry `X-Argus-Signature: sha256=<hex>`. Calculate HMAC-SHA256 over the exact transmitted body bytes with the UTF-8 secret. Compare in constant time before acting. Reject expired or duplicate requests.

Return HTTP success with JSON `{"decision":"approve","request_id":"<original ID>"}` or a deny decision. Sign the exact response bytes using the same scheme and header. A supplied signature always requires a valid secret, signature and matching ID. Configuring `webhook_secret` requires signed responses by default. A legacy responder can opt out with `allow_unsigned_response: true` and no explicit signature requirement. This permits unsigned decisions without an ID and weakens replay protection. Explicit `require_signed_response: true` always takes precedence. A supplied but mismatched ID always fails.

Async calls await HTTP directly. Invalid decisions, malformed HTTP, transport failures and timeouts deny the action and produce a negative `hitl_decision` record. Without a webhook, a tool that requires approval returns HTTP 503 on the sidecar. Interactive SDK calls can use terminal approval. Timed non-TTY prompts deny immediately.
