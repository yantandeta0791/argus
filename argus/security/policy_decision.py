"""Normalized, immutable policy gate decisions for the audit stream."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import uuid4


class PolicyMode(StrEnum):
    """Supported operating modes for deterministic pre-call policy gates."""

    ENFORCE = "enforce"
    PERMISSIVE = "permissive"
    SHADOW = "shadow"


@dataclass(frozen=True)
class PolicyDecision:
    """One policy-gate evaluation, serialized through a single stable contract."""

    decision_id: str
    mode: Literal["enforce", "shadow", "permissive"] | PolicyMode
    outcome: str
    gate: str
    tool_name: str
    agent_role: str
    rule: str | None
    reason: str
    caller_id: str | None
    hop_depth: int
    provenance: str
    policy_metadata: dict[str, Any]

    timestamp: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    invocation_id: str = field(default_factory=lambda: str(uuid4()))

    def to_audit_event(self) -> dict[str, Any]:
        """Serialize a decision before the audit writer adds the chain link."""
        return {
            **self.policy_metadata,
            "timestamp": self.timestamp,
            "invocation_id": self.invocation_id,
            "policy_metadata": self.policy_metadata,
            "event_type": "policy_decision",
            "decision_id": self.decision_id,
            "mode": self.mode.value if isinstance(self.mode, PolicyMode) else self.mode,
            "outcome": self.outcome,
            "gate": self.gate,
            "tool_name": self.tool_name,
            "agent_role": self.agent_role,
            "rule": self.rule,
            "reason": self.reason,
            "caller_id": self.caller_id,
            "hop_depth": self.hop_depth,
            "provenance": self.provenance,
        }
