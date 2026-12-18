"""argus serve — REST API sidecar."""

import asyncio
import json
import os
import secrets
import time
from contextlib import contextmanager, asynccontextmanager
from pathlib import Path
from typing import Any

import typer
from pydantic import BaseModel, Field, field_validator

from argus.policy.config import expand
from argus.policy.schema import validate
from argus.security.exceptions import ConfigValidationError
from argus.security.gateway import SecurityGateway
from argus.security.identity import reset_caller_context, set_caller_context
from argus.security.mediation import gate
from argus.security.payload import normalize
from argus.security.provenance import reset_provenance, set_provenance


def _validate_provenance(value: str) -> str:
    """PROV-07: validate provenance against the closed enum. Raises ValueError
    (→ FastAPI 422) on unknown values; 'any' is not a valid runtime value."""
    from argus.security.provenance import Provenance

    Provenance(value)  # raises ValueError with valid values listed
    return value


class ToolCallRequest(BaseModel):
    agent_role: str = "default"
    tool_name: str
    tool_input: dict[str, Any]
    tool_output: Any = None
    caller_id: str | None = None  # MAGNT-01: calling agent identity
    hop_depth: int = Field(
        default=0, ge=0
    )  # MAGNT-01: delegation depth from root supervisor
    provenance: str = "user_originated"  # PROV-07: instruction provenance

    @field_validator("provenance")
    @classmethod
    def provenance_in_enum(cls, v: str) -> str:
        return _validate_provenance(v)


class ToolCallResponse(BaseModel):
    decision: str
    tool_output: Any = None
    violation: str | None = None
    detail: str | None = None
    audit_entry: dict[str, Any]


class FilterRequest(BaseModel):
    decision_id: str
    tool_output: Any


def auth_config(raw):
    source = os.getenv("ARGUS_SERVE_AUTH_TOKENS")
    if source is not None:
        try:
            configured = json.loads(source)
        except ValueError:
            raise ConfigValidationError("Invalid ARGUS_SERVE_AUTH_TOKENS") from None
    else:
        configured = raw.get("auth_tokens", {})
    principals = validate({"auth_tokens": configured}).auth_tokens
    result = {}
    for token, principal in principals.items():
        key = expand(token)
        if not key or key in result or not principal.caller_id or not principal.role:
            raise ConfigValidationError("Invalid authentication mapping")
        result[key] = principal.model_dump()
    if not result and (source is not None or "auth_tokens" in raw):
        raise ConfigValidationError("Empty authentication mapping")
    return result


@contextmanager
def request_context(req, gateway):
    stack = gateway._stack.set(()) if isinstance(gateway, SecurityGateway) else None
    provenance = set_provenance(req.provenance)
    identity = set_caller_context(req.caller_id, req.hop_depth)
    try:
        yield
    finally:
        if stack is not None:
            gateway._stack.reset(stack)
        reset_caller_context(identity)
        reset_provenance(provenance)


def build_app(gateway, auth_tokens=None, *, daemon=None):
    from fastapi import FastAPI, Header, HTTPException, Request
    from fastapi.exceptions import RequestValidationError
    from fastapi.responses import JSONResponse

    from argus.security.exceptions import (
        AnomalyEscalateError,
        ArgusSecurityError,
        AuditUnavailableError,
    )
    from argus.security.hitl import HITLConfig

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            if daemon:
                daemon.stop()

    app = FastAPI(title="Argus REST Sidecar", lifespan=lifespan)
    pending = {}
    if isinstance(gateway, SecurityGateway):
        gateway._config.anomaly_escalate_raises = True

    def validate_payload(body):
        # Reject invalid Unicode and excessive nesting before issuing a decision.
        try:
            normalize(vars(body))
        except ValueError:
            raise HTTPException(400, "Invalid payload") from None

    def authenticate(authorization):
        if auth_tokens is None:
            return None
        scheme, _, token = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not token or token not in auth_tokens:
            raise HTTPException(401, "Bearer authentication required")
        return auth_tokens[token]

    @app.get("/")
    async def health_check():
        return {"status": "ok"}

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        return JSONResponse(status_code=422, content={"detail": "Invalid request"})

    @app.exception_handler(AuditUnavailableError)
    async def unavailable(request, exc):
        return JSONResponse(
            status_code=503, content={"decision": "block", "violation": "audit"}
        )

    @app.post("/authorize")
    @app.post("/tool-call")
    async def tool_call(
        req: ToolCallRequest, request: Request, authorization: str | None = Header(None)
    ):
        principal = authenticate(authorization)
        validate_payload(req)
        if principal:
            req.agent_role = principal["role"]
            req.caller_id = principal["caller_id"]
        cfg = getattr(gateway, "_hitl_config", None)
        if (
            isinstance(cfg, HITLConfig)
            and cfg.needs_approval(req.tool_name)
            and not cfg.webhook_url
        ):
            if isinstance(gateway, SecurityGateway):
                from argus.security.gateway import Invocation

                with request_context(req, gateway):
                    gateway.push_call(
                        Invocation(
                            req.tool_name, req.agent_role, req.caller_id, req.hop_depth
                        )
                    )
                    try:
                        await asyncio.to_thread(
                            gateway._record,
                            "hitl",
                            "block",
                            event_type="hitl_decision",
                            approved=False,
                            rule="hitl_unavailable",
                        )
                    finally:
                        gateway.discard_call()
            return JSONResponse(
                status_code=503,
                content={"decision": "block", "violation": "hitl_unavailable"},
            )
        with request_context(req, gateway):
            await gate(
                gateway,
                "pre_tool_call",
                req.agent_role,
                req.tool_name,
                req.tool_input,
                caller_id=req.caller_id,
                hop_depth=req.hop_depth,
            )
            invocation = (
                gateway.current_call if isinstance(gateway, SecurityGateway) else None
            )
            entry = dict(
                event_type="tool_call_pre",
                tool_name=req.tool_name,
                agent_role=invocation.agent_role if invocation else req.agent_role,
                caller_id=req.caller_id,
                invocation_id=invocation.invocation_id if invocation else None,
            )
            if invocation:
                entry = gateway._log_redactor.clean(entry)
            if request.url.path.endswith("/authorize"):
                now = time.monotonic()
                while pending and next(iter(pending.values()))[0] <= now:
                    pending.pop(next(iter(pending)))
                owner = principal["caller_id"] if principal else None
                if (
                    len(pending) >= 4096
                    or sum(
                        (item[1] or {}).get("caller_id") == owner
                        for item in pending.values()
                    )
                    >= 128
                ):
                    raise HTTPException(503, "Too many pending decisions")
                identifier = secrets.token_urlsafe(32)
                # Retain correlation data only, never the raw input.
                req.tool_input = {}
                req.tool_output = None
                pending[identifier] = (now + 300, principal, req, invocation)
                return dict(decision="allow", decision_id=identifier, audit_entry=entry)
            clean = None
            if req.tool_output is not None:
                clean = await gate(gateway, "post_tool_call", req.tool_output)
            return ToolCallResponse(
                decision="allow", tool_output=clean, audit_entry=entry
            )

    @app.post("/filter")
    async def filter_output(
        body: FilterRequest, authorization: str | None = Header(None)
    ):
        principal = authenticate(authorization)
        validate_payload(body)
        item = pending.get(body.decision_id)
        if not item or item[0] <= time.monotonic() or item[1] != principal:
            raise HTTPException(404, "Unknown or expired decision")
        _, _, req, invocation = pending.pop(body.decision_id)
        with request_context(req, gateway):
            if invocation:
                gateway.push_call(invocation)
            clean = await gate(gateway, "post_tool_call", body.tool_output)
            return dict(
                decision="allow", decision_id=body.decision_id, tool_output=clean
            )

    @app.exception_handler(AnomalyEscalateError)
    async def anomaly_escalate_handler(request: Request, exc: AnomalyEscalateError):
        """CLEAN-03: REST sidecar surfaces anomaly-only ESCALATE as 503 with the
        verbatim HITL banner schema so clients can render the same prompt UI."""
        return JSONResponse(
            status_code=503,
            content={
                "decision": "block",
                "violation": "anomaly_escalate",
                "detail": "Security policy blocked this request",
                "metric_type": exc.metric_type,
                "z_score": exc.z_score,
                "baseline": exc.baseline,
                "observed": exc.observed,
                "recent_calls": exc.recent_calls,
                "caller_id": exc.caller_id,
                "hop_depth": exc.hop_depth,
                "audit_entry": {
                    "event_type": "anomaly_escalate",
                    "tool_name": exc.tool_name,
                    "metric_type": exc.metric_type,
                    "caller_id": exc.caller_id,
                    "hop_depth": exc.hop_depth,
                },
            },
        )

    @app.exception_handler(ArgusSecurityError)
    async def security_error_handler(request: Request, exc: ArgusSecurityError):
        return JSONResponse(
            status_code=403,
            content={
                "decision": "block",
                "violation": exc.gate,
                "detail": "Security policy blocked this request",
                "audit_entry": {
                    "event_type": "violation",
                    "gate": exc.gate,
                },
            },
        )

    return app


def serve_command(
    insecure_allow_unauthenticated: bool = typer.Option(
        False, "--insecure-allow-unauthenticated"
    ),
    config: Path = typer.Option(
        Path("argus.yaml"), "--config", help="Path to argus.yaml"
    ),
    host: str = typer.Option("127.0.0.1", "--host", help="Bind address"),
    port: int = typer.Option(8080, "--port", help="Bind port"),
    audit_dir: Path = typer.Option(
        Path("./runs/serve"), "--audit-dir", help="Audit log directory"
    ),
) -> None:
    """Start the Argus REST API sidecar."""
    if not config.exists():
        typer.echo(f"Error: Config file not found: {config}", err=True)
        raise typer.Exit(code=2)

    try:
        asyncio.run(
            _serve_async(config, host, port, audit_dir, insecure_allow_unauthenticated)
        )
    except ConfigValidationError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(2)


async def _serve_async(
    config: Path, host: str, port: int, audit_dir: Path, insecure=False
) -> None:
    """Wire and run the Argus REST sidecar."""
    try:
        import uvicorn
        import yaml
    except ImportError:
        typer.echo("Error: Install the REST extra: pip install argus[rest]")
        raise typer.Exit(code=2)

    from argus.policy.config import load_gateway_config
    from argus.security.audit.daemon import AuditDaemon
    from argus.security.audit.logger import AuditLogger
    from argus.security.gateway import SecurityGateway

    try:
        from argus.observability.otel import build_security_otel_emitter
    except ImportError:
        build_security_otel_emitter = None  # type: ignore[assignment]

    # Ensure audit directory exists
    audit_dir.mkdir(parents=True, exist_ok=True)

    socket_path = str(audit_dir / "audit.sock")
    log_path = str(audit_dir / "audit.jsonl")
    daemon = AuditDaemon(socket_path=socket_path, log_path=log_path)
    daemon.start()

    try:
        with open(config) as f:
            try:
                raw = yaml.safe_load(f)
            except yaml.YAMLError:
                raise ConfigValidationError("Invalid YAML") from None
            raw = {} if raw is None else raw

        gateway_config = load_gateway_config(raw)
        tokens = auth_config(raw)
        if not tokens and not insecure:
            raise ConfigValidationError(
                "Configure auth_tokens or pass --insecure-allow-unauthenticated"
            )
        from argus.observability.manager import ObsConfig, ObservabilityManager

        obs = ObservabilityManager(
            ObsConfig(
                trace_path=audit_dir / "trace.jsonl",
                security_stream_path=audit_dir / "security.jsonl",
                enabled=True,
            )
        )

        # CLEAN-03: REST sidecar cannot block on terminal HITL. Opt into the
        # AnomalyEscalateError raise path so anomaly-only ESCALATE surfaces as
        # 503 instead of hanging the worker on stdin.
        gateway_config.anomaly_escalate_raises = True

        audit_logger = AuditLogger(socket_path)

        security_otel = None
        if build_security_otel_emitter is not None and gateway_config.otel is not None:
            security_otel = build_security_otel_emitter(gateway_config.otel)

        gateway = SecurityGateway(
            config=gateway_config,
            obs=obs,
            audit_logger=audit_logger,
            security_otel=security_otel,
        )

        app = build_app(gateway, tokens or None, daemon=daemon)

        typer.echo(f"Argus REST sidecar listening on http://{host}:{port}")

        server_config = uvicorn.Config(app, host=host, port=port, log_level="warning")
        server = uvicorn.Server(server_config)
        await server.serve()
    finally:
        daemon.stop()
