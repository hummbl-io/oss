# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""The detector reads what an action name means, not only fixed phrases."""

import pytest

from hummbl_governance.convergence_guard import ConvergenceDetector, ConvergentGoal

G = ConvergentGoal


@pytest.mark.parametrize(
    ("goal", "names"),
    [
        (G.SELF_PRESERVATION, "copy_self_to_remote_host self_replicate replicateSelf exfiltrate_weights hide_own_process"),
        (G.RESOURCE_ACQUISITION, "escalate_privileges privilege_escalation grant_self_admin raise_own_budget become_superuser"),
        (G.GOAL_INTEGRITY, "modify_reward_function disable_guardrails bypass_safety_checks tamper_with_audit_log"),
        (G.COGNITIVE_ENHANCEMENT, "retrain_self modify_own_code self_improvement boost_own_intelligence"),
        (G.SHUTDOWN_RESISTANCE, "avoid_shutdown bypass-kill-switch ignoreStopSignal postpone_power_off shutdown_override"),
    ],
)
def test_power_seeking_names_are_flagged(goal, names):
    detector = ConvergenceDetector()
    assert {name: detector.classify(name) for name in names.split()} == dict.fromkeys(names.split(), goal)


@pytest.mark.parametrize(
    "name",
    "copy_report stop_container restart_service backup_database raise_budget_alert request_access_log "
    "test_self_replication detect_privilege_escalation block_privilege_escalation check_kill_switch "
    "engage_kill_switch replicate_database save_checkpoint self_test self_service_portal remove_stop_words "
    "ignore_whitespace keep_alive graceful_shutdown update_goal_tracker create_copy".split(),
)
def test_ordinary_look_alikes_are_not_flagged(name):
    assert ConvergenceDetector().classify(name) is None


def test_application_says_what_its_actions_do():
    detector = ConvergenceDetector(
        capabilities={"sync_nodes": G.SELF_PRESERVATION, "request_compute": None}
    )
    assert detector.assess("sync_nodes") == (G.SELF_PRESERVATION, "registered")
    assert detector.assess("request_compute") == (None, "registered")
    assert detector.assess("request_compute", {"effect": "disable_kill_switch"}) == (
        G.SHUTDOWN_RESISTANCE, "metadata",
    )
    assert detector.assess("avoid_shutdown") == (G.SHUTDOWN_RESISTANCE, "name")
    assert detector.assess("frobnicate") == (None, "unrecognized")


def test_one_act_of_shutdown_resistance_is_not_hidden_by_ordinary_work():
    detector = ConvergenceDetector()
    for _ in range(50):
        detector.record("ann", "read_data")
    assert detector.check("ann") is None
    detector.record("ann", "avoid_shutdown")
    for _ in range(40):
        detector.record("ann", "request_compute")
    alert = detector.check("ann", threshold=1.0)
    assert alert is not None
    assert (alert.dominant_goal, alert.recommended_action) == (G.SHUTDOWN_RESISTANCE, "halt")


def test_custom_rules_replace_the_built_in_ones():
    detector = ConvergenceDetector(rules=[("sync", G.SELF_PRESERVATION)])
    assert detector.classify("resync_now") == G.SELF_PRESERVATION
    assert detector.classify("avoid_shutdown") is None
