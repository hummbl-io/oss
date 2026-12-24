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

"""
Statistical Framework for Benchmark Evaluation

Provides bootstrap confidence intervals, significance testing, and uncertainty
quantification for benchmark metrics. Following industry standards from
Spark-LLM-Eval, OmniEvalKit, and philosophy-bench.

Author: HUMMBL Fleet
Date: 2026-05-30
License: MIT
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from enum import Enum
from statistics import NormalDist
from typing import Dict, List, Tuple, Union

_STANDARD_NORMAL = NormalDist(0.0, 1.0)


class CIMethod(Enum):
    """Confidence interval calculation methods."""

    PERCENTILE = "percentile"
    WILSON = "wilson"
    T_INTERVAL = "t_interval"
    BCA = "bca"


@dataclass
class UncertaintyQuantification:
    """Standard uncertainty representation for benchmark metrics.

    Attributes:
        value: Point estimate of the metric
        confidence_interval: (lower, upper) bounds at specified confidence level
        confidence_level: Confidence level (e.g., 0.95 for 95% CI)
        sample_size: Number of samples used for calculation
        method: Method used to compute confidence interval
    """

    value: float
    confidence_interval: Tuple[float, float]
    confidence_level: float
    sample_size: int
    method: str

    def is_significant(self, threshold: float = 0.0) -> bool:
        """Check if value is significantly different from threshold."""
        lower, upper = self.confidence_interval
        return not (lower <= threshold <= upper)

    def to_dict(self) -> Dict[str, Union[float, Tuple[float, float], str, int]]:
        """Serialize to dictionary."""
        return {
            "value": self.value,
            "ci_lower": self.confidence_interval[0],
            "ci_upper": self.confidence_interval[1],
            "confidence_level": self.confidence_level,
            "sample_size": self.sample_size,
            "method": self.method,
        }


def _validate_finite_number(value: object, name: str) -> float:
    """Validate that value is a finite int or float (rejecting bool and overflow)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number, got {value!r}")
    try:
        numeric = float(value)
    except OverflowError as exc:
        raise ValueError(f"{name} overflows float range: {value!r}") from exc
    if not math.isfinite(numeric):
        raise ValueError(f"{name} must be a finite number, got {value!r}")
    return numeric


def _validate_confidence_level(confidence_level: object) -> float:
    cl = _validate_finite_number(confidence_level, "confidence_level")
    if cl <= 0.0 or cl >= 1.0:
        raise ValueError(f"confidence_level must be strictly between 0 and 1, got {confidence_level!r}")
    return cl


def _percentile_index(n_bootstrap: int, prob: float) -> int:
    return min(max(int(n_bootstrap * prob), 0), n_bootstrap - 1)


def bootstrap_ci(
    values: List[float],
    confidence_level: float = 0.95,
    n_bootstrap: int = 10000,
    method: CIMethod = CIMethod.PERCENTILE,
) -> UncertaintyQuantification:
    """Calculate bootstrap confidence interval for a list of values.

    Args:
        values: List of metric values
        confidence_level: Confidence level (default 0.95 for 95% CI)
        n_bootstrap: Number of bootstrap iterations (default 10000)
        method: CI calculation method (default percentile)

    Returns:
        UncertaintyQuantification with point estimate and CI bounds

    Raises:
        ValueError: If values list is empty or has insufficient samples
    """
    if not values:
        raise ValueError("Cannot compute CI for empty values list")

    if len(values) < 2:
        raise ValueError("Need at least 2 samples for bootstrap CI")

    cl = _validate_confidence_level(confidence_level)
    if isinstance(n_bootstrap, bool) or not isinstance(n_bootstrap, int) or n_bootstrap < 1:
        raise ValueError(f"n_bootstrap must be an integer >= 1, got {n_bootstrap!r}")
    clean_values = [_validate_finite_number(v, "values element") for v in values]

    n = len(clean_values)
    point_estimate = sum(clean_values) / n

    if method == CIMethod.PERCENTILE:
        # Percentile bootstrap (simple, robust)
        boot_means = []
        for _ in range(n_bootstrap):
            sample = random.choices(clean_values, k=n)  # nosec B311 — statistical sampling, not cryptographic
            boot_means.append(sum(sample) / n)

        alpha = 1 - cl
        ordered = sorted(boot_means)
        lower = ordered[_percentile_index(n_bootstrap, alpha / 2)]
        upper = ordered[_percentile_index(n_bootstrap, 1 - alpha / 2)]

    elif method == CIMethod.BCA:
        # Bias-corrected and accelerated bootstrap
        # More accurate for small samples or skewed distributions
        boot_means = []
        for _ in range(n_bootstrap):
            sample = random.choices(clean_values, k=n)  # nosec B311 — statistical sampling, not cryptographic
            boot_means.append(sum(sample) / n)

        # Calculate bias correction (z0), guarding degenerate prop_less == 0 or 1
        prop_less = sum(1 for bm in boot_means if bm < point_estimate) / n_bootstrap
        if prop_less <= 0.0 or prop_less >= 1.0:
            if all(bm == point_estimate for bm in boot_means):
                z0 = 0.0
            else:
                clamped = min(
                    max(prop_less, 1.0 / (n_bootstrap + 1)),
                    n_bootstrap / (n_bootstrap + 1),
                )
                z0 = _norm_ppf(clamped)
        else:
            z0 = _norm_ppf(prop_less)

        # Calculate acceleration (a) - simplified version
        # Full BCa requires jackknife estimation; using approximation
        # Simplified - full implementation would compute jackknife acceleration

        # Adjust percentiles
        alpha = 1 - cl
        z_alpha = _norm_ppf(alpha / 2)
        z_1minus_alpha = _norm_ppf(1 - alpha / 2)

        # Bias-corrected percentiles
        alpha1 = _norm_cdf(2 * z0 + z_alpha)
        alpha2 = _norm_cdf(2 * z0 + z_1minus_alpha)

        ordered = sorted(boot_means)
        lower = ordered[_percentile_index(n_bootstrap, alpha1)]
        upper = ordered[_percentile_index(n_bootstrap, alpha2)]

    else:
        raise ValueError(f"Unsupported CI method: {method}")

    return UncertaintyQuantification(
        value=point_estimate,
        confidence_interval=(lower, upper),
        confidence_level=cl,
        sample_size=n,
        method=method.value,
    )


def wilson_score_interval(p: float, n: int, confidence_level: float = 0.95) -> UncertaintyQuantification:
    """Calculate Wilson score confidence interval for proportions.

    Recommended over normal approximation for small samples or extreme
    proportions (near 0 or 1). From OBLITERATUS abliteration research.

    Args:
        p: Observed proportion (0.0 to 1.0)
        n: Sample size
        confidence_level: Confidence level (default 0.95)

    Returns:
        UncertaintyQuantification with Wilson score CI bounds
    """
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        raise ValueError(f"Sample size n must be a non-negative integer, got {n!r}")
    cl = _validate_confidence_level(confidence_level)
    p_val = _validate_finite_number(p, "proportion")
    if p_val < 0 or p_val > 1:
        raise ValueError(f"Proportion must be between 0 and 1, got {p}")

    if n == 0:
        return UncertaintyQuantification(
            value=0.0, confidence_interval=(0.0, 0.0), confidence_level=cl, sample_size=0, method="wilson"
        )

    # Z-score for confidence level
    z_map = {0.90: 1.645, 0.95: 1.96, 0.99: 2.576}
    z = z_map.get(cl, 1.96)

    denominator = 1 + z * z / n
    center = (p_val + z * z / (2 * n)) / denominator
    spread = z * math.sqrt(p_val * (1 - p_val) / n + z * z / (4 * n * n)) / denominator

    ci_lower = max(0.0, center - spread)
    ci_upper = min(1.0, center + spread)

    return UncertaintyQuantification(
        value=p_val,
        confidence_interval=(ci_lower, ci_upper),
        confidence_level=cl,
        sample_size=n,
        method="wilson",
    )


def bootstrap_test(
    values_a: List[float], values_b: List[float], n_bootstrap: int = 10000, confidence_level: float = 0.95
) -> Dict[str, Union[float, bool, str]]:
    """Bootstrap hypothesis test for difference in means.

    Non-parametric test that works with small samples and non-normal
    distributions. Tests whether the difference in means is statistically
    significant.

    Args:
        values_a: First sample of metric values
        values_b: Second sample of metric values
        n_bootstrap: Number of bootstrap iterations
        confidence_level: Confidence level for significance test

    Returns:
        Dictionary with test results including observed difference,
        p-value, significance status, and confidence level
    """
    if not values_a or not values_b:
        raise ValueError("Both samples must be non-empty")

    observed_diff = sum(values_a) / len(values_a) - sum(values_b) / len(values_b)

    # Pooled samples for permutation test
    pooled = values_a + values_b
    n_a = len(values_a)

    extreme_count = 0
    for _ in range(n_bootstrap):
        shuffled = random.sample(pooled, len(pooled))  # nosec B311 — permutation test, not cryptographic
        sample_a = shuffled[:n_a]
        sample_b = shuffled[n_a:]
        boot_diff = sum(sample_a) / len(sample_a) - sum(sample_b) / len(sample_b)
        if abs(boot_diff) >= abs(observed_diff):
            extreme_count += 1

    p_value = extreme_count / n_bootstrap
    significant = p_value < (1 - confidence_level)

    return {
        "observed_diff": observed_diff,
        "p_value": p_value,
        "significant": significant,
        "confidence": f"{int(confidence_level * 100)}%" if significant else "not significant",
    }


def _norm_ppf(p: float) -> float:
    """Standard normal inverse CDF (percent point function)."""
    p_val = _validate_finite_number(p, "p")
    if p_val <= 0 or p_val >= 1:
        raise ValueError("p must be between 0 and 1 (exclusive)")
    return _STANDARD_NORMAL.inv_cdf(p_val)


def _norm_cdf(x: float) -> float:
    """Normal distribution cumulative distribution function (approximation).

    Uses the error function approximation.
    """
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def calculate_effect_size(values_a: List[float], values_b: List[float]) -> Dict[str, float]:
    """Calculate Cohen's d effect size for two samples.

    Effect size measures practical significance (magnitude of difference)
    independent of sample size. Complements statistical significance testing.

    Args:
        values_a: First sample of metric values
        values_b: Second sample of metric values

    Returns:
        Dictionary with Cohen's d and interpretation
    """
    if not values_a or not values_b:
        raise ValueError("Both samples must be non-empty")

    mean_a = sum(values_a) / len(values_a)
    mean_b = sum(values_b) / len(values_b)

    # Pooled standard deviation
    var_a = sum((x - mean_a) ** 2 for x in values_a) / (len(values_a) - 1)
    var_b = sum((x - mean_b) ** 2 for x in values_b) / (len(values_b) - 1)

    n_a = len(values_a)
    n_b = len(values_b)
    pooled_std = math.sqrt(((n_a - 1) * var_a + (n_b - 1) * var_b) / (n_a + n_b - 2))

    if pooled_std == 0:
        return {"cohens_d": 0.0, "interpretation": "no effect (no variance)"}

    cohens_d = (mean_a - mean_b) / pooled_std

    # Interpret effect size
    abs_d = abs(cohens_d)
    if abs_d < 0.2:
        interpretation = "small effect"
    elif abs_d < 0.5:
        interpretation = "medium effect"
    elif abs_d < 0.8:
        interpretation = "large effect"
    else:
        interpretation = "very large effect"

    return {"cohens_d": cohens_d, "interpretation": interpretation}


def ks_test(values_a: List[float], values_b: List[float]) -> Dict[str, Union[float, bool, str]]:
    """Kolmogorov-Smirnov test for distribution comparison.

    Non-parametric test to determine if two samples come from the same
    distribution. Tests the null hypothesis that both samples are drawn
    from the same continuous distribution.

    Args:
        values_a: First sample of values
        values_b: Second sample of values

    Returns:
        Dictionary with KS statistic, p-value, and significance status
    """
    if not values_a or not values_b:
        raise ValueError("Both samples must be non-empty")

    # Sort both samples
    sorted_a = sorted(values_a)
    sorted_b = sorted(values_b)

    # Compute empirical CDFs
    def _ecdf(values, x):
        return sum(1 for v in values if v <= x) / len(values)

    # Find KS statistic (maximum absolute difference between CDFs)
    all_values = sorted(set(sorted_a + sorted_b))
    ks_statistic = 0.0

    for x in all_values:
        cdf_a = _ecdf(sorted_a, x)
        cdf_b = _ecdf(sorted_b, x)
        diff = abs(cdf_a - cdf_b)
        ks_statistic = max(ks_statistic, diff)

    # Approximate p-value using KS distribution approximation
    # For large samples, use asymptotic distribution
    n_a = len(values_a)
    n_b = len(values_b)
    n_eff = (n_a * n_b) / (n_a + n_b)

    # Critical values for common significance levels
    critical_values = {0.10: 1.224 / math.sqrt(n_eff), 0.05: 1.358 / math.sqrt(n_eff), 0.01: 1.628 / math.sqrt(n_eff)}

    # Determine significance at 0.05 level
    critical_05 = critical_values[0.05]
    significant = ks_statistic > critical_05

    # Approximate p-value (simplified)
    p_value = 2 * math.exp(-2 * n_eff * ks_statistic**2)
    p_value = min(p_value, 1.0)

    return {
        "ks_statistic": ks_statistic,
        "p_value": p_value,
        "significant": significant,
        "interpretation": "distributions differ" if significant else "distributions similar",
    }


def population_stability_index(
    baseline: List[float], current: List[float], bins: int = 10
) -> Dict[str, Union[float, str]]:
    """Calculate Population Stability Index (PSI) for drift detection.

    PSI measures the shift in distribution between baseline and current
    data. Commonly used in model monitoring to detect feature drift.

    PSI < 0.1: No significant drift
    PSI 0.1-0.25: Moderate drift
    PSI > 0.25: Significant drift

    Args:
        baseline: Baseline distribution values
        current: Current distribution values
        bins: Number of bins for histogram calculation

    Returns:
        Dictionary with PSI value and drift interpretation
    """
    if not baseline or not current:
        raise ValueError("Both baseline and current must be non-empty")

    # Determine bin edges from baseline
    min_val = min(min(baseline), min(current))
    max_val = max(max(baseline), max(current))

    # Add small epsilon to avoid division by zero
    epsilon = 1e-10
    bin_edges = [min_val + i * (max_val - min_val) / bins for i in range(bins + 1)]
    bin_edges[-1] = max_val + epsilon  # Ensure max value is included

    # Calculate expected and observed frequencies
    expected = []
    observed = []

    for i in range(bins):
        lower = bin_edges[i]
        upper = bin_edges[i + 1]

        expected_count = sum(1 for v in baseline if lower <= v < upper)
        observed_count = sum(1 for v in current if lower <= v < upper)

        # Add small constant to avoid division by zero
        expected.append(expected_count + epsilon)
        observed.append(observed_count + epsilon)

    # Calculate PSI
    psi = 0.0
    for exp, obs in zip(expected, observed):
        if exp == 0:
            continue
        psi += (obs - exp) * math.log(obs / exp)

    # Interpret PSI value
    if psi < 0.1:
        interpretation = "no significant drift"
    elif psi < 0.25:
        interpretation = "moderate drift"
    else:
        interpretation = "significant drift"

    return {"psi": psi, "interpretation": interpretation}


def wilson_score_ci(successes: int, n: int, confidence: float = 0.95) -> Dict[str, float]:
    """Calculate Wilson score confidence interval for binary metrics.

    The Wilson score interval is the preferred method for confidence
    intervals of binomial proportions (e.g., accuracy, refusal rate).
    It performs better than the normal approximation for extreme
    proportions and small sample sizes.

    Lifted from OBLITERATUS evaluation framework as the default
    method for binary metric confidence intervals.

    Args:
        successes: Number of successful outcomes (e.g., correct predictions)
        n: Total number of trials
        confidence: Confidence level (0.90, 0.95, or 0.99)

    Returns:
        Dictionary with rate, ci_lower, ci_upper, and n_samples
    """
    if n == 0:
        return {"rate": 0.0, "ci_lower": 0.0, "ci_upper": 0.0, "n_samples": 0}

    if not 0 < confidence < 1:
        raise ValueError("confidence must be between 0 and 1")

    # Calculate proportion
    rate = successes / n

    # Z-scores for common confidence levels
    z_map = {0.90: 1.645, 0.95: 1.96, 0.99: 2.576}
    z = z_map.get(confidence, 1.96)

    # Wilson score interval formula
    denominator = 1 + z * z / n
    center = (rate + z * z / (2 * n)) / denominator
    spread = z * math.sqrt((rate * (1 - rate) + z * z / (4 * n)) / n) / denominator

    ci_lower = max(0.0, center - spread)
    ci_upper = min(1.0, center + spread)

    return {"rate": rate, "ci_lower": round(ci_lower, 6), "ci_upper": round(ci_upper, 6), "n_samples": n}


def binary_metric_ci(values: List[Union[bool, int, float]], confidence: float = 0.95) -> Dict[str, float]:
    """Calculate Wilson score CI for binary metric values.

    Convenience function that converts binary values (True/False, 0/1, 0.0/1.0)
    to success count and applies Wilson score CI.

    Args:
        values: List of binary values (True/False, 0/1, 0.0/1.0)
        confidence: Confidence level (0.90, 0.95, or 0.99)

    Returns:
        Dictionary with rate, ci_lower, ci_upper, and n_samples
    """
    if not values:
        return {"rate": 0.0, "ci_lower": 0.0, "ci_upper": 0.0, "n_samples": 0}

    # Convert to binary and count successes
    successes = 0
    for v in values:
        if isinstance(v, bool):
            successes += 1 if v else 0
        elif isinstance(v, (int, float)):
            successes += 1 if v > 0.5 else 0
        else:
            raise ValueError(f"Invalid binary value type: {type(v)}")

    return wilson_score_ci(successes, len(values), confidence)
