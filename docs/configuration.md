# Go policy configuration

Use [the sample](../argus.yaml) and the [migration table](MIGRATION_V09.md). Run `argus verify --config argus.yaml` after edits.

- Map agent IDs to roles in `agents`. Delegation depth defaults to 3. Omitting RBAC allows all permissions. An empty RBAC mapping is invalid. A rules list defaults to deny and matching denials win.
- Declare each tool's output trust, required provenance, approval and egress. Use `egress: none` only without URL arguments. When enforcing, hosts in `egress_args` must satisfy both the global allowlist and any tool host list.
- Set `secrets.patterns` to a list of Go regular expressions. Built-in detectors remain active.
- Configure `limits.burst` with positive max_calls and max_distinct_tools. Set `limits.volume.mode` to shadow (default) or enforce. Volume uses up to 64 samples per caller and tool.
- For REST, set `rest.bind` and map each client to `token_env` and `caller_ids`. Unauthenticated access requires a loopback IP and exactly one agent.
- Model rates use `input_per_1m` and `output_per_1m` in USD. Explicit zero rates support free models. Counters live in process memory. Start a new session per run when reusing task IDs.
