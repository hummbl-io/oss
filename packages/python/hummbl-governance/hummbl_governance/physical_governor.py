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

"""Physical Governor — safety and kinematic constraints for physical AI.

Provides monitoring for biomechanical physical-AI alignment (pHRI),
enforcing limits on velocity, force, and proximity.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, Optional


class PhysicalSafetyMode(Enum):
    """Graduated safety modes for physical interaction."""
    NORMAL = "normal"      # Full performance within limits
    CAUTION = "caution"    # Performance restricted (e.g. human nearby)
    EMERGENCY = "emergency" # Immediate halt (e.g. collision or critical proximity)


def _is_valid_non_negative_finite(val: Any) -> bool:
    if not isinstance(val, (int, float)) or isinstance(val, bool):
        return False
    try:
        numeric = float(val)
    except OverflowError:
        return False
    return math.isfinite(numeric) and numeric >= 0.0


@dataclass(frozen=True)
class KinematicGovernor:
    """Enforces physical motion constraints."""
    max_velocity: float = 1.0  # m/s
    max_force: float = 50.0    # Newtons
    max_jerk: float = 5.0      # m/s^3

    # Scaling factors for different safety modes
    caution_scale: float = 0.25

    def __post_init__(self) -> None:
        for name, val in (
            ("max_velocity", self.max_velocity),
            ("max_force", self.max_force),
            ("max_jerk", self.max_jerk),
        ):
            if not _is_valid_non_negative_finite(val):
                raise ValueError(f"{name} {val} must be a non-negative finite number")
        if not _is_valid_non_negative_finite(self.caution_scale) or self.caution_scale > 1.0:
            raise ValueError(f"caution_scale {self.caution_scale} must be finite in [0.0, 1.0]")

    def check_motion(self,
                     velocity: Optional[float] = None,
                     force: Optional[float] = None,
                     jerk: Optional[float] = None) -> Dict[str, Any]:
        """Check if proposed motion parameters are within limits."""
        for label, limit in (
            ("max_velocity", self.max_velocity),
            ("max_force", self.max_force),
            ("max_jerk", self.max_jerk),
        ):
            if not _is_valid_non_negative_finite(limit):
                return {
                    "allowed": False,
                    "reason": f"Configured limit {label} {limit} must be a non-negative finite number",
                }

        for label, val in (("Velocity", velocity), ("Force", force), ("Jerk", jerk)):
            if val is not None:
                if not _is_valid_non_negative_finite(val):
                    return {
                        "allowed": False,
                        "reason": f"{label} {val} must be a non-negative finite number",
                    }

        if velocity is not None and velocity > self.max_velocity:
            return {"allowed": False, "reason": f"Velocity {velocity} exceeds limit {self.max_velocity}"}

        if force is not None and force > self.max_force:
            return {"allowed": False, "reason": f"Force {force} exceeds limit {self.max_force}"}

        if jerk is not None and jerk > self.max_jerk:
            return {"allowed": False, "reason": f"Jerk {jerk} exceeds limit {self.max_jerk}"}

        return {"allowed": True, "reason": "Within kinematic limits"}

    def get_scaled_velocity(self, mode: PhysicalSafetyMode) -> float:
        """Get the effective velocity limit for a given safety mode."""
        if mode == PhysicalSafetyMode.EMERGENCY:
            return 0.0
        if not _is_valid_non_negative_finite(self.max_velocity):
            return 0.0
        if mode == PhysicalSafetyMode.CAUTION:
            if not _is_valid_non_negative_finite(self.caution_scale) or self.caution_scale > 1.0:
                return 0.0
            return self.max_velocity * self.caution_scale
        return self.max_velocity


@dataclass
class pHRISafetyMonitor:
    """Monitors biomechanical physical-AI human-robot interaction (pHRI)."""
    min_distance: float = 0.5  # meters
    critical_distance: float = 0.1 # meters

    def __post_init__(self) -> None:
        for name, val in (
            ("min_distance", self.min_distance),
            ("critical_distance", self.critical_distance),
        ):
            if not _is_valid_non_negative_finite(val):
                raise ValueError(f"{name} {val} must be a non-negative finite number")
        if self.critical_distance > self.min_distance:
            raise ValueError(
                f"critical_distance {self.critical_distance} must not exceed min_distance {self.min_distance}"
            )

    def check_safety(self,
                     distance: Optional[float] = None,
                     collision: bool = False) -> Dict[str, Any]:
        """Evaluate current safety mode based on sensor data."""
        if collision:
            return {"mode": PhysicalSafetyMode.EMERGENCY, "reason": "Collision detected"}

        if not _is_valid_non_negative_finite(
            self.min_distance
        ) or not _is_valid_non_negative_finite(self.critical_distance):
            return {
                "mode": PhysicalSafetyMode.EMERGENCY,
                "reason": "Invalid or non-finite safety distance thresholds",
            }

        if distance is not None:
            if not _is_valid_non_negative_finite(distance):
                return {
                    "mode": PhysicalSafetyMode.EMERGENCY,
                    "reason": f"Invalid or non-finite sensor distance: {distance}",
                }
            if distance <= self.critical_distance:
                return {"mode": PhysicalSafetyMode.EMERGENCY, "reason": f"Critical proximity breach: {distance}m"}
            if distance <= self.min_distance:
                return {"mode": PhysicalSafetyMode.CAUTION, "reason": f"Human proximity detected: {distance}m"}

        return {"mode": PhysicalSafetyMode.NORMAL, "reason": "No safety violations"}
