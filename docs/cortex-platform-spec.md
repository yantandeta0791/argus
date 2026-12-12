# Cortex extension to #10

An analyst selects one or more named sources to review an account. Show matched records with source identifiers and an optional attributed synthesis. A second connection to the same vendor must have independent credentials and grants. The same review should run without inference, with local inference or with an approved Azure deployment.

Use the public HTTP contract for TDD. Test isolation, unknown or withdrawn endpoints, model failure, throttling, malformed responses, live adapter request shapes against simulated vendor transports, and concurrency without external accounts. Measure p50 and p95 separately from functional tests. Include a synthetic demonstration and a nonproduction Azure deployment path. No ambient data access, live tenant mutations, or automatic production rollout.

## Internal app store

As a workspace user I can search connectors and skills, review permissions and add or remove apps in my library. Opening an app prepares a review without sending any data until I submit. Removing a required connector blocks the skill. Hidden sources and their skills stay private. As an operator I can publish approved integrations and skills through reviewed configuration. See [ADR 10](adr/0010-app-store.md).
