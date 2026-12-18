"""Strict schema for the complete configuration document."""

import re
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    NonNegativeFloat,
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
    ValidationError,
    field_validator,
)

from argus.security.exceptions import ConfigValidationError
from argus.security.permission.policy import Constraints, ToolRule


class Section(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, allow_inf_nan=False, hide_input_in_errors=True
    )


class Models(Section):
    default: str = "anthropic/claude-sonnet-4-6"
    states: dict[
        Literal["PLAN", "EXECUTE", "VERIFY", "REFLECT", "COMMIT"], str | None
    ] = {}
    tasks: dict[str, str] = {}


class Caps(Section):
    per_day_usd: NonNegativeFloat | None = None
    per_task_usd: NonNegativeFloat | None = None
    per_session_usd: NonNegativeFloat | None = None


class Spend(Caps):
    profiles: dict[str, Caps] = {}


class Policy(Section):
    mode: Literal["enforce", "shadow", "permissive"] = "enforce"
    name: str | None = None
    version: str | int | float | None = None
    hash: str | None = None


class Role(Constraints):
    allow: list[str | ToolRule] = []
    deny: list[str | ToolRule] = []


class RBAC(Section):
    roles: dict[str, Role] = {}


class Tool(Section):
    require_approval: bool = False
    provenance_required: (
        Literal["any", "user_originated", "untrusted_retrieval", "system"] | None
    ) = None


class HITL(Section):
    timeout_seconds: NonNegativeInt | None = None
    webhook_url: str | None = None
    webhook_secret: str | None = None
    webhook_timeout_seconds: PositiveFloat = 30
    require_signed_response: bool = False
    allow_unsigned_response: bool = False


class SecretsConfig(Section):
    patterns: list[str] = []

    @field_validator("patterns")
    @classmethod
    def valid_patterns(cls, patterns):
        try:
            for p in patterns:
                re.compile(p)
        except re.error as exc:
            raise ValueError("Invalid regex pattern") from exc
        return patterns


class Egress(Section):
    allowlist: list[str] = []
    enforce: bool = False


class Agent(Section):
    role: str | None = None


class Agents(Section):
    registry: dict[str, Agent] = {}
    max_delegation_depth: NonNegativeInt = 3


class Anomaly(Section):
    enabled: bool = True
    window_seconds: PositiveInt = 60
    min_observations: PositiveInt = 10
    warn_z: PositiveFloat = 2
    escalate_z: PositiveFloat = 3
    block_z: PositiveFloat = 4
    max_calls_per_window: PositiveInt | None = None
    max_callers: PositiveInt = 1024
    spike_multiplier: PositiveFloat = 2
    min_rate_per_second: PositiveFloat = 6
    min_egress_chars: PositiveInt = 1024


class Otel(Section):
    exporter: Literal["otlp", "datadog", "grafana"] = "otlp"
    endpoint: str = "http://localhost:4317"
    headers: dict[str, str] = {}


class Principal(Agent):
    role: str
    caller_id: str


class RootConfig(Section):
    models: Models = Models()
    spend: Spend = Spend()
    policy: Policy = Policy()
    rbac: RBAC | None = None
    tools: dict[str, Tool] = {}
    hitl: HITL = HITL()
    secrets: SecretsConfig = SecretsConfig()
    prompt_shield: SecretsConfig = SecretsConfig()
    egress: Egress = Egress()
    agents: Agents = Agents()
    anomaly: Anomaly = Anomaly()
    otel: Otel = Otel()
    auth_tokens: dict[str, Principal] = {}


def validate(raw):
    try:
        return RootConfig.model_validate(raw)
    except ValidationError as exc:
        errors = []
        for error in exc.errors(include_input=False):
            path = ".".join(map(str, error["loc"]))
            if path.startswith("auth_tokens"):
                path = "auth_tokens"
            errors.append(f"{path}: {error['msg']}")
        raise ConfigValidationError("Invalid argus.yaml " + ", ".join(errors)) from None
