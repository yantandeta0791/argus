"""Validated, mediated tools with one circuit breaker per runner."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Type

from circuitbreaker import CircuitBreaker, CircuitBreakerError
from pydantic import BaseModel
from tenacity import (
    AsyncRetrying,
    retry_if_not_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from argus.security.mediation import gate, retrieval


@dataclass
class ToolManifest:
    """Declares the contract and resilience config for one tool.

    Fields:
        name:               Tool identifier used in audit logs and circuit breaker registry.
        input_schema:       Pydantic BaseModel subclass. Validated before execution (TOOL-01).
        output_schema:      Pydantic BaseModel subclass. Validated after return (TOOL-01).
        idempotent:         True (default) — retry on any exception. False — one attempt.
        max_attempts:       Maximum retry attempts including first call (TOOL-02).
        backoff_base:       Multiplier for wait_exponential in seconds (TOOL-02).
        failure_threshold:  Consecutive failures before circuit opens (TOOL-03).
        recovery_timeout:   Seconds before half-open probe attempt (TOOL-03).
    """

    name: str
    input_schema: Type[BaseModel]
    output_schema: Type[BaseModel]
    idempotent: bool = True
    max_attempts: int = 3
    backoff_base: float = 1.0
    failure_threshold: int = 5
    recovery_timeout: int = 30


class ToolRunner:
    """Runs a tool callable through the full validation + resilience + security pipeline.

    One ToolRunner per tool per StateMachine instance. Failure counts persist only for this runner.

    Args:
        manifest:  ToolManifest declaring the contract and resilience config.
        tool_fn:   Async callable: (validated_input: BaseModel) -> dict[str, Any].
                   Receives the Pydantic-validated input model, not the raw dict.
        gateway:   SecurityGateway. pre_tool_call and post_tool_call wrap execution.
                   ArgusSecurityError from either gate propagates immediately (not caught here).
        obs:       ObservabilityManager (optional). on_tool_call() emitted after each call.
                   None = no-op. Never raises.
    """

    def __init__(
        self, manifest: ToolManifest, tool_fn: Callable, gateway: Any, obs: Any = None
    ) -> None:
        self._manifest = manifest
        self._tool_fn = tool_fn
        self._gateway = gateway
        self._obs = obs

        self._breaker = CircuitBreaker(
            name=manifest.name,
            failure_threshold=manifest.failure_threshold,
            recovery_timeout=manifest.recovery_timeout,
        )

    async def call(self, agent_role: str, raw_input: dict[str, Any]) -> BaseModel:
        """Execute the tool through the full pipeline.

        Pipeline order:
          1. Pydantic input validation (raises ValidationError on mismatch — TOOL-01)
          2. SecurityGateway.pre_tool_call (raises ArgusSecurityError -> caller handles)
          3. tenacity retry + circuitbreaker execution (TOOL-02, TOOL-03, TOOL-04)
          4. SecurityGateway.post_tool_call on structured output (raises ArgusSecurityError -> caller handles)
          5. Pydantic output validation (raises ValidationError on mismatch — TOOL-01)

        Returns:
            Instance of manifest.output_schema (validated Pydantic model).

        Raises:
            pydantic.ValidationError:  Input or output schema mismatch.
            ArgusSecurityError:        Security gate violation (re-raised, not caught).
            CircuitBreakerError:       Circuit is open — subsequent calls fail fast (TOOL-03).
            Exception:                 Original tool exception after max retry attempts.
        """
        import time as _time

        # Step 1: Validate input before calling anything (TOOL-01)
        validated_input = self._manifest.input_schema.model_validate(raw_input)

        # Step 2: Security pre-call gate (ArgusSecurityError propagates up — not caught here)
        await gate(
            self._gateway,
            "pre_tool_call",
            agent_role,
            self._manifest.name,
            validated_input.model_dump(mode="json"),
        )

        # Step 3: Execute with retry + circuit breaker (time for observability)
        _t0 = _time.monotonic()
        try:
            raw_output = await self._execute_with_resilience(validated_input)
        except BaseException as exc:
            if discard := getattr(type(self._gateway), "discard_call", None):
                discard(self._gateway)
            _duration_ms = (_time.monotonic() - _t0) * 1000
            if self._obs is not None:
                try:
                    self._obs.on_tool_call(
                        self._manifest,
                        validated_input.model_dump(mode="json"),
                        None,
                        _duration_ms,
                        error=type(exc).__name__,
                    )
                except Exception:
                    pass
            raise

        _duration_ms = (_time.monotonic() - _t0) * 1000

        # Step 4: Security post-call gate on structured values (TOOL-01 output must be clean)
        if isinstance(raw_output, BaseModel):
            raw_output = raw_output.model_dump(mode="json")
        with retrieval():
            clean_dict = await gate(self._gateway, "post_tool_call", raw_output)
        if isinstance(clean_dict, str):
            clean_dict = {"result": clean_dict}
        result = self._manifest.output_schema.model_validate(clean_dict)

        # Emit tool_call event to observability sink (OBS-01)
        if self._obs is not None:
            try:
                self._obs.on_tool_call(
                    self._manifest,
                    validated_input.model_dump(mode="json"),
                    clean_dict,
                    _duration_ms,
                )
            except Exception:
                pass

        return result

    async def _execute_with_resilience(self, validated_input: BaseModel) -> Any:
        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(
                self._manifest.max_attempts if self._manifest.idempotent else 1
            ),
            wait=wait_exponential(
                multiplier=self._manifest.backoff_base,
                min=self._manifest.backoff_base,
                max=60,
            ),
            retry=retry_if_not_exception_type(CircuitBreakerError),
            reraise=True,
        ):
            with attempt:
                if self._breaker.opened:
                    raise CircuitBreakerError(self._breaker)
                with self._breaker:
                    return await self._tool_fn(validated_input)
