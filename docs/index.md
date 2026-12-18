# Argus Documentation

| Document | Contents |
|---|---|
| [security-model.md](security-model.md) | The deterministic guarantee, gate order, exception hierarchy, trust boundaries |
| [configuration.md](configuration.md) | Full `argus.yaml` field reference: models, spend caps, gateway config |
| [provenance.md](provenance.md) | **v0.5** — instruction provenance, Gate 0.75, adapter tagging, REST API |
| [egress-enforcement.md](egress-enforcement.md) | **v0.6** — enforce vs log-only egress modes, network-layer defense in depth |
| [adversarial-testing.md](adversarial-testing.md) | **v0.6** — the attack corpus, how to run it, published detection scope |
| [policy-lifecycle.md](policy-lifecycle.md) | **v0.6** — policy metadata stamp, config hashing, operational lifecycle |
| [webhook-hitl.md](webhook-hitl.md) | **v0.7** — signed operator approval over HTTP, request/response contract, failure semantics |
| [policy-shadow-mode.md](policy-shadow-mode.md) | **v0.8** — safe policy observation, decision evidence, rollout procedure, threat model |
| [skills.md](skills.md) | Skill manifests, trust tiers, lifecycle stages |

## Execution order

Identity, provenance, permission, destination checks, frequency checks and approval precede execution. Output screening, redaction, size checks and manifest checks follow it. Review the [security model](security-model.md) for limits and audit behavior.
