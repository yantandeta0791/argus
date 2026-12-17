# Approval webhooks

Enable `tools.NAME.require_approval`. Configure `hitl.webhook_url`, `secret_env`, `workers` and `timeout_seconds`. Use HTTPS outside loopback.

Verify the exact body with HMAC-SHA256 using the named environment secret. Compare the signature in constant time against `X-Argus-Signature` in `sha256=<hex>` format. The payload includes call metadata, redacted `tool_input` and `input_sha256` over the original normalized Go JSON. Treat the body as sensitive even after redaction.

Reply HTTP 200 with `{"decision":"approve"}` or `{"decision":"deny"}`. Legacy `{"approved":true}` is accepted. Missing credentials, timeouts, redirects and saturated workers deny the call.
