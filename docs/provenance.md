# Instruction provenance

Use `tools.send_email.provenance_required: user_originated` to restrict the action to a fresh user instruction. The gateway compares the current source before permission checks. Other accepted sources are `untrusted_retrieval` and `system`. The configuration value `any` skips the restriction.

```python
from argus.security.provenance import user_turn

with user_turn():
    document = wrapped_fetch.invoke({"query": "invoice"})
    # A subsequent user-only action in this turn is now blocked in enforce mode.
```

Start the scope in trusted host code before the framework runs and keep it open until all child tasks finish. A successful adapter, ToolRunner or direct gateway post-call marks the entire turn as `untrusted_retrieval`. Child tasks inherit the same taint flag. Exiting restores the parent context. Begin a new turn only when a new user instruction arrives. Never clear taint between tools that still share retrieved context.

In enforcement mode, a tool that requires a specific source fails closed without an active `user_turn()`. Setting a provenance label by itself cannot establish a trusted turn. A detached framework task without that context will also be denied. Shadow mode records the decision as `would_block`.

Standalone REST requests have no shared Python turn. Their `provenance` field supplies an audit label and cannot authorize a restricted tool. Use the in-process gateway inside a trusted turn for those actions. The `any` setting leaves the tool unrestricted by this gate.
