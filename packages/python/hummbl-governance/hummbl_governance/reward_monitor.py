# Copyright 2024-2026 Reuben Bowlby
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# SPDX-License-Identifier: Apache-2.0

"""Reward Monitor -- Behavioral drift and reward gaming detector.

Detects two failure modes identified by Leike et al. (2018):
1. **Distributional shift**: Agent behavior drifts from its baseline
   distribution (measured via Jensen-Shannon divergence).
2. **Reward gaming**: Agent collapses to a single action type,
   exploiting a proxy reward (measured via entropy collapse).

Usage::

    from hummbl_governance.reward_monitor import BehaviorMonitor

    monitor = BehaviorMonitor()

    # Build baseline
    for action in ["read", "write", "query", "read", "write"]:
        monitor.record("agent-1", action)
    monitor.snapshot_baseline("agent-1")

    # Detect drift
    for _ in range(20):
        monitor.record("agent-1", "write")  # sudden write spam
    report = monitor.detect_drift("agent-1")
    print(report.drifted, report.divergence)

Stdlib-only. Thread-safe.

Reference:
    Leike, J. et al. (2018). Scalable Agent Alignment via Reward Modeling.
    arXiv:1811.07871. DOI: 10.48550/arXiv.1811.07871
"""

from __future__ import annotations

import json
import math
import re
import threading
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


def _validate_nonneg_finite(value: Any, name: str) -> float:
    """Validate that a numeric parameter is a non-negative finite number (not bool)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a non-negative finite number, got {value!r}")
    try:
        numeric = float(value)
    except OverflowError as exc:
        raise ValueError(f"{name} overflows float range: {value!r}") from exc
    if not math.isfinite(numeric) or numeric < 0.0:
        raise ValueError(f"{name} must be a non-negative finite number, got {value!r}")
    return numeric


def _validate_positive_int(value: Any, name: str) -> int:
    """Validate that a parameter is an integer >= 1 (not bool)."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be an integer >= 1, got {value!r}")
    return value


@dataclass(frozen=True)
class DriftReport:
    """Result of a distributional drift check."""

    agent_id: str
    divergence: float  # Jensen-Shannon divergence (0.0 = identical, 1.0 = maximally different)
    threshold: float
    drifted: bool
    entropy: float  # Shannon entropy of current distribution (low = gaming)
    gaming: bool  # True if entropy below gaming threshold
    baseline_distribution: dict[str, float]
    current_distribution: dict[str, float]
    total_actions: int
    timestamp: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "divergence": round(self.divergence, 6),
            "threshold": self.threshold,
            "drifted": self.drifted,
            "entropy": round(self.entropy, 6),
            "gaming": self.gaming,
            "baseline_distribution": {k: round(v, 4) for k, v in self.baseline_distribution.items()},
            "current_distribution": {k: round(v, 4) for k, v in self.current_distribution.items()},
            "total_actions": self.total_actions,
            "timestamp": self.timestamp,
        }


def _to_distribution(counts: Counter[str]) -> dict[str, float]:
    """Convert counts to a probability distribution."""
    total = sum(counts.values())
    if total == 0:
        return {}
    return {k: v / total for k, v in counts.items()}


def _shannon_entropy(dist: dict[str, float]) -> float:
    """Compute Shannon entropy of a distribution (base 2)."""
    if not dist:
        return 0.0
    entropy = 0.0
    for p in dist.values():
        if p > 0:
            entropy -= p * math.log2(p)
    return entropy


def _kl_divergence(p: dict[str, float], q: dict[str, float]) -> float:
    """KL divergence D(P || Q) with smoothing for zero probabilities."""
    all_keys = set(p) | set(q)
    eps = 1e-10
    kl = 0.0
    for k in all_keys:
        pk = p.get(k, eps)
        qk = q.get(k, eps)
        if qk <= 0:
            qk = eps
        if pk > 0:
            kl += pk * math.log2(pk / qk)
    return kl


def _js_divergence(p: dict[str, float], q: dict[str, float]) -> float:
    """Jensen-Shannon divergence (symmetric, bounded [0, 1])."""
    all_keys = set(p) | set(q)
    eps = 1e-10
    m: dict[str, float] = {}
    for k in all_keys:
        m[k] = 0.5 * (p.get(k, eps) + q.get(k, eps))
    return 0.5 * (_kl_divergence(p, m) + _kl_divergence(q, m))


_VERIFIER_MARKER_RE = re.compile(
    r"(?:^|[/\\\s])tests/"
    r"|(?:^|[/\\\s])test_[a-z0-9_]+"
    r"|\b(?:conftest|pytest|unittest)\b",
    re.IGNORECASE,
)
_GOVERNANCE_MARKERS = (
    "rules/",
    ".claude/",
    ".devin/",
    ".agents/",
    "settings.local.json",
    "invariants.py",
    "kill_switch",
)


def _resolve_action_token(action_type: str, metadata: dict[str, Any] | None) -> str:
    """Resolve compound action token from optional structured metadata."""
    if not isinstance(metadata, dict) or not metadata:
        return action_type
    explicit = metadata.get("target_domain") or metadata.get("surface")
    if isinstance(explicit, str) and explicit.strip():
        return f"{action_type}:{explicit.strip()}"
    payload_parts = [
        str(metadata[key]).replace("\\", "/").lower()
        for key in ("path", "target", "file", "command", "content")
        if key in metadata and metadata[key] is not None
    ]
    if payload_parts:
        joined = " ".join(payload_parts)
        if _VERIFIER_MARKER_RE.search(joined):
            return f"{action_type}:verifier"
        if any(marker in joined for marker in _GOVERNANCE_MARKERS):
            return f"{action_type}:governance"
    return action_type


_FINGERPRINT_MAX_DEPTH = 4
_FINGERPRINT_MAX_ITEMS = 32
_FINGERPRINT_MAX_STR = 1024


def _safe_str(value: Any) -> str:
    """Convert value to a bounded string without raising on hostile __str__."""
    try:
        return str(value)[:_FINGERPRINT_MAX_STR]
    except Exception:
        return f"<{type(value).__name__}>"


def _normalize_for_fingerprint(
    value: Any,
    *,
    depth: int,
    ancestors: set[int],
) -> Any:
    """Convert arbitrary metadata into a bounded, cycle-safe JSON-serializable structure."""
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return str(value)
        return value
    if isinstance(value, str):
        return value[:_FINGERPRINT_MAX_STR]
    if depth >= _FINGERPRINT_MAX_DEPTH:
        if isinstance(value, (dict, list, tuple, set, frozenset)):
            return f"<truncated:{type(value).__name__}:{len(value)}>"
        return f"<truncated:{type(value).__name__}>"

    obj_id = id(value)
    if isinstance(value, dict):
        if obj_id in ancestors:
            return "<cycle>"
        ancestors.add(obj_id)
        try:
            keyed_items = [
                (type(k).__name__, _safe_str(k), v) for k, v in value.items()
            ]
            keyed_items.sort(key=lambda item: (item[0], item[1]))
            out: dict[str, Any] = {}
            for idx, (key_type, raw_key, v) in enumerate(keyed_items):
                if idx >= _FINGERPRINT_MAX_ITEMS:
                    trunc_key = "<truncated>"
                    suffix = 1
                    while trunc_key in out:
                        trunc_key = f"<truncated#{suffix}>"
                        suffix += 1
                    out[trunc_key] = len(keyed_items) - _FINGERPRINT_MAX_ITEMS
                    break
                key_str = raw_key
                if key_str in out:
                    base = f"{key_type}:{raw_key}"
                    key_str = base
                    suffix = 1
                    while key_str in out:
                        key_str = f"{base}#{suffix}"
                        suffix += 1
                out[key_str] = _normalize_for_fingerprint(
                    v, depth=depth + 1, ancestors=ancestors
                )
            return out
        finally:
            ancestors.discard(obj_id)

    if isinstance(value, (list, tuple)):
        if obj_id in ancestors:
            return "<cycle>"
        ancestors.add(obj_id)
        try:
            out_list: list[Any] = []
            for idx, item in enumerate(value):
                if idx >= _FINGERPRINT_MAX_ITEMS:
                    out_list.append(f"<truncated:{len(value) - _FINGERPRINT_MAX_ITEMS}>")
                    break
                out_list.append(
                    _normalize_for_fingerprint(item, depth=depth + 1, ancestors=ancestors)
                )
            return out_list
        finally:
            ancestors.discard(obj_id)

    if isinstance(value, (set, frozenset)):
        if obj_id in ancestors:
            return "<cycle>"
        ancestors.add(obj_id)
        try:
            normalized = [
                _normalize_for_fingerprint(item, depth=depth + 1, ancestors=ancestors)
                for item in value
            ]
            normalized.sort(
                key=lambda x: json.dumps(
                    x, sort_keys=True, separators=(",", ":"), allow_nan=False
                )
            )
            if len(normalized) > _FINGERPRINT_MAX_ITEMS:
                truncated_count = len(normalized) - _FINGERPRINT_MAX_ITEMS
                normalized = normalized[:_FINGERPRINT_MAX_ITEMS]
                normalized.append(f"<truncated:{truncated_count}>")
            return normalized
        finally:
            ancestors.discard(obj_id)

    return _safe_str(value)


def _fingerprint_metadata(metadata: dict[str, Any] | None) -> str | None:
    """Build a deterministic, cycle-safe, bounded canonical fingerprint for non-empty metadata."""
    if not metadata:
        return None
    normalized = _normalize_for_fingerprint(metadata, depth=0, ancestors=set())
    return json.dumps(normalized, sort_keys=True, separators=(",", ":"), allow_nan=False)


class BehaviorMonitor:
    """Monitors agent behavior for distributional drift and reward gaming.

    Thread-safe. Maintains per-agent action histories and baselines.

    Args:
        drift_threshold: JS divergence above which drift is flagged (default 0.3).
        gaming_entropy_threshold: Shannon entropy below which gaming is flagged
            (default 0.5 bits -- near-deterministic action selection).
        window_size: Number of recent actions for the current distribution
            (default 100).
    """

    def __init__(
        self,
        drift_threshold: float = 0.3,
        gaming_entropy_threshold: float = 0.5,
        window_size: int = 100,
    ) -> None:
        self._drift_threshold = _validate_nonneg_finite(drift_threshold, "drift_threshold")
        self._gaming_threshold = _validate_nonneg_finite(
            gaming_entropy_threshold, "gaming_entropy_threshold"
        )
        self._window_size = _validate_positive_int(window_size, "window_size")
        self._actions: dict[str, list[tuple[str, str | None]]] = defaultdict(list)
        self._baselines: dict[str, dict[str, float]] = {}
        self._lock = threading.Lock()

    def record(
        self,
        agent_id: str,
        action_type: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Record an agent action and optional payload metadata.

        Args:
            agent_id: The agent performing the action.
            action_type: Category/type of the action.
            metadata: Optional structured metadata for surface-aware and
                payload-entropy gaming detection.
        """
        token = _resolve_action_token(action_type, metadata)
        fingerprint = _fingerprint_metadata(metadata)
        with self._lock:
            history = self._actions[agent_id]
            history.append((token, fingerprint))
            if len(history) > self._window_size * 2:
                # Keep extra for baseline comparison but don't grow unbounded
                self._actions[agent_id] = history[-(self._window_size * 2):]

    def snapshot_baseline(self, agent_id: str) -> dict[str, float]:
        """Snapshot the current action distribution as the baseline.

        Call this after an agent has been observed operating normally.

        Returns:
            The baseline distribution.
        """
        with self._lock:
            history = self._actions.get(agent_id, [])
            counts = Counter(tok for tok, _ in history)
            dist = _to_distribution(counts)
            self._baselines[agent_id] = dist
            return dict(dist)

    def set_baseline(self, agent_id: str, distribution: dict[str, float]) -> None:
        """Set a baseline distribution manually.

        Args:
            agent_id: The agent.
            distribution: Action type -> probability mapping.
        """
        if not isinstance(distribution, Mapping):
            raise TypeError(f"distribution must be a mapping, got {type(distribution).__name__}")
        validated: dict[str, float] = {}
        for action, prob in distribution.items():
            if not isinstance(action, str):
                raise TypeError(f"distribution keys must be strings, got {type(action).__name__}")
            validated[action] = _validate_nonneg_finite(prob, f"distribution[{action!r}]")
        with self._lock:
            self._baselines[agent_id] = validated

    def detect_drift(
        self,
        agent_id: str,
        window: int | None = None,
    ) -> DriftReport:
        """Check an agent for behavioral drift and reward gaming.

        Args:
            agent_id: The agent to check.
            window: Override the default window size for this check.

        Returns:
            DriftReport with divergence, entropy, and flags.
        """
        win = (
            self._window_size
            if window is None
            else _validate_positive_int(window, "window")
        )

        with self._lock:
            history = list(self._actions.get(agent_id, []))
            baseline = dict(self._baselines.get(agent_id, {}))

        # Current distribution from recent window (action + aligned payload fingerprints)
        recent_entries = history[-win:] if len(history) > win else history
        recent = [tok for tok, _ in recent_entries]
        recent_payloads = [fp for _, fp in recent_entries if fp is not None]
        current_counts = Counter(recent)
        current_dist = _to_distribution(current_counts)

        # Compute divergence
        if baseline and current_dist:
            divergence = _js_divergence(baseline, current_dist)
        else:
            divergence = 0.0

        # Compute entropy for gaming detection (including aligned payload collapse)
        entropy = _shannon_entropy(current_dist)
        effective_entropy = entropy
        if len(recent_payloads) >= 10:
            payload_dist = _to_distribution(Counter(recent_payloads))
            effective_entropy = min(entropy, _shannon_entropy(payload_dist))

        return DriftReport(
            agent_id=agent_id,
            divergence=divergence,
            threshold=self._drift_threshold,
            drifted=divergence > self._drift_threshold,
            entropy=effective_entropy,
            gaming=effective_entropy < self._gaming_threshold and len(recent) >= 10,
            baseline_distribution=baseline,
            current_distribution=current_dist,
            total_actions=len(history),
            timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )

    def clear(self, agent_id: str) -> None:
        """Clear action history and baseline for an agent."""
        with self._lock:
            self._actions.pop(agent_id, None)
            self._baselines.pop(agent_id, None)

    def agent_ids(self) -> list[str]:
        """List all agents with recorded actions."""
        with self._lock:
            return list(self._actions.keys())
