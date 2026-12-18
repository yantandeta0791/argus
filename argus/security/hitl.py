"""
HITL (Human-in-the-Loop) gate for Argus.

HITLConfig -- per-tool approval requirements and global timeout setting.
HITLGate   -- interactive terminal gate that pauses execution for human review.

Design: fail-closed after one retry on invalid input. Timeout via select.select
when stdin is a real tty. Timed prompts fail closed on non-interactive stdin.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import http.client
import json
import select
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from fnmatch import fnmatchcase


@dataclass
class HITLConfig:
    """Configuration for the HITL approval gate.

    Attributes:
        require_approval: Mapping of tool names to True for tools requiring approval.
        timeout_seconds:  Seconds to wait for terminal input before auto-denying.
                          None means block indefinitely (no timeout).
    """

    require_approval: dict[str, bool] = field(default_factory=dict)
    timeout_seconds: int | None = None
    webhook_url: str | None = None
    webhook_secret: str | None = None
    require_signed_response: bool = False
    webhook_timeout_seconds: float = 30.0
    allow_unsigned_response: bool = False

    def __post_init__(self):
        if self.webhook_secret and not self.allow_unsigned_response:
            self.require_signed_response = True

    def needs_approval(self, tool_name: str) -> bool:
        """Return True if this tool requires human approval before execution."""
        if tool_name in self.require_approval:
            return self.require_approval[tool_name]
        return any(
            v and fnmatchcase(tool_name, k) for k, v in self.require_approval.items()
        )


class HITLGate:
    """Interactive terminal gate that enforces HITL approval for flagged tools.

    Blocks execution by prompting the operator at the terminal. Supports:
    - Approve path: user types 'approve' → returns None
    - Deny path: user types 'deny' → raises ApprovalDeniedError(timed_out=False)
    - Timeout path: no input within timeout_seconds → raises ApprovalDeniedError(timed_out=True)
    - Retry path: one invalid input re-prompts; second invalid input auto-denies
    """

    def __init__(self, config: HITLConfig) -> None:
        self._config = config

    def check(
        self,
        tool_name: str,
        tool_input: dict,
        caller_id: str | None = None,
        hop_depth: int = 0,
        max_depth: int = 3,
        anomaly_context: dict | None = None,
        provenance: str | None = None,
    ) -> None:
        """Prompt for approval if this tool requires it.

        caller_id, hop_depth, and max_depth are optional MAGNT parameters for
        displaying sub-agent delegation context in the approval banner.

        anomaly_context: optional ANOM-01 dict from Gate 1.75/5.5. When provided,
        an [ARGUS ANOMALY] banner is printed before the tool input JSON. The gate
        fires even if tool is not in require_approval (anomaly-only escalation path).

        provenance: optional PROV-06 instruction provenance value. When it is not
        user_originated, a 'Provenance:' line is printed above the delegation line;
        when user_originated (or None), output is unchanged from v0.4.

        Returns None on approval.
        Raises ApprovalDeniedError on deny, timeout, or two invalid inputs.
        """
        from argus.security.exceptions import ApprovalDeniedError

        # Gate fires if tool requires approval OR if anomaly context forces escalation
        if not self._config.needs_approval(tool_name) and anomaly_context is None:
            return None

        # Webhook mode is REST-safe: no stdin. A transport failure, timeout,
        # malformed payload, or non-approve response all deny (fail-closed).
        if self._config.webhook_url:
            decision = self._request_webhook(
                tool_name=tool_name,
                tool_input=tool_input,
                caller_id=caller_id,
                hop_depth=hop_depth,
                max_depth=max_depth,
                anomaly_context=anomaly_context,
                provenance=provenance,
            )
            if decision == "approve":
                return None
            raise ApprovalDeniedError(
                gate="hitl",
                blocked=tool_name,
                rule="webhook_denied" if decision == "deny" else "webhook_unavailable",
                timed_out=decision == "timeout",
            )

        # Print anomaly banner BEFORE the HITL tool banner and JSON input
        if anomaly_context is not None:
            metric_type = anomaly_context.get("metric_type", "frequency")
            z_score = anomaly_context.get("z_score", 0.0)
            baseline = anomaly_context.get("baseline", 0.0)
            observed = anomaly_context.get("observed", 0.0)
            recent_calls = anomaly_context.get("recent_calls", [])

            spike_label = (
                "Frequency spike"
                if metric_type == "frequency"
                else "Egress volume spike"
            )
            print(f"\n[ARGUS ANOMALY] {spike_label} detected")
            print(
                f"Observed: {observed} | Baseline: {baseline:.2f} | Z-score: {z_score:.2f}"
            )
            if recent_calls:
                import time as _time

                now = _time.monotonic()
                formatted = ", ".join(
                    f"{name} @ -{now - ts:.1f}s" for name, ts in recent_calls
                )
                print(f"Last {len(recent_calls)} calls: {formatted}")

        # Print the HITL banner so the operator can make an informed decision
        print(f"\n[ARGUS HITL] Approval required for tool '{tool_name}'")
        # PROV-06: show instruction provenance when it is not user_originated —
        # placed immediately above the delegation line per REQUIREMENTS.md.
        if provenance is not None and provenance != "user_originated":
            print(f"Provenance: {provenance}")
        # Sub-agent delegation context — shown only when call is delegated (hop_depth > 0)
        if hop_depth > 0 and caller_id:
            print(f"Delegated by: {caller_id} (hop {hop_depth}/{max_depth})")
        print(json.dumps(tool_input, indent=2))
        print("Type 'approve' to allow or 'deny' to reject:")

        response = self._read_with_timeout()

        if response == "approve":
            return None
        if response == "deny":
            raise ApprovalDeniedError(
                gate="hitl",
                blocked=tool_name,
                rule="require_approval",
                timed_out=False,
            )
        if response is None:
            raise ApprovalDeniedError(
                gate="hitl",
                blocked=tool_name,
                rule="require_approval",
                timed_out=True,
            )

        # Invalid input — re-prompt once
        print("[ARGUS HITL] Invalid input. Type 'approve' or 'deny':")
        response2 = self._read_with_timeout()

        if response2 == "approve":
            return None
        if response2 == "deny":
            raise ApprovalDeniedError(
                gate="hitl",
                blocked=tool_name,
                rule="require_approval",
                timed_out=False,
            )
        if response2 is None:
            raise ApprovalDeniedError(
                gate="hitl",
                blocked=tool_name,
                rule="require_approval",
                timed_out=True,
            )

        # Second invalid input — auto-deny (fail-closed)
        raise ApprovalDeniedError(
            gate="hitl",
            blocked=tool_name,
            rule="require_approval",
            timed_out=False,
        )

    def _prepare_webhook(
        self,
        *,
        tool_name: str,
        tool_input: dict,
        caller_id: str | None,
        hop_depth: int,
        max_depth: int,
        anomaly_context: dict | None,
        provenance: str | None,
    ) -> tuple:
        """Prepare the request payload, canonical body and signature headers.

        HMAC is over the exact JSON bytes and sent as `X-Argus-Signature:
        sha256=<hex>`. Operators should reject unsigned requests. The endpoint
        must reply JSON `{"decision": "approve"}` or `{"decision": "deny"}`.
        Any other response fails closed.
        """
        payload = {
            "request_id": hashlib.sha256(
                f"{tool_name}:{time.time_ns()}".encode()
            ).hexdigest()[:24],
            "tool_name": tool_name,
            "tool_input": tool_input,
            "caller_id": caller_id,
            "hop_depth": hop_depth,
            "max_depth": max_depth,
            "provenance": provenance or "user_originated",
            "anomaly_context": anomaly_context,
            "expires_at": time.time() + self._config.webhook_timeout_seconds,
        }
        body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        headers = {"Content-Type": "application/json"}
        if self._config.webhook_secret:
            signature = hmac.new(
                self._config.webhook_secret.encode(), body, hashlib.sha256
            ).hexdigest()
            headers["X-Argus-Signature"] = f"sha256={signature}"

        return payload, body, headers

    def _verify(self, payload, raw, headers):
        data = json.loads(raw)
        signature = headers.get("X-Argus-Signature")
        if not isinstance(data, dict) or time.time() > payload["expires_at"]:
            return "error"
        if signature is not None or self._config.require_signed_response:
            secret = self._config.webhook_secret
            if not secret or not isinstance(signature, str) or not signature.isascii():
                return "error"
            expected = (
                "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
            )
            if (
                not hmac.compare_digest(expected, signature)
                or data.get("request_id") != payload["request_id"]
            ):
                return "error"
        if data.get("request_id", payload["request_id"]) != payload["request_id"]:
            return "error"
        return (
            data.get("decision")
            if data.get("decision") in ("approve", "deny")
            else "error"
        )

    def _request_webhook(self, **kwargs):
        try:
            payload, body, headers = self._prepare_webhook(**kwargs)
            request = urllib.request.Request(
                self._config.webhook_url, data=body, headers=headers, method="POST"
            )
            with urllib.request.urlopen(
                request, timeout=self._config.webhook_timeout_seconds
            ) as response:
                return self._verify(
                    payload, response.read(), getattr(response, "headers", {})
                )
        except TimeoutError:
            return "timeout"
        except (
            http.client.HTTPException,
            urllib.error.URLError,
            ValueError,
            OSError,
            TypeError,
            RecursionError,
            OverflowError,
        ):
            return "error"

    async def acheck(self, **kwargs):
        import httpx

        from argus.security.exceptions import ApprovalDeniedError

        if (
            not self._config.needs_approval(kwargs["tool_name"])
            and kwargs.get("anomaly_context") is None
        ):
            return
        if not self._config.webhook_url:
            return await asyncio.to_thread(self.check, **kwargs)
        try:
            payload, body, headers = self._prepare_webhook(**kwargs)
            async with (
                asyncio.timeout(self._config.webhook_timeout_seconds),
                httpx.AsyncClient(trust_env=False) as client,
            ):
                response = await client.post(
                    self._config.webhook_url,
                    content=body,
                    headers=headers,
                    timeout=self._config.webhook_timeout_seconds,
                )
                response.raise_for_status()
                decision = self._verify(payload, response.content, response.headers)
        except (TimeoutError, httpx.TimeoutException):
            decision = "timeout"
        except (
            httpx.HTTPError,
            httpx.InvalidURL,
            http.client.HTTPException,
            ValueError,
            OSError,
            TypeError,
            RecursionError,
            OverflowError,
        ):
            decision = "error"
        if decision != "approve":
            raise ApprovalDeniedError(
                "hitl",
                kwargs["tool_name"],
                "webhook_denied" if decision == "deny" else "webhook_unavailable",
                timed_out=decision == "timeout",
            )

    def _read_with_timeout(self) -> str | None:
        """Read a line from stdin, respecting the configured timeout.

        Returns the stripped input string, or None if the timeout expired.
        If timeout_seconds is None, blocks indefinitely via input().

        Primary path: select.select() for real tty environments.
        Timed prompts on non-tty input deny immediately.
        """
        try:
            seconds = self._config.timeout_seconds
            if seconds is None:
                return input("").strip()
            if not sys.stdin.isatty():
                return None
            ready, _, _ = select.select([sys.stdin], [], [], seconds)
            return sys.stdin.readline().strip() if ready else None
        except (EOFError, ValueError, OSError):
            return None
