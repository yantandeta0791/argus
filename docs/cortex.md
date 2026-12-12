# Cortex pilot | Weekly promotion review

[Spec](cortex-spec.md) · [Decisions](adr/) · [Milestone issues](https://github.com/yantandeta0791/argus/issues?q=is%3Aissue+Cortex)

## Run locally

Use an isolated operator workstation with rustup and Rust 1.97.0. In a fresh checkout of this branch run the following commands.

```bash
cargo +1.97.0 build --release --locked --manifest-path cortex/Cargo.toml
cargo +1.97.0 test --locked --manifest-path cortex/Cargo.toml
./cortex/target/release/cortex trade
```

Visit [Cortex](http://127.0.0.1:8765/) and select **Did the promotion earn more?**. Switch to FR and repeat. From another terminal in the same checkout run `./cortex/target/release/cortex smoke`. No cloud connection is needed after installation.

Only the two sample questions and a small list of English and French aliases work offline. The language menu selects the response language. Results always refer to the same fictional Ontario retail office category and two synthetic weeks. An operations session only serves the stockout comparison.

| Measure | W40 | W41 | Change |
|---|---:|---:|---:|
| Sales CAD | 1,000,000 | 1,100,000 | +10% |
| Profit CAD | 300,000 | 286,000 | −14,000 |
| Margin | 30% | 26% | −400 bps |
| Stockouts | 3% | 7% | +4 pp |

The extra sales at the previous margin contribute CAD 30,000. Applying the lower rate to current sales subtracts CAD 44,000. The two changes reconcile to CAD −14,000. No causal inference is warranted.

### Negative checks

- Stop with Ctrl+C. Restart with `./cortex/target/release/cortex trade --role operations`. Trade review returns 403. Stockouts gives one tile. Clients cannot submit a different role.
- From the checkout run `mkdir -p runs && touch runs/cortex.withdrawn`. Both requests now return 503. Move this demo marker aside after the drill to restore access. In-flight requests are checked before returning the response. Already viewed material cannot be recalled.
- Try an unsupported question offline. Expect a clarification and no old tiles. Check stderr for the decision ID and status. These logs are local diagnostics and have no durability guarantee.

## Optional Azure sandbox checks

Use approved nonproduction accounts and synthetic questions exclusively. Each invocation below replaces the previous server. Keep the process on loopback. No app sign-in, user isolation on a shared machine, or live customer data access is provided. Any process able to reach this port can consume configured cloud capacity. Do not use port forwarding, shared hosting or real data. The server process can see all synthetic values. Its role restricts the HTTP response only.

1. Have the data owner confirm the nonproduction workspace, network route, budget and warehouse use permission. Install the current Databricks CLI and use a dedicated user OAuth profile. Verify that no ambient credentials override it. Use an isolated shell and an identity without production access. [Statement execution reference](https://learn.microsoft.com/en-us/azure/databricks/dev-tools/sql-execution-tutorial).
2. Set `DATABRICKS_HOST` to the approved Azure Databricks workspace URL and `WAREHOUSE_ID` to its test SQL warehouse. No tokens go in these variables.

```bash
databricks auth login --host "$DATABRICKS_HOST" --profile cortex-test
databricks current-user me --profile cortex-test
./cortex/target/release/cortex trade --profile cortex-test --warehouse "$WAREHOUSE_ID"
```

3. Repeat the smoke test and confirm the browser footer reads Azure Databricks. Confirm the operator in warehouse history. Only the constant two-row SELECT runs. There are no catalog writes or production tables. Test an unavailable warehouse using a dummy ID and confirm 503 with no SQLite substitution. This checks the adapter, not Unity Catalog isolation.
4. For optional routing, obtain an approved regional Azure OpenAI chat deployment, operator inference permissions and Azure CLI login. Confirm region, retention and transfer permissions independently. Set `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `AZURE_OPENAI_RESOURCE` (resource name only) and `AZURE_OPENAI_DEPLOYMENT` in the shell. [Chat API reference](https://learn.microsoft.com/en-us/azure/foundry/openai/latest).

```bash
az login --tenant "$AZURE_TENANT_ID"
az account set --subscription "$AZURE_SUBSCRIPTION_ID"
./cortex/target/release/cortex trade --profile cortex-test --warehouse "$WAREHOUSE_ID" \
  --resource "$AZURE_OPENAI_RESOURCE" --deployment "$AZURE_OPENAI_DEPLOYMENT"
```

5. Ask a synthetic paraphrase such as “Did we earn more?” and verify the same result. Only the question and classification instructions go to the model. A model can misclassify questions. Check the displayed scope. Test a nonexistent deployment and expect 503. Restart without the cloud arguments to intentionally return to offline mode.
6. Record commit, environment, role, request ID, outcome, latency and costs in the private pilot record. Stop the server, end dedicated CLI sessions and follow the sandbox owner's warehouse shutdown process. Never post tenant information, real questions or logs in public issues.

The optional trade classifier reads the temporary bearer token from `CORTEX_AZURE_TOKEN` when set. Otherwise it invokes the locally installed Azure CLI. The optional warehouse command uses the Databricks CLI. Neither external CLI is bundled in the workspace image.

## Before any internal shared release

Issues #17–23 cover delegated identity, source-level isolation, actual governed ingestion, Power BI, policy search, cost and recovery, domain expansion and separately approved actions. Require an independent security review before any shared deployment. Keep the demo disconnected from production.
