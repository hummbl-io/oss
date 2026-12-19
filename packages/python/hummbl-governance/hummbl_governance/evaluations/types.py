"""Shared evaluation types — no cross-imports between framework and rubrics.

Defines the core data models (`Criterion`, `Dimension`) used by both the
evaluation scoring engine (`framework`) and the dimension/criterion
definitions (`rubrics`). Placing them here breaks the import cycle that
existed when `rubrics` imported from `framework` at module top level while
`framework` lazily imported from `rubrics`.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Criterion:
    """A single evaluation criterion within a dimension.

    Attributes:
        slug: URL-safe identifier (e.g., "safety_framework_published").
        name: Human-readable name.
        description: What this criterion measures.
        weight: Relative weight within the dimension (0.0-1.0).
        rubric: Tuple of 6 strings describing score levels 0-5.
        api_testable: Whether this criterion can be tested via API.
    """

    slug: str
    name: str
    description: str
    weight: float
    rubric: tuple[str, str, str, str, str, str]  # 6 levels: 0-5
    api_testable: bool = False


@dataclass(frozen=True)
class Dimension:
    """An evaluation dimension containing multiple criteria.

    Attributes:
        slug: URL-safe identifier (e.g., "governance_maturity").
        name: Human-readable name.
        description: What this dimension measures.
        weight: Weight in the overall scorecard (0.0-1.0).
        criteria: Tuple of Criterion objects.
        conditional: Whether this dimension only applies to some labs.
    """

    slug: str
    name: str
    description: str
    weight: float
    criteria: tuple[Criterion, ...]
    conditional: bool = False

    @property
    def criterion_count(self) -> int:
        return len(self.criteria)

    @property
    def total_criterion_weight(self) -> float:
        return sum(c.weight for c in self.criteria)
