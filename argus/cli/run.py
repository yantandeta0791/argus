"""argus run — full Argus runtime execution."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import typer

from argus.security.audit.daemon import AuditDaemon

app = typer.Typer()


@app.command()
def run_command(
    config: Path = typer.Option(
        Path("argus.yaml"), "--config", help="Path to argus.yaml"
    ),
    task: str = typer.Option("", "--task", help="Task string to run"),
    trace_dir: Path = typer.Option(
        Path("./runs"), "--trace-dir", help="Directory for trace output"
    ),
) -> None:
    """Execute an agent through the full Argus runtime."""
    if not config.exists():
        typer.echo(f"Error: Config file not found: {config}", err=True)
        raise typer.Exit(code=2)

    import yaml

    from argus.llm.config import model_config_from_raw
    from argus.policy.config import load_gateway_config
    from argus.security.exceptions import ConfigValidationError

    try:
        raw = yaml.safe_load(config.read_text())
        raw = {} if raw is None else raw
        cfg = model_config_from_raw(raw)
        gateway_config = load_gateway_config(raw)
    except (yaml.YAMLError, ConfigValidationError) as exc:
        typer.echo(
            str(exc) if isinstance(exc, ConfigValidationError) else "Invalid YAML",
            err=True,
        )
        raise typer.Exit(2)
    for state in ("PLAN", "EXECUTE", "VERIFY", "REFLECT"):
        model = cfg.tasks.get("cli-run") or cfg.states.get(state, cfg.default)
        if not model:
            continue
        provider = (
            model.partition("/")[0]
            if "/" in model
            else ("anthropic" if model.startswith("claude") else "openai")
        )
        if provider in {"ollama", "ollama_chat", "bedrock", "vertex_ai"}:
            continue
        key = provider.upper().replace("-", "_") + "_API_KEY"
        if not os.getenv(key):
            typer.echo(f"Missing {key}", err=True)
            raise typer.Exit(2)
    asyncio.run(_run_async(cfg, gateway_config, task, trace_dir))


async def _run_async(model_config, gateway_config, task: str, trace_dir: Path) -> None:
    """Wire and run the full Argus runtime stack."""
    from argus.engine.machine import StateMachine
    from argus.engine.states import RunContext
    from argus.llm.router import LLMRouter
    from argus.llm.tracker import SpendTracker
    from argus.memory.manager import MemoryConfig, MemoryManager
    from argus.observability.manager import ObsConfig, ObservabilityManager
    from argus.observability.otel import build_security_otel_emitter
    from argus.security.audit.logger import AuditLogger
    from argus.security.gateway import SecurityGateway
    from argus.security.redactor.redactor import SecretRedactor

    # Create trace directory
    trace_dir.mkdir(parents=True, exist_ok=True)

    # Observability — write trace and security stream to trace_dir
    obs = ObservabilityManager(
        ObsConfig(
            trace_path=trace_dir / "trace.jsonl",
            security_stream_path=trace_dir / "security.jsonl",
            enabled=True,
        )
    )

    socket_path = str(trace_dir / "audit.sock")
    log_path = str(trace_dir / "audit.jsonl")
    daemon = AuditDaemon(socket_path=socket_path, log_path=log_path)
    daemon.start()
    try:
        audit_logger = AuditLogger(socket_path)
        security_otel = None
        if gateway_config.otel is not None:
            security_otel = build_security_otel_emitter(gateway_config.otel)
        gateway = SecurityGateway(
            config=gateway_config,
            audit_logger=audit_logger,
            obs=obs,
            security_otel=security_otel,
        )

        # Memory — scoped DB to this run's trace_dir
        memory = MemoryManager(MemoryConfig(db_path=trace_dir / "memory.db"))
        await memory.connect()

        try:
            from pydantic import BaseModel

            from argus.engine.handlers import ToolRegistry, default_handlers
            from argus.engine.tools import ToolManifest

            class WorkspaceInput(BaseModel):
                pass

            class WorkspaceOutput(BaseModel):
                entries: list[str]

            async def list_workspace(_):
                return {
                    "entries": sorted(
                        p.name
                        for p in Path.cwd().iterdir()
                        if not p.name.startswith(".")
                    )[:500]
                }

            registry = ToolRegistry()
            registry.register(
                ToolManifest("list_workspace", WorkspaceInput, WorkspaceOutput),
                list_workspace,
            )
            store = memory.session("run-session")
            tracker = SpendTracker(
                model_config.spend, daily_spend_usd=await store.daily_spend()
            )
            router = LLMRouter(
                config=model_config,
                tracker=tracker,
                obs=obs,
                redactor=SecretRedactor(extra_patterns=gateway_config.secret_patterns),
                store=store,
            )

            sm = StateMachine(
                gateway=gateway,
                cost_hook=tracker.over_budget,
                cost_entries=tracker.entries,
                handlers=default_handlers(registry=registry, gateway=gateway, obs=obs),
                llm_callable=router,
                store=store,
                obs=obs,
            )
            ctx = RunContext(
                task_id="cli-run",
                task_input={
                    "goal": task or "demo task",
                    "available_tool": {"tool": "list_workspace", "input": {}},
                },
            )
            result = await sm.run(ctx)
            obs.flush()

            if result.success:
                typer.echo(
                    f"Run complete. Trace written to {trace_dir / 'trace.jsonl'}"
                )
                raise typer.Exit(code=0)
            else:
                typer.echo(
                    f"Run failed: {result.error or 'security violation or cost abort'}",
                    err=True,
                )
                raise typer.Exit(code=1)
        finally:
            await memory.close()
    finally:
        daemon.stop()
