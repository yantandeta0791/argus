"""Load security policies without importing an LLM provider."""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field

from argus.policy.schema import SecretsConfig as SecretsConfig
from argus.policy.schema import validate
from argus.security.exceptions import ConfigValidationError
from argus.security.permission.policy import Constraints, PolicyConfig, PolicyRule


def expand(value):
    def resolve(m):
        if not os.getenv(m[1]):
            raise ConfigValidationError(f"Missing environment variable {m[1]}")
        return os.environ[m[1]]

    return re.sub(r"\$\{(\w+)\}", resolve, value) if value else value


@dataclass
class OtelConfig:
    """OTel OTLP exporter configuration. All exporter values use OTLP protocol."""

    exporter: str = "otlp"  # otlp | datadog | grafana — all use OTLP protocol
    endpoint: str = "http://localhost:4317"
    headers: dict[str, str] = field(default_factory=dict)


def load_otel_config(raw: dict):
    """Parse otel: YAML section into OtelConfig.

    Accepts the raw dict from yaml.safe_load(argus.yaml).
    Substitutes ${ENV_VAR} placeholders in header values.
    Returns OtelConfig if otel section present, None otherwise.

    OtelConfig is a dataclass here (not lazy-imported) — no circular import risk.
    OPS-03.
    """
    if "otel" not in raw:
        return None
    otel_raw = raw.get("otel") or {}
    headers_raw = otel_raw.get("headers", {}) or {}
    headers = {
        k: re.sub(r"\$\{(\w+)\}", lambda m: os.environ.get(m.group(1), ""), str(v))
        for k, v in headers_raw.items()
    }
    return OtelConfig(
        exporter=otel_raw.get("exporter", "otlp"),
        endpoint=otel_raw.get("endpoint", "http://localhost:4317"),
        headers=headers,
    )


def load_hitl_config(raw: dict):
    """Parse tools: and hitl: YAML sections into HITLConfig.

    Accepts the raw dict from yaml.safe_load(argus.yaml).
    Returns HITLConfig if any tools require approval or a timeout is set.
    Returns None if neither section is present with relevant keys.

    HITLConfig is imported lazily to avoid circular imports between argus.llm
    and argus.security.
    """
    tools_raw = raw.get("tools", {}) or {}
    hitl_raw = raw.get("hitl", {}) or {}
    require_approval = {
        name: cfg["require_approval"]
        for name, cfg in tools_raw.items()
        if "require_approval" in (cfg or {})
    }
    timeout = hitl_raw.get("timeout_seconds", None)
    webhook_url = expand(hitl_raw.get("webhook_url"))
    webhook_secret = expand(hitl_raw.get("webhook_secret"))
    if webhook_url is not None:
        from urllib.parse import urlsplit

        try:
            dest = urlsplit(webhook_url)
            if dest.scheme not in {"http", "https"} or not dest.hostname:
                raise ValueError
        except ValueError:
            raise ConfigValidationError("Invalid hitl.webhook_url") from None
    if webhook_secret == "":
        raise ConfigValidationError("Empty hitl.webhook_secret")
    signed = hitl_raw.get("require_signed_response", False)
    if signed and not webhook_secret:
        raise ConfigValidationError("Signed responses require hitl.webhook_secret")
    webhook_timeout = float(hitl_raw.get("webhook_timeout_seconds", 30.0))
    if not require_approval and timeout is None and webhook_url is None:
        return None
    from argus.security.hitl import HITLConfig  # lazy import — avoids circular dep

    return HITLConfig(
        require_approval=require_approval,
        timeout_seconds=timeout,
        webhook_url=webhook_url,
        webhook_secret=webhook_secret,
        webhook_timeout_seconds=webhook_timeout,
        require_signed_response=signed,
        allow_unsigned_response=hitl_raw.get("allow_unsigned_response", False),
    )


def load_rbac_config(raw):
    config = validate(raw)
    roles = config.rbac.roles if config.rbac else {}
    rules = []
    constraints = {}
    for role, spec in roles.items():
        constraints[role] = Constraints(**spec.model_dump(exclude={"allow", "deny"}))
        for effect in ("allow", "deny"):
            for item in getattr(spec, effect):
                fields = {"tool": item} if isinstance(item, str) else item.model_dump()
                rules.append(PolicyRule(role=role, effect=effect, **fields))
    return PolicyConfig(
        rules=rules,
        role_constraints=constraints,
        permissive=config.policy.mode == "permissive",
    )


def load_secrets_config(raw):
    return validate(raw).secrets


def load_egress_config(raw: dict) -> list[str]:
    """Parse egress: YAML section into an allowlist of hostnames/URLs.

    Returns [] when the section is absent.

    POLC-03: egress.allowlist → list[str].
    """
    egress_raw = raw.get("egress", {}) or {}
    return list(egress_raw.get("allowlist") or [])


def load_egress_enforce(raw: dict) -> bool:
    """Parse egress.enforce flag (v0.6).

    Default False (log-only, v0.x behavior). True makes egress violations
    raise EgressViolationError — fail-closed application-level enforcement.
    """
    egress_raw = raw.get("egress", {}) or {}
    return bool(egress_raw.get("enforce", False))


def load_anomaly_config(raw):
    from argus.security.anomaly.detector import AnomalyConfig

    section = validate(raw).anomaly
    if raw.get("anomaly") and section.enabled:
        return AnomalyConfig(**section.model_dump())


def load_agents_config(raw):
    from argus.security.identity import AgentRegistryConfig

    if raw.get("agents"):
        section = validate(raw).agents
        return AgentRegistryConfig(
            {k: v.role or k for k, v in section.registry.items()},
            section.max_delegation_depth,
        )


def load_provenance_config(raw):
    return {
        k: v.provenance_required
        for k, v in validate(raw).tools.items()
        if v.provenance_required
    } or None


def load_policy_metadata(raw):
    policy = {k: v for k, v in (raw.get("policy") or {}).items() if k != "hash"}
    relevant = {
        k: v
        for k, v in raw.items()
        if k not in {"models", "otel", "policy", "auth_tokens"}
    }
    if raw.get("auth_tokens"):
        pairs = {(p["caller_id"], p["role"]) for p in raw["auth_tokens"].values()}
        relevant["principals"] = [
            {"caller_id": caller, "role": role} for caller, role in sorted(pairs)
        ]
    relevant["policy"] = policy
    digest = hashlib.sha256(
        json.dumps(relevant, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return {
        "policy_hash": digest,
        **{f"policy_{k}": v for k, v in policy.items() if k in ("name", "version")},
    }


def load_policy_mode(raw):
    return validate(raw).policy.mode


def load_gateway_config(raw: dict):
    """Assemble a GatewayConfig from a raw yaml.safe_load dict.

    Calls all section loaders and returns a fully populated GatewayConfig.
    Raises ConfigValidationError on any invalid policy rule.
    Lazy-imports GatewayConfig to avoid circular imports between argus.llm and argus.security.
    """
    from argus.security.gateway import GatewayConfig

    permissions = load_rbac_config(raw)
    secrets = load_secrets_config(raw)
    egress = load_egress_config(raw)
    hitl = load_hitl_config(raw)
    otel = load_otel_config(raw)
    agents_cfg = load_agents_config(raw)
    anomaly = load_anomaly_config(raw)
    provenance_required = load_provenance_config(raw)
    egress_enforce = load_egress_enforce(raw)
    policy_metadata = load_policy_metadata(raw)
    policy_mode = load_policy_mode(raw)

    return GatewayConfig(
        permissions=permissions,
        secret_patterns=secrets.patterns,
        prompt_shield_patterns=validate(raw).prompt_shield.patterns,
        egress_allowlist=egress,
        egress_enforce=egress_enforce,
        policy_metadata=policy_metadata,
        policy_mode=policy_mode,
        hitl=hitl,
        otel=otel,
        agents=agents_cfg,
        max_delegation_depth=agents_cfg.max_delegation_depth
        if agents_cfg is not None
        else 3,
        anomaly=anomaly,
        provenance_required=provenance_required,
    )
