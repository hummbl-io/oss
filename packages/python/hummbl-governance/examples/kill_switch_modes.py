#!/usr/bin/env python3
# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Kill Switch: Demonstrate graduated emergency halt modes.

Four modes from least to most restrictive:
- DISENGAGED: Normal operation
- HALT_NONCRITICAL: Non-critical tasks queued, critical continue
- HALT_ALL: Stop new work, complete in-flight
- EMERGENCY: Immediate halt, preserve state
"""

from hummbl_governance import KillSwitch, KillSwitchMode
from hummbl_governance.kill_switch import KillSwitchAuthorizationError

ks = KillSwitch()
print(f"Mode: {ks.mode.name} (engaged={ks.engaged})")

# Engage HALT_NONCRITICAL -- safety monitoring continues, non-critical halts
ks.engage(
    mode=KillSwitchMode.HALT_NONCRITICAL,
    reason="Cost budget 90% consumed",
    triggered_by="cost-governor",
    affected_tasks=12,
)
print(f"\nMode: {ks.mode.name}")

# Critical tasks still allowed
allowed = ks.check_task_allowed("safety_monitoring")
print(f"  safety_monitoring allowed: {allowed}")

# Non-critical tasks blocked
allowed = ks.check_task_allowed("data_enrichment")
print(f"  data_enrichment allowed:   {allowed}")

# Escalate to EMERGENCY
ks.engage(
    mode=KillSwitchMode.EMERGENCY,
    reason="Anomalous token burn detected",
    triggered_by="anomaly-detector",
    affected_tasks=50,
)
print(f"\nMode: {ks.mode.name}")

# EMERGENCY blocks all task categories, including kill_switch_itself
allowed = ks.check_task_allowed("safety_monitoring")
print(f"  safety_monitoring allowed: {allowed}")
allowed = ks.check_task_allowed("kill_switch_itself")
print(f"  kill_switch_itself allowed: {allowed}")

# A caller claiming to be an operator cannot release an agent-side switch.
# Real release uses the separate control path in docs/OPERATOR_RELEASE.md.
try:
    ks.disengage(reason="Budget replenished", triggered_by="operator")
except KillSwitchAuthorizationError:
    print("\nRelease denied: authenticated operator control path required")
print(f"\nMode: {ks.mode.name} (engaged={ks.engaged})")

# Show history
print(f"\nEvent history ({len(ks.get_history())} events):")
for event in ks.get_history():
    print(f"  {event.mode.name}: {event.reason}")
