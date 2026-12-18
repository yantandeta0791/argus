"""Exercise restart, recovery and HTTP decisions with local processes and sockets."""

import asyncio
import hashlib
import json
import signal
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from argus import SecurityGateway, verify_chain
from argus.cli.main import app
from argus.cli.serve import build_app
from argus.policy.config import load_gateway_config
from argus.security.audit.daemon import AuditDaemon
from argus.security.audit.logger import AuditLogger
from argus.security.exceptions import ApprovalDeniedError, AuditUnavailableError
from argus.security.hitl import HITLGate


class Journal(list):
    def send(self, event):
        self.append(event)


def test_upgrade_and_torn_record():
    with tempfile.TemporaryDirectory(dir="/tmp") as d:
        path = Path(d) / "audit.jsonl"
        sock = str(Path(d) / "audit.sock")
        # Fixture emitted by two independent runs of 98e9235 log_process.py.
        source = Path(__file__).parents[1] / "security/fixtures/v080-multirun.jsonl"
        path.write_bytes(source.read_bytes())
        digest = hashlib.sha256(source.read_bytes().splitlines()[-1]).hexdigest()
        with (
            pytest.warns(RuntimeWarning, match="genesis resets"),
            AuditDaemon(sock, str(path)),
        ):
            AuditLogger(sock).send({"event_type": "upgraded"})
        assert path.read_bytes().startswith(source.read_bytes())
        assert json.loads(path.read_bytes().splitlines()[-1])["prev_hash"] == digest
        assert verify_chain(path) == [3]
        torn = path.read_bytes() + b'{"event_type":'
        path.write_bytes(torn)
        with pytest.raises(
            AuditUnavailableError, match="Incomplete audit entry on line 6"
        ):
            AuditDaemon(sock, str(path)).start()
        assert path.read_bytes() == torn


def test_real_sidecar_restarts_after_signals():
    with tempfile.TemporaryDirectory(dir="/tmp") as d:
        cfg = Path(d) / "argus.yaml"
        cfg.write_text("policy: {mode: permissive}\n")
        sock = Path(d) / "audit.sock"
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        with httpx.Client(
            base_url=f"http://127.0.0.1:{port}", trust_env=False
        ) as client:
            for sig in (signal.SIGTERM, signal.SIGKILL, signal.SIGTERM):
                proc = subprocess.Popen(
                    [
                        sys.executable,
                        "-B",
                        "-c",
                        "from argus.cli.main import app;app()",
                        "serve",
                        "--config",
                        str(cfg),
                        "--audit-dir",
                        d,
                        "--port",
                        str(port),
                        "--insecure-allow-unauthenticated",
                    ],
                    stderr=subprocess.PIPE,
                )
                try:
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline:
                        if proc.poll() is not None:
                            pytest.fail(proc.stderr.read().decode()[-1000:])
                        try:
                            if client.get("/").status_code == 200:
                                break
                        except httpx.TransportError:
                            time.sleep(0.05)
                    else:
                        pytest.fail("Sidecar startup timed out")
                    assert (
                        client.post(
                            "/authorize", json={"tool_name": "read", "tool_input": {}}
                        ).status_code
                        == 200
                    )
                    assert sock.exists()
                    proc.send_signal(sig)
                    proc.wait(timeout=6)
                    deadline = time.monotonic() + 2
                    while sock.exists() and time.monotonic() < deadline:
                        time.sleep(0.01)
                    assert not sock.exists()
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
                    proc.stderr.close()
        path = Path(d) / "audit.jsonl"
        assert verify_chain(path) == []
        assert (
            sum(
                json.loads(s)["event_type"] == "tool_call_pre"
                for s in path.read_text().splitlines()
            )
            == 3
        )


def make(url=None, principals=None):
    config = load_gateway_config(
        {
            "policy": {"mode": "permissive"},
            "tools": {"deploy_*": {"require_approval": True}},
            "hitl": {"webhook_url": url},
        }
    )
    journal = Journal()
    transport = httpx.ASGITransport(
        app=build_app(SecurityGateway(config, journal), principals)
    )
    return (
        config,
        journal,
        httpx.AsyncClient(transport=transport, base_url="http://local"),
    )


async def test_missing_approval_and_pending_isolation():
    principals = {
        "first": {"caller_id": "one", "role": "r"},
        "second": {"caller_id": "two", "role": "r"},
    }

    def digest(p):
        return load_gateway_config({"auth_tokens": p}).policy_metadata["policy_hash"]

    assert digest(principals) == digest(
        {"new": principals["first"], "other": principals["second"]}
    )
    assert digest(principals) == digest({**principals, "overlap": principals["first"]})
    assert digest(principals) != digest({"first": principals["first"]})
    cfg, journal, client = make(principals=principals)
    async with client:

        async def send(token="first", tool="read"):
            return await client.post(
                "/authorize",
                headers={"Authorization": "Bearer " + token},
                json={"tool_name": tool, "tool_input": {}},
            )

        assert (await send(tool="deploy_app")).status_code == 503
        assert (
            journal[-1]["rule"] == "hitl_unavailable"
            and journal[-1]["approved"] is False
        )
        for _ in range(128):
            assert (await send()).status_code == 200
        assert (await send()).status_code == 503
        assert (await send("second")).status_code == 200


async def test_real_webhook_concurrency_and_invalid_http():
    arrived = asyncio.Event()
    release = asyncio.Event()
    count = 0

    async def reply(reader, writer):
        nonlocal count
        await reader.readuntil(b"\r\n\r\n")
        count += 1
        if count == 20:
            arrived.set()
        await release.wait()
        writer.write(b"invalid HTTP status\r\n\r\n")
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    async with await asyncio.start_server(reply, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        cfg, journal, client = make(f"http://127.0.0.1:{port}")
        # A worker per pending approval would deadlock this test.
        asyncio.get_running_loop().set_default_executor(
            ThreadPoolExecutor(max_workers=3)
        )
        async with client:

            def send(name):
                return client.post(
                    "/authorize", json={"tool_name": name, "tool_input": {}}
                )

            jobs = [asyncio.create_task(send("deploy_app")) for _ in range(20)]
            try:
                await asyncio.wait_for(arrived.wait(), 8)
                assert (await asyncio.wait_for(send("read"), 1)).status_code == 200
            finally:
                release.set()
            assert all(r.status_code == 403 for r in await asyncio.gather(*jobs))
            decisions = [e for e in journal if e["event_type"] == "hitl_decision"]
            assert len(decisions) == 20 and all(
                e["approved"] is False for e in decisions
            )
            with pytest.raises(ApprovalDeniedError, match="webhook_unavailable"):
                await asyncio.to_thread(HITLGate(cfg.hitl).check, "deploy_app", {})


def test_audit_markup_time_and_severity(tmp_path):
    path = tmp_path / "audit.jsonl"
    rows = [
        dict(
            event_type="policy_decision",
            gate="permission",
            mode="shadow",
            policy_hash="abc",
            tool_name="[/evil]",
            timestamp=(datetime.now(UTC) - timedelta(minutes=m)).isoformat(),
            outcome=o,
        )
        for m, o in [(2, "block"), (70, "would_block"), (180, "would_block")]
    ]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))

    def invoke(*args):
        result = CliRunner().invoke(app, ["audit", "--log", str(path), *args])
        assert result.exit_code == 0 and "[/evil]" in result.output
        return result.output

    assert invoke("--severity", "high") == invoke("--severity", "HIGH")
    assert "1 would-block decisions / 1 decisions" in invoke(
        "--summary", "--since", "2h", "--until", "1h"
    )


async def test_invalid_payloads_before_authorization():
    _, journal, client = make()
    async with client:
        for value in ['"\\ud800"', "[" * 600 + "0" + "]" * 600]:
            for endpoint in ("/tool-call", "/authorize", "/filter"):
                result = await client.post(
                    endpoint,
                    content='{"tool_name":"t","decision_id":"id","tool_input":{},"tool_output":'
                    + value
                    + "}",
                    headers={"Content-Type": "application/json"},
                )
                assert result.status_code == 400
        assert not journal


async def test_redacted_run_error(tmp_path):
    from argus.engine.machine import StateMachine
    from argus.engine.states import RunContext, TaskState
    from argus.observability.manager import ObsConfig, ObservabilityManager

    trace = tmp_path / "trace.jsonl"
    obs = ObservabilityManager(ObsConfig(trace_path=trace))
    secret = "sk-proj-" + "q" * 32

    async def fail(*args, **kwargs):
        raise RuntimeError("provider error " + secret)

    machine = StateMachine(
        None, lambda: False, handlers={TaskState.PLAN: fail}, obs=obs
    )
    result = await machine.run(RunContext("task", {}))
    obs.flush()
    assert result.error == "provider error [REDACTED]"
    assert secret not in trace.read_text()
    assert json.loads(trace.read_text())["payload"]["error"] == result.error
