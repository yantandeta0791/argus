# Policy identity

`policy.name` and `policy.version` label the policy for operators. The YAML loader computes `policy_hash` over canonical, sorted JSON for policy-relevant configuration, including spend settings. It includes the sorted, unique caller ID and role pairs while excluding bearer token strings, model selection, telemetry and the caller-supplied `policy.hash`. Rotating a bearer token for an unchanged principal leaves the digest stable, including while both tokens are active. The digest identifies the supplied policy document before environment expansion. Record the effective environment, selected spend profile and deployed code version separately.

Gateway audit records include UTC `timestamp`, `invocation_id`, `gate`, `outcome`, `policy_metadata`, role, tool, caller, depth and provenance. The flat policy fields remain available for older readers. Events from one invocation share an ID. Raw SDK configurations can supply their own metadata.

Validate before rollout, record the approved digest outside the runtime and compare it with fresh audit records. [Verify the chain](security-model.md) and independently protect the last digest. A digest alone does not authenticate a configuration.
