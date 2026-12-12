# Cortex workspace · nonproduction engineering build

For the full interface and all sample domains use [Iris](iris.md). This smaller workspace configuration runs separately from the two-week demo. Use rustup with Rust 1.97.0 from the repository root.

```bash
cargo +1.97.0 build --release --locked --manifest-path cortex/Cargo.toml
cargo +1.97.0 test --locked --manifest-path cortex/Cargo.toml
./cortex/target/release/cortex serve --config docs/workspace.toml
```

Open [the workspace](http://127.0.0.1:8766). Review Northwind. Expect three source records and no Finance listing. Remove only Support and retry. The combination must be denied. Choose Sales alone to see one record. The sample data are fictional. Stop with Ctrl+C. The original [weekly review](cortex.md) remains available separately.

## Internal app store

Open [App store](http://127.0.0.1:8766/store). The demo starts with three installed connectors. All records are synthetic.

1. Choose **Skills**, search for **Renewal brief** and check its publisher, sources and AI setting. Install and open it. No retrieval runs until you send the question. Northwind returns three records. With AI off, the instructions serve as a checklist.
2. Open **My apps**. Remove Support. Renewal brief must show its missing dependency. Reinstall Support from the store to resume the skill.
3. Install **Field notes** and open it. A review of Northwind should return one visit request. Remove the connector to disable it.
4. Search for Outlook. The IT listing describes a supported adapter. It cannot connect to a mailbox. Only an operator can publish a configured instance. The directory contains no tenant inventory.

The server stores preferences in memory unless you pass `--library runs/store.db`. For persistence run the following from a private checkout.

```bash
umask 077
mkdir -p runs
./cortex/target/release/cortex serve --config docs/workspace.toml --library runs/store.db
```

Use a separate private database per deployment. It contains preferences and private [workspace state](iris.md#connect-a-nonproduction-environment). Protect it as personal data. Standalone mode has one shared local profile. Entra profiles use the verified tenant, API audience and object ID. Use one server process. Multiple replicas need a shared preference service before rollout.

### Publishing an app

Review the configuration change with the source owner. For a connector, follow the contract below and set `installed_by_default = false` to require opt-in. Existing sources default to installed for compatibility. Set `owner` and `description` for the listing. For a skill add a section like this to a copy of [workspace.toml](workspace.toml) and restart.

```toml
[skills."Account plan"]
owner = "Sales enablement"
description = "Check account plans before a meeting."
instruction = "List the next account milestones and missing dates."
audience = ["sales"]
sources = ["Sales"]
```

App IDs are derived from type and name. Give materially changed scopes a new name so earlier preferences do not carry over. Remove a listing from configuration and restart to withdraw it. A stored preference never overrides current authorization. Each skill requires a permitted audience, visible dependencies and an approved combination. Each selected source must be installed before execution. Use `approval_required = true` for an additional review gate. Executable uploads, user-supplied endpoints and vendor writes are disabled.

`GET /store/apps` lists visible apps. `PUT /store/apps` accepts only `{"id":"skill:Account plan","installed":true}` or an equivalent ID and Boolean. Use `false` to remove. Submit `{"term":"Northwind","sources":["Sales"],"skill":"Account plan"}` to `POST /ask`. The server supplies the configured instruction. The withdrawal flag suspends catalog reads, changes and reviews. See [ADR 10](adr/0010-app-store.md).

## Model selection

Copy the example to `pilot.local.toml` and pass that file with --config. Restart on changes. The default provider off returns evidence without AI. Choose local with a locally installed, approved model and port for an OpenAI-compatible server at 127.0.0.1. For example, run `ollama serve` with the model named in configuration already installed. In containers loopback means the same network namespace. Choose azure with resource set to the Azure OpenAI resource name, model set to its deployment name and credential_env set to the name of an environment variable containing a temporary Cognitive Services bearer token. Check geography separately. Each selected source must explicitly list the provider under inference. No automatic provider fallback. Responses cite record numbers. Citation range checks do not verify truth. Missing data disables synthesis.

## Connector contract

Configure an instance per endpoint. Operators own the configuration. No credentials or private files in Git. Limit tokens to dedicated synthetic test accounts with minimum read access and rotate them externally. The connector sends only the search term to each endpoint. A permitted model receives instructions, term and authorized titles. Up to eight named connections, five results per source and 16 concurrent downstream reads per process. No pagination or writes.

```toml
[sources.tickets]
kind = "jira"
domain = "support"
audience = ["sales"]
endpoint = "https://example.atlassian.net"
credential_env = "JIRA_TEST_AUTH"
scheme = "Basic"
timeout = 6
inference = []
```

Add allowed exact multi-source name lists to `[combinations]` by role. Single sources require their own audience grant. For Basic supply the encoded credentials through the named variable only. For Bearer supply the token without the prefix. Each vendor credential must match its endpoint. Never use personal production accounts.

| Kind | Endpoint and approved input |
|---|---|
| outlook | Graph base https://graph.microsoft.com with delegated mail read for the current mailbox. Subject search only. |
| jira / confluence | Site origin with Basic or the appropriate OAuth resource base including cloud ID. Searches issue summaries or page titles. |
| salesforce | Salesforce instance origin with account read and API access. Uses REST v60.0 and a bounded name query. |
| dynamics | Dataverse organization API origin, delegated account read. |
| databricks | Workspace origin, warehouse and a reviewed statement such as `SELECT id,title FROM sandbox.released.accounts WHERE account=:term LIMIT 5`. Read-only principal. |
| powerbi | https://api.powerbi.com with dataset and a fixed reviewed EVALUATE query returning [id] and [title] aliases. Use a small authorized projection. Local filtering occurs after retrieval. Require delegated Read and Build and verify RLS separately. |
| plugin | Approved HTTPS service implementing GET /v1/search with term and limit parameters and a JSON items array of id and title strings. Implement a new CRM outside the core with this contract. |

## Identity and verification

Standalone mode is for one trusted operator. Shared mode requires an Entra API access token (v2, tenant issuer, audience, authorized client and delegated Cortex.Read scope) and explicit user mapping. Enter a short-lived test token in the sign-in dialog. It stays in memory until reload. Production SSO and automated vendor delegation are pending. Never expose this pilot publicly.

```toml
[entra]
tenant = "tenant-guid"
audience = "api-app-guid"
client = "approved-client-guid"
[entra.users."object-guid"]
role = "sales"
credentials = { tickets = "USER_TICKETS_TOKEN" }
```

Each mapped variable must contain that user's own scoped upstream credential. No shared operator fallback. Operators must verify the binding and expiry outside the app. Policy changes require a restart. A local runs/cortex.withdrawn marker blocks serving on that instance. No cluster-wide revocation yet.

Run `./cortex/target/release/cortex benchmark --seconds 60` after installation. It compares four serial requests with one concurrent request against synthetic 40 ms upstream handlers. It excludes model latency. Test with approved sandbox sources individually, then as an approved combination. Validate a second identity, a revoked upstream credential and a timeout. Require source owners to verify results and transfers. Do not use real mail, customer records or credentials in issues.
