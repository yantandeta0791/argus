"""
AnomalyDetector — EWMA + z-score statistical anomaly detection engine.

Provides per-agent sliding windows with time-based eviction, EWMA baseline
tracking, and graduated response levels (OK / WARN / ESCALATE / BLOCK).

Design:
- All state is in-process (deque + dict) — no external deps
- Uses stdlib statistics.stdev — no scipy/numpy required
- Per-agent windows are completely isolated — agent-A baseline never affects agent-B
- Window eviction uses time.monotonic() — not wall clock (monotonic is stable)

A hard cap can stop bursts before the statistical warmup completes.
"""

from __future__ import annotations

import statistics
import time
from collections import OrderedDict, deque
from dataclasses import dataclass
from enum import Enum
from threading import Lock
from typing import Any


class ResponseLevel(str, Enum):
    """Graduated response level returned by AnomalyDetector.record_and_check."""

    OK = "ok"
    WARN = "warn"
    ESCALATE = "escalate"
    BLOCK = "block"


@dataclass
class AnomalyConfig:
    """Configuration for the anomaly detection engine.

    Defaults are calibrated for typical agent tool-call frequency patterns.
    All thresholds are z-score multiples of the per-agent rolling stdev.
    """

    enabled: bool = True
    window_seconds: int = 60  # Sliding window duration in seconds
    min_observations: int = (
        10  # Warmup period — suppress detection until this many calls
    )
    warn_z: float = 2.0  # z-score >= warn_z  → WARN
    escalate_z: float = 3.0  # z-score >= escalate_z → ESCALATE
    block_z: float = 4.0
    max_calls_per_window: int | None = None
    max_callers: int = 1024
    spike_multiplier: float = 2.0
    min_rate_per_second: float = 6.0
    min_egress_chars: int = 1024


@dataclass
class AnomalyResult:
    """Result returned by AnomalyDetector.record_and_check.

    level:    The graduated response level for this observation.
    z_score:  Computed z-score. 0.0 during warmup or when stdev=0.
    baseline: Current EWMA baseline at observation time.
    observed: The value that was passed to record_and_check.
    """

    level: ResponseLevel
    z_score: float
    baseline: float
    observed: float


# Sentinel for "no EWMA computed yet"
_NO_EWMA = object()

# EWMA smoothing factor (industry standard for short-term trend tracking)
_ALPHA = 0.3


class AnomalyDetector:
    """Per-agent sliding-window anomaly detector using EWMA + z-score.

    All reads and updates are lock-protected. Workers have separate baselines.

    Usage:
        detector = AnomalyDetector(config=AnomalyConfig(), metric_type="frequency")
        result = detector.record_and_check(caller_id="agent-A", value=1.0, tool_name="search")
        if result.level == ResponseLevel.BLOCK:
            raise AnomalyBlockedError(...)
    """

    def __init__(self, config: AnomalyConfig, metric_type: str = "frequency") -> None:
        """
        config:       AnomalyConfig instance with detection thresholds.
        metric_type: "frequency" (calls/second) or "egress" (characters).
        """
        self._config = config
        self._metric_type = metric_type
        # Rate is caller-wide. Output sizes are comparable only within a tool.
        # Each entry: {"window": deque[float], "timestamps": deque[float],
        #               "ewma": float | _NO_EWMA, "tools": deque[(tool_name, timestamp)]}
        self._lock = Lock()
        self._state = OrderedDict()

    def _get_or_create_state(self, caller_id: str | tuple[str, str]) -> dict[str, Any]:
        """Return the per-agent state dict, creating it if not yet seen."""
        if caller_id not in self._state:
            if len(self._state) >= self._config.max_callers:
                self._state.popitem(last=False)
            capacity = max(
                1024,
                self._config.max_calls_per_window or 0,
                self._config.min_observations * 2,
            )
            self._state[caller_id] = {
                "window": deque(maxlen=capacity),
                "timestamps": deque(maxlen=capacity),
                "attempts": deque(maxlen=capacity),
                "recent": deque(maxlen=capacity),
                "ewma": _NO_EWMA,
                "tools": deque(maxlen=capacity),
            }
        self._state.move_to_end(caller_id)
        return self._state[caller_id]

    def _evict_old_entries(self, state: dict[str, Any], now: float) -> None:
        """Remove observations older than window_seconds from the front of the deques."""
        cutoff = now - self._config.window_seconds
        min_keep = (
            max(2, self._config.min_observations - 1)
            if self._metric_type == "egress"
            else 0
        )
        while (
            len(state["window"]) > min_keep
            and state["timestamps"]
            and state["timestamps"][0] <= cutoff
        ):
            state["timestamps"].popleft()
            state["window"].popleft()
            # Tools deque mirrors window deque length — evict in lockstep
            if state["tools"]:
                state["tools"].popleft()

    def record_and_check(
        self, caller_id: str, value: float | None, tool_name: str
    ) -> AnomalyResult:
        """None samples attempts within the trailing second. Explicit values are metric samples."""
        with self._lock:
            now = time.monotonic()
            volume = self._metric_type == "egress"
            state = self._get_or_create_state(
                (caller_id, tool_name) if volume else caller_id
            )
            self._evict_old_entries(state, now)
            timestamps = state["timestamps"]
            cfg = self._config
            sampled = value is None
            if sampled:
                attempts = state["attempts"]
                while attempts and attempts[0] <= now - cfg.window_seconds:
                    attempts.popleft()
                count = len(attempts) + 1
                if cfg.max_calls_per_window and count > cfg.max_calls_per_window:
                    return AnomalyResult(
                        ResponseLevel.BLOCK,
                        cfg.block_z,
                        float(cfg.max_calls_per_window),
                        float(count),
                    )
                attempts.append(now)
                # Attempts include rejected calls. Keep this window independent
                # of accepted samples, even after the baseline has expired.
                recent = state["recent"]
                while recent and recent[0] <= now - 1:
                    recent.popleft()
                recent.append(now)
                value = float(len(recent))
            window = state["window"]
            baseline = state["ewma"] if window else value
            z = 0.0
            if sampled:
                # Cold-start guard also bounds the rate after a long flood.
                z = max(0.0, (value - max(12, cfg.min_rate_per_second)) / 2)
            if len(window) >= max(2, cfg.min_observations - 1) and value > baseline:
                if sampled:
                    if value >= cfg.min_rate_per_second:
                        deviation = max(statistics.stdev(window), 2.0, 0.25 * baseline)
                        z = max(z, (value - baseline) / deviation)
                elif volume:
                    if value >= cfg.min_egress_chars:
                        deviation = max(
                            statistics.stdev(window), 4096.0, 0.25 * baseline
                        )
                        z = (value - baseline) / deviation
                else:
                    # Explicit metric samples retain their caller-defined units.
                    deviation = statistics.stdev(window)
                    if deviation:
                        z = (value - baseline) / deviation
                    elif value >= max(1, baseline * cfg.spike_multiplier):
                        z = cfg.block_z
            level = ResponseLevel.OK
            for threshold, response in (
                (cfg.block_z, ResponseLevel.BLOCK),
                (cfg.escalate_z, ResponseLevel.ESCALATE),
                (cfg.warn_z, ResponseLevel.WARN),
            ):
                if z >= threshold:
                    level = response
                    break
            if level == ResponseLevel.OK or (volume and level == ResponseLevel.WARN):
                # Learn gradual shifts without letting warnings dominate the
                # window. Escalations and blocked spikes never train it.
                sample = (
                    baseline + (value - baseline) / 2
                    if level == ResponseLevel.WARN
                    else value
                )
                timestamps.append(now)
                window.append(sample)
                state["tools"].append((tool_name, now))
                state["ewma"] = baseline + _ALPHA * (sample - baseline)
            return AnomalyResult(level, z, baseline, value)

    def get_recent_calls(self, caller_id: str, n: int = 5, *, tool_name: str = ""):
        key = (caller_id, tool_name) if self._metric_type == "egress" else caller_id
        with self._lock:
            return list(self._state.get(key, {}).get("tools", ()))[-n:]
