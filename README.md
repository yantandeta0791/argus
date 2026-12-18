# Argus 0.8.0

![Argus](docs/assets/argus-banner.png)

Argus mediates Python agent tools. The gateway checks the caller, action, arguments and declared destinations before execution. It scans returned text, redacts recognized credentials and records decisions in a hash-linked audit log. The host application must route tool calls through the gateway and trust the code running in its process.

## Try it locally

Use Python 3.12+ on a Unix host. Disable bytecode generation when working with verified skill directories. A bytecode cache inside a skill fails integrity verification.

```sh
python3 -m venv .venv
. .venv/bin/activate
export PYTHONDONTWRITEBYTECODE=1
python -m pip install -e '.[dev,rest]'
argus config validate
argus demo
argus scan argus/skills/security_audit
```

The offline demo exercises a permission denial, injection detection, credential detection and an unauthenticated agent messaging configuration. The last check corresponds to [OWASP ASI07](https://genai.owasp.org/agentic-applications-2026/asi07-insecure-inter-agent-communication/). Spending limits address [LLM10, Unbounded Consumption](https://genai.owasp.org/llmrisk/llm102025-unbounded-consumption/).

## Run a task

Set the key for each selected model provider in the environment. The sample `argus.yaml` uses `ANTHROPIC_API_KEY`. A run can incur model charges.

```sh
argus run --task 'List the visible workspace entries' --trace-dir ./runs
argus audit verify ./runs/audit.jsonl
argus audit --log ./runs/audit.jsonl --severity HIGH
```

The CLI registers one read-only tool, `list_workspace`. It returns at most 500 visible entry names from the current directory. The model can request it with `{"tool":"list_workspace","input":{}}`. If all requested tools are unavailable, the run fails. PLAN, EXECUTE, VERIFY and REFLECT can call the model. COMMIT saves a summary. Reported spend is checked before each state, so an individual completion can overshoot a cap.

## Wrap tools

Install the relevant extra from `langchain`, `crewai`, `autogen` or `mcp`. The Python SDK also works without those frameworks.

```python
from pathlib import Path
import yaml
from argus import SecurityGateway
from argus.policy.config import load_gateway_config
from argus.security.audit.daemon import AuditDaemon
from argus.security.audit.logger import AuditLogger
from argus.security.provenance import user_turn

Path("runs").mkdir(exist_ok=True)
cfg = load_gateway_config(yaml.safe_load(Path("argus.yaml").read_text()))
with AuditDaemon("runs/audit.sock", "runs/audit.jsonl"), user_turn():
    gateway = SecurityGateway(cfg, AuditLogger("runs/audit.sock"))
    gateway.pre_tool_call("agent", "list_workspace", {})
    result = gateway.post_tool_call({"entries": ["example.txt"]})
```

Use `argus.adapters.langchain.wrap_tools(tools, gateway, agent_role="agent")` or the corresponding CrewAI or AutoGen module. For FastMCP, use `argus.adapters.mcp.wrap_mcp_server(server, gateway, agent_role="agent")`. Supply wrapped tools only. Wrap the entire agent run for one trusted user instruction in a single `user_turn()`. Keep it open across all the framework's tool calls and child tasks. Successful retrievals, including direct `post_tool_call()` calls, taint that turn. In enforcement mode, a tool with a specific `provenance_required` value is denied without an active turn. Starting a new turn for each tool would defeat that protection. See [instruction provenance](docs/provenance.md) for REST and detached tasks.

## Operate the gateway

- [Configuration and REST authentication](docs/configuration.md) covers strict YAML, profiles and the split authorization and filtering endpoints.
- [Security model](docs/security-model.md) describes enforcement boundaries, audit durability and remaining risks.
- [Provenance](docs/provenance.md), [egress](docs/egress-enforcement.md) and [webhook approval](docs/webhook-hitl.md) cover individual controls.
- [Shadow rollout](docs/policy-shadow-mode.md) and [policy identity](docs/policy-lifecycle.md) explain how to compare decisions across configurations.
- [Skill development](docs/skills.md) and [adversarial tests](docs/adversarial-testing.md) describe verification.

## Reproduce the checks

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest tests/ -m 'not integration' -p no:cacheprovider
ruff check .
ruff format --check .
```

The suite collects optional framework checks automatically. To check installed frameworks separately, run `python -m tests.adapters.framework_smoke langchain`, substituting `crewai`, `autogen` or `mcp` as needed. The LangChain check also needs LangGraph. CrewAI constructs an agent without invoking a model. Use a placeholder provider key for that offline check.

[Apache 2.0 license](LICENSE)
