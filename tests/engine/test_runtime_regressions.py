import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import BaseModel
from typer.testing import CliRunner

from argus import GatewayConfig, SecurityGateway
from argus.cli.main import app
from argus.engine.handlers import _parse_tool_call
from argus.engine.tools import ToolManifest, ToolRunner
from argus.security.exceptions import EgressViolationError
from argus.skills.hasher import compute_content_hash, verify_content_hash


def test_nested_json_and_bytecode(tmp_path):
    data = {"nested": {"array": [{"field": "}"}]}}
    assert _parse_tool_call(
        "plan " + json.dumps({"tool": "read", "input": data}) + " end"
    ) == ("read", data)
    (tmp_path / "tool.py").write_text("pass")
    digest = compute_content_hash(tmp_path)
    assert verify_content_hash(tmp_path, digest)
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "tool.pyc").write_bytes(b"changed")
    assert not verify_content_hash(tmp_path, digest)


async def test_structured_output_isolation_and_one_attempt():
    class Input(BaseModel):
        url: str

    class Output(BaseModel):
        rows: list[dict[str, str]]

    manifest = ToolManifest(
        "read", Input, Output, idempotent=False, failure_threshold=1
    )
    gw = SecurityGateway(
        GatewayConfig(
            policy_mode="permissive",
            egress_allowlist=["safe.test"],
            egress_enforce=True,
        ),
        Mock(),
    )
    failing = AsyncMock(side_effect=RuntimeError("after side effect"))
    data = {"url": "https://safe.test"}
    with pytest.raises(RuntimeError):
        await ToolRunner(manifest, failing, gw).call("user", data)
    assert failing.await_count == 1
    valid = AsyncMock(
        return_value={
            "rows": [{"password": "dummy", "message": "contact a@example.org"}]
        }
    )
    runner = ToolRunner(manifest, valid, gw)
    with pytest.raises(EgressViolationError):
        await runner.call("user", {"url": "https://outside.test"})
    valid.assert_not_called()
    output = await runner.call("user", data)
    assert output.rows == [{"password": "[REDACTED]", "message": "contact [REDACTED]"}]


def test_cli_provider_profile_daily_cap(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "dummy")
    monkeypatch.setenv("ARGUS_SPEND_PROFILE", "small")
    response = SimpleNamespace(
        usage=SimpleNamespace(prompt_tokens=1, completion_tokens=2),
        _hidden_params={"response_cost": 0.25},
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content='{"tool":"list_workspace","input":{}}')
            )
        ],
    )
    completion = AsyncMock(return_value=response)
    monkeypatch.setattr("litellm.acompletion", completion)
    with tempfile.TemporaryDirectory(dir="/tmp") as root:
        path = Path(root) / "argus.yaml"
        path.write_text(
            "models: {default: openai/gpt-4o}\nspend: {profiles: {small: {per_day_usd: 1.0}}}\nrbac: {roles: {agent: {allow: [list_workspace]}}}"
        )
        args = ["run", "--config", str(path), "--trace-dir", root]
        first = CliRunner().invoke(app, args)
        assert first.exit_code == 1 and "budget" in first.output.lower()
        assert completion.await_count == 4
        assert (
            "Prior artifacts"
            in completion.await_args_list[1].kwargs["messages"][1]["content"]
        )
        second = CliRunner().invoke(app, args)
        assert second.exit_code == 1 and "budget" in second.output.lower()
        assert completion.await_count == 4
        completions = [
            e["payload"]
            for e in map(
                json.loads, (Path(root) / "trace.jsonl").read_text().splitlines()
            )
            if e["event_type"] == "run_complete"
        ]
        assert len(completions) == 2
        assert completions[0]["total_cost_usd"] == 1
        assert len(completions[0]["cost_breakdown"]) == 4
        assert all(e["error"] and e["final_state"] == "ABORT" for e in completions)


@pytest.mark.parametrize("failed", [False, True])
async def test_single_completion_with_real_spend(tmp_path, failed):
    from argus.engine.machine import StateMachine
    from argus.engine.states import TaskState, RunContext
    from argus.observability.manager import ObsConfig, ObservabilityManager
    from argus.llm.tracker import SpendTracker, StateCostEntry
    from argus.llm.config import SpendConfig

    path = tmp_path / "trace.jsonl"
    tracker = SpendTracker(SpendConfig())

    async def plan(ctx, llm, *, store):
        tracker.record(StateCostEntry("PLAN", "offline", 10, 20, 0.5))
        if failed:
            raise RuntimeError("plan failed")

    machine = StateMachine(
        None,
        tracker.over_budget,
        handlers={TaskState.PLAN: plan},
        obs=ObservabilityManager(ObsConfig(trace_path=path)),
        cost_entries=tracker.entries,
    )
    result = await machine.run(RunContext("test", {}))
    complete = [
        e["payload"]
        for e in map(json.loads, path.read_text().splitlines())
        if e["event_type"] == "run_complete"
    ]
    assert len(complete) == 1
    assert (
        complete[0]["total_cost_usd"]
        == 0.5
        == complete[0]["cost_breakdown"][0]["cost_usd"]
    )
    assert complete[0]["final_state"] == ("PLAN" if failed else "COMMIT")
    assert complete[0]["error"] == result.error == ("plan failed" if failed else None)
