# Policy shadow mode in Go v0.9

Set `policy.mode: shadow` to record `would_block` for permissions, provenance, declared egress and burst limits. Identity, approval, output checks and audit failures remain enforced. A local burst mode defaults to shadow and requires both thresholds. Windows count attempts across sessions by caller, falling back to session ID. Burst denials do not consume additional slots.

Inspect `argus audit --shadow-summary`. A shadow result in `argus verify` does not certify enforcement. Set both modes to enforce before relying on burst denials. The fingerprint includes the evaluator version and effective configuration. `policy.hash` is only a display label. OPA/Rego is deferred to v0.10.
