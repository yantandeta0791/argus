# Go v0.9 provenance

The gateway records untrusted results and failures by session ID before returning. A new turn leaves taint intact. `Session.Delegate` shares the ID and increases depth. Use `output_trust: trusted` only for reviewed sources.

A tool with `requires_provenance: user_originated` rejects both system and untrusted retrieval. REST clients can add taint with `provenance: untrusted_retrieval`. Only a host can clear taint with `ClearTaint(ctx, sessionID, actor, reason)`. Remove contaminated context first. Keep actor and reason free of secrets. OPA/Rego is deferred to v0.10.
