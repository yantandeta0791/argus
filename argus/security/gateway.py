"""Mediated pre-call and post-call enforcement with correlated evidence."""

from __future__ import annotations

import asyncio
import inspect
import json
from collections import deque
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from fnmatch import fnmatchcase
from typing import Any, Optional
from uuid import uuid4

from argus.security.anomaly.detector import AnomalyDetector, ResponseLevel
from argus.security.audit.logger import AuditLogger
from argus.security.egress.checker import EgressChecker
from argus.security.events import GateType, SecurityEvent
from argus.security.exceptions import (
    AnomalyBlockedError,
    AnomalyEscalateError,
    ApprovalDeniedError,
    ArgusSecurityError,
    DelegationDepthError,
    InjectionDetectedError,
    PermissionDeniedError,
    ProvenanceViolationError,
)
from argus.security.hitl import HITLConfig, HITLGate
from argus.security.identity import (
    AgentRegistry,
    AgentRegistryConfig,
    get_caller_context,
)
from argus.security.mediation import retrieval
from argus.security.payload import leaves, normalize, restore_values
from argus.security.permission.enforcer import (
    PermissionEnforcer,
    canonical_host,
    destinations,
)
from argus.security.permission.policy import PolicyConfig
from argus.security.policy_decision import PolicyDecision
from argus.security.prompt_shield.shield import PromptShield
from argus.security.provenance import get_provenance, mark_retrieval, turn_active
from argus.security.redactor.redactor import SecretRedactor


@dataclass
class GatewayConfig:
    """
    Flat config for SecurityGateway. Constructed from argus.yaml at startup.
    An empty policy denies tool calls.
    """

    permissions: Optional[PolicyConfig] = None
    secret_patterns: list[str] = field(default_factory=list)
    prompt_shield_patterns: list[str] = field(default_factory=list)
    egress_allowlist: list[str] = field(default_factory=list)
    hitl: Optional[HITLConfig] = None
    otel: Optional[Any] = (
        None  # OtelConfig from argus/llm/config.py (lazy typed to avoid circular import)
    )
    agents: Optional[Any] = (
        None  # AgentRegistryConfig (lazy typed to avoid circular import) — MAGNT-01
    )
    max_delegation_depth: int | None = None
    anomaly: Optional[Any] = (
        None  # AnomalyConfig (lazy typed to avoid circular import) — ANOM-01
    )
    anomaly_escalate_raises: bool = False  # CLEAN-03: raise instead of terminal HITL
    provenance_required: Optional[dict[str, str]] = (
        None  # PROV-03: tool_name -> Provenance value ("any" entries are ignored)
    )
    egress_enforce: bool = False  # v0.6: True -> egress violations raise (fail-closed)
    policy_metadata: Optional[dict[str, Any]] = (
        None  # v0.6: version/name/hash provenance stamped into every audit event
    )
    policy_mode: str = "enforce"  # v0.8: enforce blocks; shadow only records decisions

    def __post_init__(self):
        if self.max_delegation_depth is None:
            self.max_delegation_depth = (
                self.agents.max_delegation_depth if self.agents else 3
            )
        elif self.agents:
            # Conflicting SDK limits must never weaken the stricter boundary.
            self.max_delegation_depth = min(
                self.max_delegation_depth, self.agents.max_delegation_depth
            )
            self.agents = replace(
                self.agents, max_delegation_depth=self.max_delegation_depth
            )


@dataclass
class Invocation:
    tool_name: str
    agent_role: str
    caller_id: str | None
    hop_depth: int
    invocation_id: str = field(default_factory=lambda: str(uuid4()))


class SecurityGateway:
    def __init__(
        self,
        config: GatewayConfig,
        audit_logger: AuditLogger,
        obs=None,
        security_otel=None,
    ):
        self._config = config
        self._audit = audit_logger
        self._obs = obs
        self._security_otel = security_otel
        self._policy_metadata = dict(config.policy_metadata or {})
        self._hitl_config = config.hitl
        self._agent_registry = AgentRegistry(
            config.agents
            or AgentRegistryConfig(max_delegation_depth=config.max_delegation_depth)
        )
        permissions = config.permissions
        if config.policy_mode == "permissive":
            permissions = PolicyConfig.model_validate(permissions or {}).model_copy(
                update={"permissive": True}
            )
        self._permission = PermissionEnforcer(permissions)
        self._shield = PromptShield(config.prompt_shield_patterns)
        self._security_events = deque(maxlen=1024)
        self._stack = ContextVar("argus_invocations", default=())
        self._redactor = SecretRedactor(
            event_sink=self._event, extra_patterns=config.secret_patterns
        )
        self._log_redactor = SecretRedactor(extra_patterns=config.secret_patterns)
        self._egress = EgressChecker(
            [canonical_host(h) for h in config.egress_allowlist],
            self._event,
            config.egress_enforce,
        )
        enabled = config.anomaly and config.anomaly.enabled
        self._anomaly_freq = (
            AnomalyDetector(config.anomaly, "frequency") if enabled else None
        )
        self._anomaly_egress = (
            AnomalyDetector(config.anomaly, "egress") if enabled else None
        )

    @property
    def current_call(self):
        stack = self._stack.get()
        return stack[-1] if stack else None

    def push_call(self, call):
        return self._stack.set((*self._stack.get(), call))

    def discard_call(self):
        self._stack.set(self._stack.get()[:-1])

    def _event(self, event):
        call = self.current_call
        if call:
            event = event.model_copy(
                update=dict(
                    caller_id=call.caller_id,
                    hop_depth=call.hop_depth,
                    agent_role=call.agent_role,
                    tool_name=event.tool_name or call.tool_name,
                    metadata={**event.metadata, "invocation_id": call.invocation_id},
                )
            )
        event = event.model_copy(
            update=self._log_redactor.clean(
                event.model_dump(
                    include={
                        "caller_id",
                        "tool_name",
                        "agent_role",
                        "rule_triggered",
                        "blocked_value",
                        "metadata",
                    }
                )
            )
        )
        self._security_events.append(event)
        if self._obs:
            self._obs.on_security_event(event)

    def _record(
        self,
        gate,
        outcome="allow",
        *,
        event_type="policy_decision",
        rule=None,
        reason="",
        **extra,
    ):
        call = self.current_call
        decision = PolicyDecision(
            decision_id=str(uuid4()),
            mode=self._config.policy_mode,
            outcome=outcome,
            gate=gate,
            rule=rule,
            reason=reason or f"{gate} {outcome}",
            provenance=get_provenance().value,
            policy_metadata=self._policy_metadata,
            **vars(call),
        )
        self._audit.send(
            self._log_redactor.clean(
                {**decision.to_audit_event(), "event_type": event_type, **extra}
            )
        )
        if outcome in ("block", "redacted", "violation", "warn", "escalate"):
            if gate not in ("egress", "redaction"):
                self._event(
                    SecurityEvent.from_context(
                        gate=GateType(gate),
                        outcome="blocked" if outcome == "block" else outcome,
                        rule_triggered=rule,
                    )
                )
            if self._security_otel:
                self._security_otel.emit_security_violation(
                    event_type=gate,
                    tool_name=self._log_redactor.redact(call.tool_name),
                    severity="CRITICAL" if gate == "prompt_shield" else "HIGH",
                    agent_role=self._log_redactor.redact(call.agent_role),
                    caller_id=self._log_redactor.clean(call.caller_id),
                    hop_depth=call.hop_depth,
                )

    def _gate(self, gate, check, *, shadowable=False, rule=None):
        try:
            check()
        except ArgusSecurityError as exc:
            shadow = shadowable and self._config.policy_mode == "shadow"
            self._record(gate, "would_block" if shadow else "block", rule=exc.rule)
            if not shadow:
                raise
        else:
            self._record(gate, rule=rule)

    def _check_hosts(self, hosts, name, phase):
        violation = False
        try:
            for host in sorted(set(hosts)):
                violation |= bool(
                    self._egress.check(hostname=canonical_host(host), skill_name=name)
                )
        except ArgusSecurityError:
            self._record("egress", "block", phase=phase)
            raise
        self._record("egress", "violation" if violation else "allow", phase=phase)

    def _anomaly(self, detector, value, metric):
        if detector is None:
            return None
        call = self.current_call
        caller = call.caller_id or call.agent_role
        result = detector.record_and_check(
            caller_id=caller, value=value, tool_name=call.tool_name
        )
        level = result.level
        details = dict(
            metric_type=metric,
            z_score=result.z_score,
            baseline=result.baseline,
            observed=result.observed,
        )
        self._record(
            "anomaly",
            level.value if level != ResponseLevel.OK else "allow",
            event_type={
                ResponseLevel.BLOCK: "anomaly_blocked",
                ResponseLevel.WARN: "anomaly_warn",
            }.get(level, "policy_decision"),
            **details,
        )
        if level == ResponseLevel.BLOCK:
            raise AnomalyBlockedError(
                "anomaly", call.tool_name, f"{metric} threshold exceeded"
            )
        if level == ResponseLevel.ESCALATE:
            details["recent_calls"] = detector.get_recent_calls(
                caller, tool_name=call.tool_name
            )
            return details

    def _approval(self, name, data, anomaly):
        call = self.current_call
        cfg = self._hitl_config or HITLConfig()
        if not cfg.needs_approval(name):
            if not anomaly:
                self._record("hitl", "skip")
                return
            if self._config.anomaly_escalate_raises and not cfg.webhook_url:
                raise AnomalyEscalateError(
                    tool_name=name,
                    caller_id=call.caller_id,
                    hop_depth=call.hop_depth,
                    **anomaly,
                )
        safe = self._log_redactor.clean(data)
        return dict(
            tool_name=name,
            tool_input=safe,
            caller_id=call.caller_id,
            hop_depth=call.hop_depth,
            max_depth=self._agent_registry.max_depth,
            anomaly_context=anomaly,
            provenance=get_provenance().value,
        )

    def _decision(self, request, exc=None):
        self._record(
            "hitl",
            "block" if exc else "allow",
            event_type="hitl_decision",
            approved=not exc,
            tool_input=request["tool_input"],
            **({"timed_out": exc.timed_out, "rule": exc.rule} if exc else {}),
        )

    def _approve(self, request):
        if request:
            try:
                HITLGate(self._hitl_config or HITLConfig()).check(**request)
            except ApprovalDeniedError as exc:
                self._decision(request, exc)
                raise
            self._decision(request)

    async def _aapprove(self, request):
        if request:
            try:
                await HITLGate(self._hitl_config or HITLConfig()).acheck(**request)
            except ApprovalDeniedError as exc:
                await asyncio.to_thread(self._decision, request, exc)
                raise
            await asyncio.to_thread(self._decision, request)

    def pre_tool_call(self, agent_role, tool_name, tool_input, **kwargs):
        stack = self._stack.get()
        try:
            request = self._pre(agent_role, tool_name, tool_input, **kwargs)
            self._approve(request)
            self._record("audit", event_type="tool_call_pre")
            return tool_input
        except BaseException:
            self._stack.set(stack)
            raise

    def _pre(
        self,
        agent_role: str,
        tool_name: str,
        tool_input: dict,
        *,
        caller_id=None,
        hop_depth=None,
    ):
        caller, depth = get_caller_context()
        call = Invocation(
            tool_name,
            agent_role,
            caller if caller_id is None else caller_id,
            depth if hop_depth is None else hop_depth,
        )
        self.push_call(call)

        def identity():
            maximum = self._agent_registry.max_depth
            if not 0 <= call.hop_depth <= maximum:
                raise DelegationDepthError(
                    "identity",
                    tool_name,
                    f"hop_depth={call.hop_depth} max={maximum}",
                    call.caller_id,
                    call.hop_depth,
                )
            call.agent_role = self._agent_registry.resolve_role(
                call.caller_id, agent_role
            )

        self._gate("identity", identity)
        policies = self._config.provenance_required or {}
        matches = (
            {policies[tool_name]}
            if tool_name in policies
            else {
                value
                for pattern, value in policies.items()
                if fnmatchcase(tool_name, pattern)
            }
        ) - {"any"}
        for required in sorted(matches):

            def provenance():
                active = get_provenance().value
                if not turn_active() or active != required:
                    raise ProvenanceViolationError(
                        "provenance",
                        tool_name,
                        f"provenance_required={required} but active={active}"
                        if turn_active()
                        else f"provenance_required={required} but no active user_turn",
                        active,
                        required,
                    )

            self._gate(
                "provenance",
                provenance,
                shadowable=True,
                rule=f"provenance_required={required}",
            )
        if not matches:
            self._record("provenance", "skip")
        try:
            tool_input = normalize(tool_input)
        except ValueError:
            self._record("permission", "block", rule="uninspectable input")
            raise PermissionDeniedError(
                "permission", tool_name, "uninspectable input"
            ) from None
        self._gate(
            "permission",
            lambda: self._permission.enforce(call.agent_role, tool_name, tool_input),
            shadowable=True,
            rule=f"role={call.agent_role} tool={tool_name}",
        )
        if self._config.egress_allowlist or self._config.egress_enforce:
            self._check_hosts(destinations(tool_input), tool_name, "pre")
        anomaly = self._anomaly(self._anomaly_freq, None, "frequency")
        return self._approval(tool_name, tool_input, anomaly)

    def _ensure_call(self):
        if not self.current_call:
            self.push_call(
                Invocation("[post_tool_call]", "unknown", *get_caller_context())
            )

    def post_tool_call(self, tool_output, skill_manifest=None):
        self._ensure_call()
        try:
            clean, size, request = self._post(tool_output)
            try:
                self._approve(request)
            except ApprovalDeniedError:
                clean = self._suppress()
            result = self._finish(clean, size, skill_manifest)
            if turn_active():
                mark_retrieval()
            return result
        finally:
            self.discard_call()

    def _post(self, original):
        try:
            output = normalize(original)
        except ValueError:
            self._record("prompt_shield", "block", rule="uninspectable output")
            raise InjectionDetectedError(
                "prompt_shield", "[omitted]", "uninspectable output"
            ) from None

        def scan():
            for _, value in leaves(output):
                if isinstance(value, str):
                    self._shield.scan(value)

        self._gate("prompt_shield", scan)
        clean = self._redactor.clean(output)
        self._record("redaction", "redacted" if clean != output else "allow")
        size = (
            len(clean)
            if isinstance(clean, str)
            else len(json.dumps(clean, default=str))
        )
        try:
            anomaly = self._anomaly(self._anomaly_egress, float(size), "egress")
            request = (
                self._approval("[egress-volume]", {"output_length": size}, anomaly)
                if anomaly
                else None
            )
        except AnomalyBlockedError:
            return "[ANOMALY: output suppressed]", size, None
        return restore_values(original, output, clean), size, request

    def _suppress(self):
        self._record(
            "anomaly",
            "block",
            event_type="anomaly_blocked",
            metric_type="egress",
            denied_by="hitl",
        )
        return "[ANOMALY: output suppressed]"

    def _finish(self, clean, size, manifest):
        if manifest is not None:
            self._check_hosts(
                getattr(manifest, "egress_allowlist", []) or [],
                getattr(manifest, "name", "unknown"),
                "post",
            )
        self._record("audit", event_type="tool_call_post", output_length=size)
        return clean

    async def apre_tool_call(self, agent_role, tool_name, tool_input, **kwargs):
        # ContextVar updates do not propagate back from worker threads.
        def start():
            request = self._pre(agent_role, tool_name, tool_input, **kwargs)
            return self.current_call, request

        invocation, request = await asyncio.to_thread(start)
        token = self.push_call(invocation)
        try:
            await self._aapprove(request)
            await asyncio.to_thread(self._record, "audit", event_type="tool_call_pre")
            return tool_input
        except BaseException:
            self._stack.reset(token)
            raise

    async def apost_tool_call(self, tool_output, skill_manifest=None):
        self._ensure_call()
        try:
            if not (self._hitl_config and self._hitl_config.webhook_url):
                return await asyncio.to_thread(
                    self.post_tool_call, tool_output, skill_manifest
                )
            clean, size, request = await asyncio.to_thread(self._post, tool_output)
            try:
                await self._aapprove(request)
            except ApprovalDeniedError:
                clean = await asyncio.to_thread(self._suppress)
            result = await asyncio.to_thread(self._finish, clean, size, skill_manifest)
            if turn_active():
                mark_retrieval()
            return result
        finally:
            self.discard_call()

    async def execute(
        self,
        agent_role,
        tool_name,
        tool_fn,
        tool_input,
        *,
        skill_manifest=None,
        **identity,
    ):
        token = self._stack.set(self._stack.get())
        try:
            data = await self.apre_tool_call(
                agent_role, tool_name, tool_input, **identity
            )
            raw = await asyncio.to_thread(tool_fn, **data)
            if inspect.isawaitable(raw):
                raw = await raw
            with retrieval():
                return await self.apost_tool_call(raw, skill_manifest)
        finally:
            self._stack.reset(token)

    @property
    def security_events(self):
        return list(self._security_events)
