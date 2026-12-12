# ADR 0012 · Cortex application languages

**Decision agreed on 12 December 2026.** Rust runtime implemented. Iris remains JavaScript pending a separate TypeScript migration. This decision covers Cortex, including Iris. It leaves the wider Argus project and external model runtimes independent.

## Decision

- **TypeScript** for the Iris application, browser API client, plugin SDK and browser tests. Keep the accepted violet-and-white styling and existing SVG assets. Use strict type checking and validate incoming API data at runtime.
- **Rust** for the service API, identity and policy enforcement, connector execution, model routing, agents, scheduling and persistence. Start with one deployable service and separate modules in a Cargo workspace. Keep permission decisions on the server.
- **Go** is an exception for a component with a demonstrated need, such as a required Go-only integration. Before introducing another toolchain, document the constraint, alternatives, operational owner and deployment boundary.
- Target a Cortex application that starts and runs without a Python interpreter. Existing Python tests and the pilot can remain as references during migration. Terraform, Terragrunt, SQL and configuration files keep their existing roles.

## Rationale and trade-offs

TypeScript supports incremental conversion of the working browser client. Rust suits concurrent connector reads and explicit handling of authorization, timeout and partial-result states. This choice brings more compile-time work and a porting cost. Measure end-to-end latency under identical workloads before making any speed claim. A third application language would add build, dependency and on-call responsibilities.

## Migration sequence

Start with the read-only source selector. At [pilot revision 3cc9591](https://github.com/yantandeta0791/argus/tree/3cc9591/argus/cortex), Iris loads source eligibility through `GET /capabilities` and `GET /store/apps`. The project, history and admin data have separate endpoints.

1. Capture HTTP behavior with synthetic identities, including an approved combination, an uninstalled connector, a hidden source, a pending request and a withdrawn workspace.
2. Port the selector and its response parsing to TypeScript against the existing API. Keep the same appearance and keyboard behavior.
3. Implement both reads in Rust against the same fixtures. Compare HTTP status and visible source, skill and group sets. Keep the Rust service isolated from live traffic until it verifies identity, grants, installation state and withdrawal.
4. Follow with `POST /ask`. Check authorization before retrieval, before inference and before returning evidence. Preserve evidence-only operation, local and Azure model restrictions, partial failure behavior and the prohibition on automatic provider fallback.
5. Move the remaining store, project, knowledge, agent and administration operations. Rehearse data migration and rollback on a copy of the pilot database. Keep a single writer during cutover.

## Acceptance

Use the behavior covered by `tests/test_workspace.py`, `tests/test_store.py` and `tests/test_iris.py` as the reference. The original tests at revision 3cc9591 instantiated the Python service. Native replacements live under `cortex/tests` and within the Rust modules. Run the Iris browser walkthrough on desktop and mobile. Verify the release image starts and completes the walkthrough without Python. Retire the old service only after verifying policy behavior, state continuity and rollback.

## Implementation scope

Replace both Cortex services and their CLI helpers. Keep Argus itself independent. The Rust trade review implements the three fixed role and tool grants locally, superseding the Python dependency in ADR 1. Use the same SQLite schema and a separate in-memory FTS index. Keep the browser assets unchanged for this backend migration.
