"""
Argus — Deterministic Security Enforcement for AI Agents.

Phase 1 exports: security foundation (all gates, exceptions, events).
Phase 2 will add: state machine, tool contracts.
"""

from argus.security.audit.chain import verify_chain
from argus.security.events import GateType, SecurityEvent
from argus.security.exceptions import (
    ArgusSecurityError,
    AuditUnavailableError,
    EgressViolationError,
    InjectionDetectedError,
    PermissionDeniedError,
)
from argus.security.gateway import GatewayConfig, SecurityGateway

__version__ = "0.8.0"

__all__ = [
    # Exceptions (Phase 2 catches these at state machine boundary)
    "ArgusSecurityError",
    "PermissionDeniedError",
    "InjectionDetectedError",
    "EgressViolationError",
    "AuditUnavailableError",
    # Events (Phase 7 consumes these)
    "SecurityEvent",
    "GateType",
    # Gateway (Phase 2 instantiates this)
    "SecurityGateway",
    "GatewayConfig",
    # Audit verification (Phase 8 CLI exposes this)
    "verify_chain",
    "__version__",
]
