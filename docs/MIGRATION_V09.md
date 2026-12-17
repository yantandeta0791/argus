# Migrating from v0.8 to v0.9

Build the Go binary with `go build -o /tmp/argus ./cmd/argus`. Replace in-process Python adapters with the Go SDK, REST v1 or the MCP proxy. The host owns model selection, tool execution and provider credentials. Replace automatic LLMRouter accounting with an explicit charge before each model invocation.

Start from [argus.yaml](../argus.yaml). Translate the old gateway settings as follows.

| v0.8 setting | v0.9 policy |
| --- | --- |
| permissions | rbac.rules with role, tool and effect |
| policy_mode | policy.mode |
| egress_allowlist and egress_enforce | egress.allowlist and egress.enforce |
| provenance_required per tool | tools.NAME.requires_provenance |
| anomaly | limits.burst and limits.volume.mode |
| approval tools | tools.NAME.require_approval and hitl.webhook_url |
| spend caps | Keep spend.per_task_usd, per_session_usd and per_day_usd. Supply models.pricing for every selected model. |

Keep v1 logs archived and choose a new v2 audit path. Set the environment variables named by client and webhook settings. Run `argus verify --config argus.yaml --require rest,mcp` and add customer-specific expectations before rollout. Review shadow decisions before enabling enforcement. Old Python imports and the previous HTTP endpoint are unavailable.
