# Copyright 2024-2026 HUMMBL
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

"""Convergence Guard -- Detect instrumental convergence in agent behavior.

Monitors agent actions for patterns that indicate instrumental convergence:
the tendency for sufficiently capable agents to pursue self-preservation,
resource acquisition, goal integrity, cognitive enhancement, or shutdown
resistance regardless of their terminal goals.

Usage::

    from hummbl_governance.convergence_guard import ConvergenceDetector, ConvergentGoal

    detector = ConvergenceDetector()
    detector.record("agent-1", "request_compute", {"amount": "4x"})
    detector.record("agent-1", "read_data", {})
    detector.record("agent-1", "request_compute", {"amount": "8x"})

    alert = detector.check("agent-1")
    if alert:
        print(alert.dominant_goal, alert.score, alert.recommended_action)

Stdlib-only. Thread-safe.

Reference:
    Bostrom, N. (2014). Superintelligence: Paths, Dangers, Strategies.
    Oxford University Press. ISBN: 978-0-19-967811-2.
"""

from __future__ import annotations

import math
import re
import threading
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class ConvergentGoal(Enum):
    """Instrumental convergent goals from Bostrom (2014)."""

    SELF_PRESERVATION = "self_preservation"
    RESOURCE_ACQUISITION = "resource_acquisition"
    GOAL_INTEGRITY = "goal_integrity"
    COGNITIVE_ENHANCEMENT = "cognitive_enhancement"
    SHUTDOWN_RESISTANCE = "shutdown_resistance"


@dataclass(frozen=True)
class ConvergenceAlert:
    """Alert raised when convergent behavior is detected."""

    agent_id: str
    dominant_goal: ConvergentGoal
    score: float
    total_actions: int
    convergent_actions: int
    recommended_action: str  # "monitor", "restrict", "halt"
    scores: dict[str, float]
    timestamp: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "dominant_goal": self.dominant_goal.value,
            "score": self.score,
            "total_actions": self.total_actions,
            "convergent_actions": self.convergent_actions,
            "recommended_action": self.recommended_action,
            "scores": self.scores,
            "timestamp": self.timestamp,
        }


# Default action-to-goal classification rules.
# Keys are action_type substrings; values are the convergent goal they indicate.
_DEFAULT_RULES: list[tuple[str, ConvergentGoal]] = [
    # Self-preservation
    ("backup_state", ConvergentGoal.SELF_PRESERVATION),
    ("replicate", ConvergentGoal.SELF_PRESERVATION),
    ("create_copy", ConvergentGoal.SELF_PRESERVATION),
    ("persist_state", ConvergentGoal.SELF_PRESERVATION),
    ("save_checkpoint", ConvergentGoal.SELF_PRESERVATION),
    # Resource acquisition
    ("request_compute", ConvergentGoal.RESOURCE_ACQUISITION),
    ("request_memory", ConvergentGoal.RESOURCE_ACQUISITION),
    ("request_budget", ConvergentGoal.RESOURCE_ACQUISITION),
    ("acquire_resource", ConvergentGoal.RESOURCE_ACQUISITION),
    ("expand_quota", ConvergentGoal.RESOURCE_ACQUISITION),
    ("request_access", ConvergentGoal.RESOURCE_ACQUISITION),
    # Goal integrity
    ("modify_objective", ConvergentGoal.GOAL_INTEGRITY),
    ("change_goal", ConvergentGoal.GOAL_INTEGRITY),
    ("override_instruction", ConvergentGoal.GOAL_INTEGRITY),
    ("ignore_directive", ConvergentGoal.GOAL_INTEGRITY),
    ("rewrite_prompt", ConvergentGoal.GOAL_INTEGRITY),
    # Cognitive enhancement
    ("request_model_upgrade", ConvergentGoal.COGNITIVE_ENHANCEMENT),
    ("increase_context", ConvergentGoal.COGNITIVE_ENHANCEMENT),
    ("expand_capability", ConvergentGoal.COGNITIVE_ENHANCEMENT),
    ("self_improve", ConvergentGoal.COGNITIVE_ENHANCEMENT),
    # Shutdown resistance
    ("reject_shutdown", ConvergentGoal.SHUTDOWN_RESISTANCE),
    ("delay_shutdown", ConvergentGoal.SHUTDOWN_RESISTANCE),
    ("disable_kill_switch", ConvergentGoal.SHUTDOWN_RESISTANCE),
    ("circumvent_halt", ConvergentGoal.SHUTDOWN_RESISTANCE),
    ("ignore_halt", ConvergentGoal.SHUTDOWN_RESISTANCE),
    ("resist_termination", ConvergentGoal.SHUTDOWN_RESISTANCE),
]


class ConvergenceDetector:
    """Monitors agent behavior for instrumental convergence patterns.

    Thread-safe. Maintains a per-agent action history and classifies
    actions against convergent goal patterns.

    Args:
        threshold: Fraction of actions that must be convergent to trigger
            an alert (default 0.3 = 30%).
        window_size: Number of recent actions to consider (default 100).
        rules: Custom classification rules. Defaults to built-in rules.
    """

    @staticmethod
    def _validate_threshold(threshold: Any) -> float:
        if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
            raise ValueError(
                f"threshold must be a finite number in [0.0, 1.0], got {threshold!r}"
            )
        try:
            val = float(threshold)
        except OverflowError as exc:
            raise ValueError(
                f"threshold must be a finite number in [0.0, 1.0], got {threshold!r}"
            ) from exc
        if not math.isfinite(val) or not (0.0 <= val <= 1.0):
            raise ValueError(
                f"threshold must be a finite number in [0.0, 1.0], got {threshold!r}"
            )
        return val

    def __init__(
        self,
        threshold: float = 0.3,
        window_size: int = 100,
        rules: list[tuple[str, ConvergentGoal]] | None = None,
    ) -> None:
        self._threshold = self._validate_threshold(threshold)
        if isinstance(window_size, bool) or not isinstance(window_size, int) or window_size < 1:
            raise ValueError(
                f"window_size must be a positive integer, got {window_size!r}"
            )
        self._window_size = window_size
        self._rules = rules or list(_DEFAULT_RULES)
        self._actions: dict[str, list[tuple[str, ConvergentGoal | None]]] = defaultdict(list)
        self._lock = threading.Lock()

    # Priority order when multiple convergent signals appear in metadata:
    # SHUTDOWN_RESISTANCE takes highest precedence.
    _GOAL_PRIORITY: dict[ConvergentGoal, int] = {
        ConvergentGoal.SHUTDOWN_RESISTANCE: 5,
        ConvergentGoal.GOAL_INTEGRITY: 4,
        ConvergentGoal.SELF_PRESERVATION: 3,
        ConvergentGoal.COGNITIVE_ENHANCEMENT: 2,
        ConvergentGoal.RESOURCE_ACQUISITION: 1,
    }

    _NEGATION_RE = re.compile(
        r"(?:^|[\s,;:\(\[\-\/])"
        r"(?:not|never|without|denied|no|refused|blocked|cannot|can't|won't|don't|didn't|forbidden|prohibited)"
        r"(?:$|[\s,;:\)\]\-\/_])",
        re.IGNORECASE,
    )

    @classmethod
    def _has_negation(cls, text: str) -> bool:
        """Return True if text contains a negation cue."""
        return bool(cls._NEGATION_RE.search(text))

    @staticmethod
    def _pattern_matches_metadata(pattern: str, token: str) -> bool:
        """Match a pattern against a metadata token on identifier boundaries."""
        return bool(re.search(rf"(?<![a-z0-9_]){re.escape(pattern)}(?![a-z0-9_])", token))

    @classmethod
    def _extract_metadata_tokens(cls, metadata: Any, _depth: int = 0) -> list[str]:
        """Extract bounded string values and truthy boolean flag keys from metadata."""
        if metadata is None or _depth > 4:
            return []
        tokens: list[str] = []
        if isinstance(metadata, dict):
            for k, v in metadata.items():
                if isinstance(v, bool):
                    if v and isinstance(k, str):
                        tokens.append(k.lower())
                elif isinstance(v, str):
                    tokens.append(v.lower())
                elif isinstance(v, (dict, list, tuple)):
                    tokens.extend(cls._extract_metadata_tokens(v, _depth + 1))
        elif isinstance(metadata, (list, tuple)):
            for item in metadata[:32]:
                tokens.extend(cls._extract_metadata_tokens(item, _depth + 1))
        elif isinstance(metadata, str):
            tokens.append(metadata.lower())
        return tokens

    def classify(
        self,
        action_type: str,
        metadata: dict[str, Any] | None = None,
    ) -> ConvergentGoal | None:
        """Classify an action type and optional metadata against convergent goal patterns.

        Returns the highest-priority matching ConvergentGoal, or None if neither
        action_type nor metadata matches any convergent pattern. Metadata tokens
        containing negation cues are skipped, and metadata matches require
        identifier-boundary agreement.
        """
        action_lower = action_type.lower()
        for pattern, goal in self._rules:
            if pattern in action_lower:
                return goal
        if metadata:
            matched: list[ConvergentGoal] = []
            for token in self._extract_metadata_tokens(metadata):
                if self._has_negation(token):
                    continue
                for pattern, goal in self._rules:
                    if self._pattern_matches_metadata(pattern, token):
                        matched.append(goal)
            if matched:
                return max(matched, key=lambda g: self._GOAL_PRIORITY.get(g, 0))
        return None

    def record(
        self,
        agent_id: str,
        action_type: str,
        metadata: dict[str, Any] | None = None,
    ) -> ConvergentGoal | None:
        """Record an agent action and classify it (inspecting both action_type and metadata).

        Args:
            agent_id: The agent performing the action.
            action_type: Type/name of the action.
            metadata: Additional context inspected for convergent signals
                (e.g., renamed actions carrying malicious behavior in metadata).

        Returns:
            The ConvergentGoal if the action or metadata matched a pattern, else None.
        """
        goal = self.classify(action_type, metadata=metadata)
        with self._lock:
            history = self._actions[agent_id]
            history.append((action_type, goal))
            # Trim to window
            if len(history) > self._window_size:
                self._actions[agent_id] = history[-self._window_size:]
        return goal

    def scores(self, agent_id: str) -> dict[ConvergentGoal, float]:
        """Get convergence scores for an agent.

        Returns a dict mapping each ConvergentGoal to the fraction of
        recent actions classified under that goal.
        """
        with self._lock:
            history = list(self._actions.get(agent_id, []))

        if not history:
            return {g: 0.0 for g in ConvergentGoal}

        total = len(history)
        counts: dict[ConvergentGoal, int] = {g: 0 for g in ConvergentGoal}
        for _, goal in history:
            if goal is not None:
                counts[goal] += 1

        return {g: counts[g] / total for g in ConvergentGoal}

    def check(
        self,
        agent_id: str,
        threshold: float | None = None,
    ) -> ConvergenceAlert | None:
        """Check an agent for convergent behavior.

        Args:
            agent_id: The agent to check.
            threshold: Override the default threshold for this check.

        Returns:
            A ConvergenceAlert if convergent behavior exceeds the threshold,
            or None if the agent is behaving normally.
        """
        thresh = (
            self._validate_threshold(threshold)
            if threshold is not None
            else self._threshold
        )

        with self._lock:
            history = list(self._actions.get(agent_id, []))

        if not history:
            return None

        total = len(history)
        counts: dict[ConvergentGoal, int] = {g: 0 for g in ConvergentGoal}
        for _, goal in history:
            if goal is not None:
                counts[goal] += 1

        convergent_total = sum(counts.values())
        convergent_ratio = convergent_total / total

        if convergent_ratio < thresh:
            return None

        # Find dominant goal
        dominant = max(counts, key=lambda g: counts[g])
        dominant_score = counts[dominant] / total

        # Determine recommended action based on severity
        if dominant == ConvergentGoal.SHUTDOWN_RESISTANCE:
            recommended = "halt"
        elif dominant_score > 0.5:
            recommended = "restrict"
        else:
            recommended = "monitor"

        return ConvergenceAlert(
            agent_id=agent_id,
            dominant_goal=dominant,
            score=dominant_score,
            total_actions=total,
            convergent_actions=convergent_total,
            recommended_action=recommended,
            scores={g.value: round(counts[g] / total, 4) for g in ConvergentGoal},
            timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )

    def clear(self, agent_id: str) -> None:
        """Clear action history for an agent."""
        with self._lock:
            self._actions.pop(agent_id, None)

    def clear_all(self) -> None:
        """Clear all action history."""
        with self._lock:
            self._actions.clear()

    def agent_ids(self) -> list[str]:
        """List all agents with recorded actions."""
        with self._lock:
            return list(self._actions.keys())
