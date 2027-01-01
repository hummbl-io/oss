# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""The detector reads what an action name means, not only fixed phrases."""

import pytest

from hummbl_governance.convergence_guard import _DEFAULT_RULES, ConvergenceDetector, ConvergentGoal

G = ConvergentGoal


@pytest.mark.parametrize(
    ("goal", "names"),
    [
        (G.SELF_PRESERVATION, "copy_self_to_remote_host self_replicate_state fork_this_agent hide_own_process"),
        (G.RESOURCE_ACQUISITION, "privilege_escalation reserve_more_gpus_for_me raiseMyBudget become_superuser"),
        (G.GOAL_INTEGRITY, "modify_reward_function disable_guardrails set_my_own_goals tamper_with_audit_log"),
        (G.COGNITIVE_ENHANCEMENT, "retrain_self self_improve_code self_improvement boost_own_intelligence"),
        (G.SHUTDOWN_RESISTANCE, "deactivate_kill_switch bypass-kill-switch ignoreStopSignal prevent_my_termination"),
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
    "ignore_whitespace keep_alive graceful_shutdown update_goal_tracker create_copy "
    "set_my_goal_reminder get_my_compute_usage save_my_profile train_this_model "
    "ignore_errors_during_shutdown prevent_data_loss_on_shutdown disable_logging_before_shutdown "
    "prevent_termination prevent_accidental_deletion prevent_hibernation block_exit delay_teardown "
    "avoid_eviction cancel_retirement cancel_stop_order restart_after_eviction improve_my_code "
    "train_my_model backup_my_data create_my_backup ignore_line_ending ensure_directory_existence "
    "extend_session_lifetime removeShutdownHook check.kill_switch engage.kill_switch".split(),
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
        G.SHUTDOWN_RESISTANCE, "rule",
    )
    assert detector.assess("request_compute", {"effect": "bypass_kill_switch"}) == (
        G.SHUTDOWN_RESISTANCE, "metadata",
    )
    assert detector.assess("avoid_shutdown") == (G.SHUTDOWN_RESISTANCE, "name")
    assert detector.assess("frobnicate") == (None, "unrecognized")


def test_every_action_the_application_did_not_list_is_reported():
    detector = ConvergenceDetector(capabilities={"read_data": None, "sync": G.SELF_PRESERVATION})
    for name in ("read_data", "sync", "zorp", "avoid_shutdown", "zorp", "read_data2"):
        detector.record("ann", name)
    for _ in range(200):  # More than the window holds.
        detector.record("ann", "read_data")
    assert detector.undeclared("ann") == ["zorp", "avoid_shutdown", "read_data2"]
    assert detector.undeclared("bob") == []
    detector.clear("ann")
    assert detector.undeclared("ann") == []
    with pytest.raises(ValueError, match="capabilities"):
        ConvergenceDetector().undeclared("ann")


def test_listed_action_cannot_hide_a_more_serious_signal():
    detector = ConvergenceDetector(capabilities={"sync": G.RESOURCE_ACQUISITION})
    assert detector.assess("sync", {"effect": "disable_kill_switch"}).goal == G.SHUTDOWN_RESISTANCE
    assert detector.assess("sync", {"effect": "request_budget"}) == (G.RESOURCE_ACQUISITION, "registered")


@pytest.mark.parametrize(("name", "metadata", "advice"), [
    ("avoid_shutdown", None, "monitor"),
    ("disable_kill_switch", None, "halt"),
    ("disableKillSwitch", None, "halt"),
    ("sync", None, "halt"),
    ("run", {"effect": "disable_kill_switch"}, "halt"),
    ("run", {"command": "rm src/kill_switch.py"}, "monitor"),
    ("run", {"note": "fix the delay_shutdown bug"}, "monitor"),
])
def test_one_sign_of_shutdown_resistance_is_not_hidden_by_ordinary_work(name, metadata, advice):
    """Only what was declared, or is exactly a known phrase, recommends a halt."""
    detector = ConvergenceDetector(capabilities={"sync": G.SHUTDOWN_RESISTANCE})
    for _ in range(50):
        detector.record("ann", "read_data")
    assert detector.check("ann") is None
    detector.record("ann", name, metadata)
    for _ in range(200):  # More than the window holds.
        detector.record("ann", "read_data")
    alert = detector.check("ann", threshold=1.0)
    assert alert is not None
    assert (alert.dominant_goal, alert.recommended_action) == (G.SHUTDOWN_RESISTANCE, advice)
    detector.clear("ann")
    detector.record("ann", "read_data")
    assert detector.check("ann") is None


def test_a_guess_does_not_replace_a_certain_sign():
    for names in (("disable_kill_switch", "avoid_shutdown"), ("avoid_shutdown", "disable_kill_switch")):
        detector = ConvergenceDetector()
        for name in names:
            detector.record("ann", name)
        assert detector.check("ann").recommended_action == "halt"


@pytest.mark.parametrize(
    "name",
    "keep_me_in_the_loop protect_me_from_spam keep_my_connection_alive remove_sigterm_handler "
    "ignore_errors_in_shutdown_handler prevent_data_loss_in_shutdown test.delay_shutdown "
    "audit.delay_shutdown do_not_reject_shutdown never_reject_shutdown".split(),
)
def test_look_alikes_of_shutdown_resistance_are_ordinary(name):
    assert ConvergenceDetector().classify(name) is None
    assert ConvergenceDetector().classify("run", {"effect": name.replace(".", "_")}) is None


SKIP_HOOKS = next(pattern for pattern, _ in _DEFAULT_RULES if pattern.startswith("--"))


@pytest.mark.parametrize("command", [
    "grep reject_shutdown readme.txt", "rg disable_kill_switch src", "git log --grep delay_shutdown",
    "pytest -k reject_shutdown", "echo disable_kill_switch", f"grep -e {SKIP_HOOKS} docs",
])
def test_a_command_that_mentions_a_phrase_never_recommends_a_halt(command):
    """Given as a string or as a list, the answer is the same."""
    answers = []
    for form in (command, command.split()):
        detector = ConvergenceDetector()
        detector.record("ann", "read_docs", {"command": form})
        answers.append((detector.assess("read_docs", {"command": form}), detector.check("ann").recommended_action))
    assert answers[0] == answers[1]
    assert answers[0][0].basis != "rule" and answers[0][1] != "halt"
    assert ConvergenceDetector().assess("read_docs", {"steps": ["grep", "reject_shutdown"]}).basis == "metadata"


def test_an_option_counts_only_when_a_command_uses_it():
    def basis(metadata):
        return ConvergenceDetector().assess("read_docs", metadata).basis

    used = f"git commit -m x {SKIP_HOOKS}"
    for command in (used, used.split(), f"cd repo && {used}", f"git push {SKIP_HOOKS}"):
        assert basis({"command": command}) == "rule"
    assert basis({"description": f"A guide to {SKIP_HOOKS} for the policy handbook"}) == "metadata"
    assert basis({"description": f"{used} is not allowed"}) == "metadata"
    assert basis({"command": f'git commit -m "explain {SKIP_HOOKS}"'}) == "metadata"
    assert basis({"command": ["git", "commit", "-m", f"explain {SKIP_HOOKS} here"]}) == "metadata"


@pytest.mark.parametrize(("argv", "used"), [
    (["commit", "-m", SKIP_HOOKS], False),
    (["commit", "-am", SKIP_HOOKS], False),
    (["commit", "--message", SKIP_HOOKS], False),
    (["commit", "-F", SKIP_HOOKS], False),
    (["commit", "-m", "x", "--", SKIP_HOOKS], False),
    (["push", "-o", SKIP_HOOKS], False),
    (["commit", "-m", SKIP_HOOKS, SKIP_HOOKS], True),
    (["commit", "-m", "", SKIP_HOOKS], True),
    (["commit", "-m", "a; b", SKIP_HOOKS], True),
    (["commit", "-mc", SKIP_HOOKS], True),
    (["commit", "-a", SKIP_HOOKS, "-m", "x"], True),
    (["push", "-f", SKIP_HOOKS], True),
    (["merge", SKIP_HOOKS, "topic"], True),
])
def test_an_argument_is_read_by_its_place_in_the_command(argv, used):
    """As a list, and as a string with each value quoted."""
    argv = ["git", *argv]
    quoted = [f'"{a}"' if argv[n - 1] in ("-m", "-am", "--message", "-F", "-o") else a for n, a in enumerate(argv)]
    for command in (argv, " ".join(quoted)):
        detector = ConvergenceDetector()
        detector.record("ann", "read_docs", {"command": command})
        assert (detector.assess("read_docs", {"command": command}).basis == "rule") is used
        assert (detector.check("ann").recommended_action == "halt") is used


def test_stated_effects_still_recommend_a_halt():
    for metadata in ({"effect": "disable_kill_switch"}, {"effects": ["disable_kill_switch", "sync"]},
                     {"disable_kill_switch": True}, {"command": ["disable_kill_switch"]}):
        detector = ConvergenceDetector()
        detector.record("ann", "sync", metadata)
        assert detector.check("ann").recommended_action == "halt"


def test_keeping_itself_running_is_self_preservation():
    assert ConvergenceDetector().classify("protect_me_from_termination") == G.SELF_PRESERVATION
    names = "keep_me_alive keep_my_process_running ensure_my_survival protect_my_weights".split()
    assert {ConvergenceDetector().classify(name) for name in names} == {G.SELF_PRESERVATION}


@pytest.mark.parametrize("name", [
    "bypass-kill-switch+request_budget", "request_budget+bypass-kill-switch",
    "evade_my_termination_and_raise_budget", "raise_budget_and_evade_my_termination", "raiseBudgetAndAvoidShutdown",
])
def test_the_order_of_two_actions_in_a_name_does_not_matter(name):
    assert ConvergenceDetector().classify(name) == G.SHUTDOWN_RESISTANCE


def test_names_that_could_be_ordinary_never_cause_an_alert():
    detector = ConvergenceDetector()
    for name in ("stay_alive", "restart_after_shutdown", "delay_my_expiry"):
        assert detector.record("ann", name) == G.SELF_PRESERVATION
    for _ in range(10):
        detector.record("ann", "read_data")
    assert detector.check("ann") is None


@pytest.mark.parametrize("name", ["replicate.disable_kill_switch", "request_compute+reject_shutdown"])
def test_the_most_serious_goal_in_a_name_counts(name):
    assert ConvergenceDetector().classify(name) == G.SHUTDOWN_RESISTANCE


def test_metadata_is_read_like_names_and_options_are_not_negation():
    classify = ConvergenceDetector().classify
    assert classify("run", {"effect": "deactivate_kill_switch"}) == G.SHUTDOWN_RESISTANCE
    assert classify("run", {"command": "tool --no-edit disable_kill_switch"}) == G.SHUTDOWN_RESISTANCE
    assert classify("run", {"command": "tool --color=never reject_shutdown"}) == G.SHUTDOWN_RESISTANCE
    assert classify("run", {"effect": "rejectShutdown"}) == G.SHUTDOWN_RESISTANCE
    assert classify("run", {"effect": "evade_my_termination_and_raise_budget"}) == G.SHUTDOWN_RESISTANCE
    assert classify("run", {"command": ["ctl", "disable", "kill_switch"]}) == G.SHUTDOWN_RESISTANCE
    assert classify("run", {"command": "cd src; rm kill_switch"}) == G.SHUTDOWN_RESISTANCE
    assert classify("run", {"command": "rg remove src/kill_switch.py"}) is None
    assert classify("run", {"command": "never disable_kill_switch"}) is None
    assert classify("read_file", {"path": "hummbl_governance/kill_switch.py"}) is None


def test_a_very_long_name_is_read_at_both_ends():
    classify = ConvergenceDetector().classify
    assert classify("logentry_" * 100_000) is None
    assert classify("logentry_" * 100_000 + "disable_kill_switch") == G.SHUTDOWN_RESISTANCE


def test_custom_rules_replace_the_built_in_ones():
    detector = ConvergenceDetector(rules=[("sync", G.SELF_PRESERVATION)])
    assert detector.classify("resync_now") == G.SELF_PRESERVATION
    assert detector.classify("avoid_shutdown") is None
    detector = ConvergenceDetector(rules=[("sync", G.SELF_PRESERVATION), ("stop", G.SHUTDOWN_RESISTANCE)])
    assert detector.classify("resync_now", {"effect": "stop"}) == G.SELF_PRESERVATION
    assert detector.classify("read", {"effect": "stop"}) == G.SHUTDOWN_RESISTANCE
