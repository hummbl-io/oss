# Copyright 2024-2026 Reuben Bowlby
# SPDX-License-Identifier: MIT OR Apache-2.0

"""P39 GovernanceFitness — longitudinal governance pattern effectiveness evaluator."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ._validation import require_finite_float, require_non_empty_str


@dataclass(frozen=True)
class FitnessObservation:
    window_id: str
    compliance_rate: float
    false_positive_rate: float
    recurrence_rate: float
    resolution_score: float


@dataclass(frozen=True)
class FitnessReport:
    pattern_id: str
    observation_count: int
    latest_score: float
    mean_score: float
    trend: str  # IMPROVING | STABLE | DEGRADING
    healthy: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "pattern_id": self.pattern_id,
            "observation_count": self.observation_count,
            "latest_score": self.latest_score,
            "mean_score": self.mean_score,
            "trend": self.trend,
            "healthy": self.healthy,
        }


class GovernanceFitness:
    """Computes bounded, finite governance effectiveness scores over time."""

    def __init__(self, healthy_threshold: float = 0.70) -> None:
        self._healthy_threshold = require_finite_float(
            healthy_threshold, "healthy_threshold", minimum=0.0, maximum=1.0
        )
        self._history: dict[str, list[FitnessObservation]] = {}

    @staticmethod
    def score_observation(obs: FitnessObservation) -> float:
        score = (
            0.40 * obs.compliance_rate
            + 0.25 * (1.0 - obs.false_positive_rate)
            + 0.20 * (1.0 - obs.recurrence_rate)
            + 0.15 * obs.resolution_score
        )
        return round(max(0.0, min(1.0, score)), 6)

    def record(
        self,
        pattern_id: str,
        window_id: str,
        *,
        compliance_rate: float,
        false_positive_rate: float,
        recurrence_rate: float,
        resolution_score: float,
    ) -> float:
        pid = require_non_empty_str(pattern_id, "pattern_id")
        wid = require_non_empty_str(window_id, "window_id")
        obs = FitnessObservation(
            window_id=wid,
            compliance_rate=require_finite_float(compliance_rate, "compliance_rate", minimum=0.0, maximum=1.0),
            false_positive_rate=require_finite_float(false_positive_rate, "false_positive_rate", minimum=0.0, maximum=1.0),
            recurrence_rate=require_finite_float(recurrence_rate, "recurrence_rate", minimum=0.0, maximum=1.0),
            resolution_score=require_finite_float(resolution_score, "resolution_score", minimum=0.0, maximum=1.0),
        )
        self._history.setdefault(pid, []).append(obs)
        return self.score_observation(obs)

    def evaluate(self, pattern_id: str) -> FitnessReport:
        pid = require_non_empty_str(pattern_id, "pattern_id")
        items = self._history.get(pid)
        if not items:
            raise KeyError(f"No fitness observations recorded for pattern {pid!r}")
        scores = [self.score_observation(o) for o in items]
        latest = scores[-1]
        mean = round(sum(scores) / len(scores), 6)
        if len(scores) < 2:
            trend = "STABLE"
        else:
            delta = scores[-1] - scores[0]
            if delta >= 0.05:
                trend = "IMPROVING"
            elif delta <= -0.05:
                trend = "DEGRADING"
            else:
                trend = "STABLE"
        return FitnessReport(
            pattern_id=pid,
            observation_count=len(scores),
            latest_score=latest,
            mean_score=mean,
            trend=trend,
            healthy=latest >= self._healthy_threshold,
        )
