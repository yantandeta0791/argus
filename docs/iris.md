# Cortex Iris · integrated pilot

Run one instance on a private development machine with Rust 1.97.0 installed through rustup. SQLite and FTS5 are bundled. Run the commands from the repository root with the default Cargo target directory. The [sample configuration](iris.toml) has one local operator, 15 fictional domains, 15 skills, five approved source combinations and no model traffic. Fourteen sources start enabled. Legal requires review and installation.

```bash
cargo +1.97.0 build --release --locked --manifest-path cortex/Cargo.toml
umask 077
mkdir -p runs
./cortex/target/release/cortex serve --config docs/iris.toml --library runs/iris.db --port 8788
```

Open [Iris](http://127.0.0.1:8788/iris?theme=violet#home). Use the header palette to switch themes. Stop with Ctrl+C. Restart with the same database to resume, or choose a new database path for a clean profile. Never share this local operator instance.

## Five-minute acceptance tour

1. **Workspace** — Keep the search term Northwind and the Sales + Support + Operations selection. Ask “What needs attention before renewal?” and send. Check the renewal, delivery case and replacement records. Open citation 2 and verify its owner and record ID. Change the term to Unlisted and verify zero matches. In evidence mode, the search term drives retrieval. The free-text question and language affect optional synthesis. Each turn is an independent search.
2. **Projects** — Choose Save to project on the first answer. Create a Renewal project. Add instructions and save. Use in workspace copies up to 400 characters into a draft for review. History stores query parameters. Run again fetches fresh evidence.
3. **Knowledge** — Search for invoice, open Net sales and save it to Renewal. Check the project Knowledge tab after restarting. The index covers published definitions, guides, reports and dataset descriptions. It does not crawl vendor records.
4. **App store** — Install Renewal brief. Pin it in My apps and run it. Remove Support. Confirm that the store now shows the missing dependency, the skill disappears from My apps and previous dependent questions are hidden. Reinstall Support to resume. Available through IT describes supported adapters with no configured endpoint.
5. **Agents** — Create a Northwind review, run it and inspect Run history. Partial runs list unavailable sources in the response. An unavailable upstream produces a failed run. The local scheduler checks every 30 seconds during the 9 AM hour in Toronto. It claims one attempt per agent per eligible date before execution. Keep the process running. No catch-up, retry queue or delivery guarantees. Pause recurring work with the schedule switch.
6. **Administration** — Request Contract summaries in the store. Review it via the shield icon, approve, then explicitly install it. Verify the Legal guide appears. Revoke under Approved access and verify the guide disappears on refresh. Check Activity. Local synthetic testing permits one operator to play both roles. Shared Entra mode rejects self-approval. Approval never provisions a vendor credential.

## Discover and reuse a review

1. Open [Discover](http://127.0.0.1:8788/iris?theme=violet#discover) via the magnifying glass or Cmd/Ctrl+K. Choose Finance summary and search for **invoice**. Open Net sales and pin it. Reload Workspace and check Pinned. Featured shows the authorized subset of the operator's top-level TOML `featured` list.
2. Choose **All workflows**, filter to Finance and open Revenue review. Check Sales and Finance summary in the preview. Choose Install & prepare or Prepare review. Confirm Northwind and submit. Expect the renewal milestone and CAD 42,000 after returns in the sample.
3. Open **Draft brief** and check both citations. Edits stay in the browser until you close the draft. Copying puts the contents on your system clipboard. Select **Create agent** to review the term, skill, language and schedule. Saving a manual agent does not run it.
4. Choose **Needs review** on an answer and match its trace prefix in Administration → Traces. The last 100 saved reviews across this instance carry counts, timing, mode, run type and optional feedback. Expired traces cannot be rated. This limit does not delete chat history or establish an audit retention policy.
5. To test withdrawal, remove Finance summary in My apps. Refresh Discover. Verify the pinned metric, workflow, dependent chats and agents disappear. Reinstall the connector to restore eligible entries.

Discover searches published metadata, knowledge text and your own work in the current authorized snapshot. Teams groups visible owners. A locked connector can advertise an access request. Search shows up to 100 matches. Open Discover again or use Refresh access to recheck permissions. Only submitting a review retrieves matching upstream records. See [ADR 13](adr/0013-iris-discovery.md).

## Connect a nonproduction environment

- Start from the [connection and identity guide](workspace.md). Use a new database per environment. Register two test identities in one Entra tenant with distinct object IDs and per-user credential references. Set `admin = true` only on the reviewer mapping. Omit `operator_admin` and `scheduler`. Start with `--shared` only behind approved private HTTPS ingress. Sign in with a short-lived delegated Cortex API token. Automated sign-in and credential refresh remain rollout work.
- Register one reviewed Databricks projection and one Power BI measure against synthetic rows. Verify source results with each identity directly. Restrict `audience`, set `approval_required = true` on the test source, and publish only explicitly approved joins under `combinations`. Test user A, user B, a revoked upstream credential and a source timeout. Validate row filtering in the upstream products. Domain names in Iris are metadata. They cannot isolate tenants by themselves.
- For a local OpenAI-compatible model, copy the configuration outside Git, set `model.provider` to `local` and configure the locally served model name and port. For Azure use `azure` and the approved deployment settings in the guide. Permit that provider in each source's `inference` list. Restart, run the review, disable the provider for one selected domain in Domains & models, then rerun. The second review should return evidence only. The operator selects one backend per deployment. Administrators can restrict it further.
- Test [infrastructure](../infra/README.md) separately. Shared scheduling is disabled. The container defaults to transient memory, including model restrictions and approvals. Set the safe baseline in source configuration. Never depend on a runtime restriction surviving restart. Use shared durable policy storage, retention controls, centralized audit, delegated identity renewal and operational monitoring before a wider rollout.
- The private SQLite file can contain identifiers, questions, project notes, request reasons, policy settings and run metadata. Keep sensitive data out of pilot prompts. Protect the directory and backups. An installation is a preference. Use access revocation or remove a source from configuration to withdraw it. Previously displayed content cannot be recalled from a browser. A `runs/cortex.withdrawn` file blocks workspace data operations on that instance.

## Building the discovery UI

The Rust binary embeds the checked-in JavaScript. After changing `cortex/ui/flows.ts`, regenerate the script from the repository root, then rebuild Rust. CI checks the generated file.

```bash
npx --yes --package=typescript@5.6.3 tsc --strict --target ES2022 --module none --lib ES2022,DOM --outFile cortex/ui/flows.js cortex/ui/flows.ts
```

## Reproduce tests

```bash
cargo +1.97.0 test --locked --manifest-path cortex/Cargo.toml
./cortex/target/release/cortex serve --config docs/iris.toml --port 8789
```

In a second terminal use Chrome and a local installation of Playwright Core. The smoke test creates and changes records. Run only on the disposable in-memory server above and restart that server for each test.

```bash
npm install --prefix runs/browser playwright-core
NODE_PATH="$PWD/runs/browser/node_modules" node scripts/iris_smoke.cjs
```

The browser walkthrough covers desktop and mobile layouts, citation details, reloads, pins, schedule controls, manual runs, approval, revocation and policy changes. Native HTTP tests also verify revoked dependencies, delegated access and connector failures. See [ADR 11](adr/0011-iris.md) for the design trade-offs.

## Upgrading from the Python pilot

The service and CLI are now a single Rust binary. The JavaScript interface is embedded at build time. Rebuild after changing the UI. The Rust CLI uses the existing `apps` and `desk` SQLite tables and the existing TOML definitions. Signed-in users keep their tenant, audience and object ID as the database key.

1. Stop the old writer. Keep a private, consistent SQLite backup and the matching configuration. Use a copy for the rehearsal.
2. Run `cortex serve` with the same config and the copied database. Check pins, project links, history and source permissions with the same user. Reopening a question requires a fresh authorized read. Test a manual agent before enabling scheduled work.
3. Switch only one writer to the live pilot file. To roll back, stop it, preserve any new records separately and restore the backup with the previous build from `3cc9591`. Reconcile new changes before resuming.

Build the container from the repository root with `docker build -f Dockerfile.cortex -t cortex:pilot .`. The image serves the shared API on port 8766 and requires a private Entra configuration through `CORTEX_CONFIG`. It rejects the standalone demo configuration. Default state is in memory. Do not run multiple replicas against a SQLite file.
