# Go v0.9 declared egress

With `egress.enforce: true`, declare `egress: none`, fixed hosts such as `egress: [example.org]`, or top-level fields such as `egress_args: [url]` per tool. Fixed hosts must match `egress.allowlist` at load. The gateway checks each named argument before approval and execution. Hosts use normalized exact matches. Include IP literals explicitly.

This checks declarations only. Apply network isolation separately for redirects, DNS rebinding, raw sockets and tools that ignore their declarations. OPA/Rego is deferred to v0.10.
