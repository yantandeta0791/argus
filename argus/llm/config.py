"""
LLM config layer for Argus.

ModelConfig   -- per-state and per-task model selection (COST-01, COST-02)
SpendConfig   -- per-task / per-session / per-day spend caps (COST-03)
load_config() -- reads argus.yaml using yaml.safe_load (PyYAML, already in deps)

Design: fresh ModelConfig per call -- no singleton caching. Simple and testable.
API keys never stored here -- must come from environment variables (ANTHROPIC_API_KEY).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from argus.policy.config import (  # noqa: F401
    OtelConfig,
    SecretsConfig,
    load_agents_config,
    load_anomaly_config,
    load_egress_config,
    load_egress_enforce,
    load_gateway_config,
    load_hitl_config,
    load_otel_config,
    load_policy_metadata,
    load_policy_mode,
    load_provenance_config,
    load_rbac_config,
    load_secrets_config,
)
from argus.policy.schema import validate


@dataclass
class SpendConfig:
    """Hard spend caps. None means no cap for that dimension."""

    per_task_usd: float | None = None
    per_session_usd: float | None = None
    per_day_usd: float | None = None


@dataclass
class ModelConfig:
    """Model selection configuration.

    Resolution priority (COST-01, COST-02):
      1. tasks[task_id]  -- per-task override (highest priority)
      2. states[state]   -- per-state config
      3. default         -- fallback

    None as a state value means no LLM call for that state (e.g., COMMIT).
    """

    default: str = "anthropic/claude-sonnet-4-6"
    states: dict[str, str | None] = field(default_factory=dict)
    tasks: dict[str, str] = field(default_factory=dict)
    spend: SpendConfig = field(default_factory=SpendConfig)


def load_config(path: Path | str = "argus.yaml") -> ModelConfig:
    with open(path) as f:
        raw = yaml.safe_load(f)
    raw = {} if raw is None else raw
    return model_config_from_raw(raw)


def model_config_from_raw(raw: dict) -> ModelConfig:
    return ModelConfig(
        **validate(raw).models.model_dump(), spend=load_spend_profiles(raw)
    )


def load_spend_profiles(raw: dict, active_profile: str | None = None) -> SpendConfig:
    """Parse spend: YAML section, optionally selecting a named profile.

    Profile selection priority:
      1. active_profile argument (explicit, highest priority)
      2. ARGUS_SPEND_PROFILE environment variable
      3. Flat spend keys (backward-compatible, no profiles)

    Raises ConfigValidationError if the selected profile name is not found.

    POLC-04: spend.profiles.<name> → SpendConfig.
    """
    from argus.security.exceptions import ConfigValidationError  # lazy import

    spend_raw = raw.get("spend", {}) or {}
    profiles = spend_raw.get("profiles", {}) or {}
    profile_name = active_profile or os.environ.get("ARGUS_SPEND_PROFILE")
    if profile_name:
        if profile_name not in profiles:
            raise ConfigValidationError(
                f"ARGUS_SPEND_PROFILE={profile_name!r} not found in argus.yaml "
                f"spend.profiles. Available: {sorted(profiles)}"
            )
        profile_raw = profiles[profile_name]
    else:
        profile_raw = {k: v for k, v in spend_raw.items() if k != "profiles"}
    spend_kwargs = {k: v for k, v in (profile_raw or {}).items() if v is not None}
    return SpendConfig(**spend_kwargs)
