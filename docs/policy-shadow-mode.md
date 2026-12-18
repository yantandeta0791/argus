# Shadow rollout and decision evidence

Set `policy.mode: shadow` to record how enforcement would affect a trusted workload. A provenance mismatch or permission denial produces `would_block` and evaluation continues. This can allow real side effects. Use isolated data and restricted tool credentials. Identity, delegation, enforced egress, anomaly handling, approval, injection filtering, redaction and audit availability remain active.

```sh
argus config validate
argus audit --shadow --summary --log runs/audit.jsonl
argus audit --shadow --log runs/serve/audit.jsonl
argus audit verify runs/audit.jsonl
```

Without `--log`, shadow and summary commands use `runs/audit.jsonl`. Ordinary browsing defaults to `runs/security.jsonl`. The shadow summary includes only `policy_decision` records with explicit shadow mode. It reports decision count and distinct nonempty invocation IDs separately. Older records without an invocation ID contribute no known invocation. Several gates can evaluate the same call, and one call can produce several would-blocks.

Review violations by hash, gate, tool and rule. Investigate unexpected grants and denials. Roll out `enforce` in a limited environment and check fresh audit evidence. Changing the mode changes the [policy hash](policy-lifecycle.md).
