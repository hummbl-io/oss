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

"""Unit tests for hummbl_bus.autonomy_ladder."""

from __future__ import annotations

import logging

import pytest

from hummbl_bus.autonomy_ladder import (
    actions_permitted_at_tier,
    can_execute,
    required_tier_for_action,
    tier_label,
    tier_transition_allowed,
    validate_action_tier,
)


def test_tier_label_known_and_unknown() -> None:
    assert tier_label(0) == "Human Override"
    assert tier_label(1) == "Shadow Mode"
    assert tier_label(2) == "Supervised Autonomy"
    assert tier_label(3) == "Full Autonomy"
    assert tier_label(9) == "Unknown(9)"


def test_required_tier_for_action_exact_prefix_and_unknown() -> None:
    assert required_tier_for_action("kill_switch") == 0
    assert required_tier_for_action("read") == 1
    assert required_tier_for_action("commit") == 2
    assert required_tier_for_action("deploy") == 3
    assert required_tier_for_action("  COMMIT  ") == 2
    assert required_tier_for_action("read_metrics") == 1
    assert required_tier_for_action("query_logs") == 1
    assert required_tier_for_action("write_file") == 2
    assert required_tier_for_action("edit_config") == 2
    assert required_tier_for_action("deploy_prod") == 3
    assert required_tier_for_action("destroy_stack") == 3
    assert required_tier_for_action("unmapped_operation") == 3


def test_can_execute_permitted_and_blocked(caplog: pytest.LogCaptureFixture) -> None:
    assert can_execute(current_tier=2, action="commit", from_id="agy") is True
    with caplog.at_level(logging.WARNING):
        assert can_execute(current_tier=1, action="commit", from_id="agy") is False
    assert "Autonomy violation: agy (tier 1) attempted 'commit' (requires tier 2)" in caplog.text


def test_validate_action_tier_advisory_and_enforced(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.delenv("BUS_ENFORCE_AUTONOMY_TIER", raising=False)
    validate_action_tier(current_tier=2, action="commit", from_id="agy")

    with caplog.at_level(logging.WARNING):
        validate_action_tier(current_tier=1, action="push", from_id="agy", enforce=False)
    assert "requires autonomy tier 2" in caplog.text

    with pytest.raises(PermissionError, match="requires autonomy tier 3"):
        validate_action_tier(current_tier=2, action="deploy", enforce=True)

    monkeypatch.setenv("BUS_ENFORCE_AUTONOMY_TIER", "1")
    with pytest.raises(PermissionError, match="requires autonomy tier 2"):
        validate_action_tier(current_tier=1, action="commit", from_id="agy")


def test_tier_transition_allowed_rules(caplog: pytest.LogCaptureFixture) -> None:
    assert tier_transition_allowed(current_tier=2, target_tier=2) is True
    assert tier_transition_allowed(current_tier=2, target_tier=1) is True

    with caplog.at_level(logging.WARNING):
        assert tier_transition_allowed(current_tier=1, target_tier=2, justification="   ") is False
    assert "missing justification" in caplog.text

    assert (
        tier_transition_allowed(
            current_tier=1,
            target_tier=2,
            justification="Scoped bugfix authorized",
        )
        is True
    )


def test_actions_permitted_at_tier_sorted_monotonic() -> None:
    t0 = actions_permitted_at_tier(0)
    t1 = actions_permitted_at_tier(1)
    t2 = actions_permitted_at_tier(2)
    t3 = actions_permitted_at_tier(3)

    assert t0 == sorted(t0)
    assert set(t0) < set(t1) < set(t2) < set(t3)
    assert "kill_switch" in t0
    assert "read" in t1
    assert "commit" in t2
    assert "deploy" in t3
