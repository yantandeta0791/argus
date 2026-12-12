# Keep Cortex isolated from the enforcement runtime

The existing product is a security library. Add an opt-in retail application that calls its permission enforcer without changing the core runtime or its default configuration. This preserves existing integrations at the cost of a separate entry point.
