# Cortex extension to #10

An analyst selects one or more named sources to review an account. Show matched records with source identifiers and an optional attributed synthesis. A second connection to the same vendor must have independent credentials and grants. The same review should run without inference, with local inference or with an approved Azure deployment.

Use the public HTTP contract for TDD. Test isolation, unknown or withdrawn endpoints, model failure, throttling, malformed responses, live adapter request shapes against simulated vendor transports, and concurrency without external accounts. Measure p50 and p95 separately from functional tests. Include a synthetic demonstration and a nonproduction Azure deployment path. No ambient data access, live tenant mutations, or automatic production rollout.

## Internal app store

As a workspace user I can search connectors and skills, review permissions and add or remove apps in my library. Opening an app prepares a review without sending any data until I submit. Removing a required connector blocks the skill. Hidden sources and their skills stay private. As an operator I can publish approved integrations and skills through reviewed configuration. See [ADR 10](adr/0010-app-store.md).

## First integrated Iris release

Use HTTP and the rendered browser as the public test boundaries. Verify durable personal projects, pinned apps, history and evidence retrieval after restart. Search curated content by domain, trace ownership, and link to projects. Exercise named-source automations through the same retrieval path. Test denial after revocation, administrative decisions and disabling inference. Provide local test data for Sales, Support, Operations, Finance, Marketing, Engineering, DevOps, R&D and published cross-domain views. Keep the original trade review separate. See [ADR 11](adr/0011-iris.md).

## Rust runtime

Replace the workspace, trade review, benchmark and smoke commands with a native Rust CLI. Test the HTTP and browser interfaces, persistent records across restart, role and model boundaries, malformed source replies and explicit withdrawal. The release image must be able to start without Python. See [ADR 12](adr/0012-cortex-runtime.md).

## Discovery and reuse

Exercise the HTTP API and the rendered browser at desktop and mobile widths. Find a metric by topic, filter by source, inspect ownership, pin it, reload and check visibility after connector removal. Save a review as an agent without reissuing the query. Rate an answer and verify restricted trace access and content minimization. See [ADR 13](adr/0013-iris-discovery.md).
