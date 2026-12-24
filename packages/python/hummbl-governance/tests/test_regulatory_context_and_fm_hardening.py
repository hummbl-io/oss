# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Regression tests for RegulatoryContext action normalization and failure_modes guards."""

from __future__ import annotations

import pytest
from hummbl_governance.failure_modes import classify_subclass, get_fm
from hummbl_governance.regulatory_context import RegulatoryContext, RegulatoryProfile


@pytest.mark.parametrize(
    "action",
    [
        "UNAUTHORIZED_DATA_PROCESSING",
        "  ungoverned_bus_writes  ",
        "ungoverned-bus-writes",
        "BYPASSING-HUMAN-OVERSIGHT",
    ],
)
def test_regulatory_context_blocks_case_whitespace_and_hyphen_prohibited_actions(
    action: str,
) -> None:
    ctx = RegulatoryContext()
    res = ctx.check("high-risk", action)
    assert res.permitted is False
    assert res.prohibited is True


@pytest.mark.parametrize("action", ["PRODUCTION_DEPLOY", "  force-push  ", "File-Delete"])
def test_regulatory_context_enforces_requirements_on_normalized_consequential_actions(
    action: str,
) -> None:
    ctx = RegulatoryContext()
    res = ctx.check("high-risk", action)
    assert res.permitted is True
    assert res.requires_human_oversight is True
    assert res.requires_audit_log is True
    assert res.requires_delegation_token is True
    assert res.requires_receipt is True


@pytest.mark.parametrize("bad_action", ["", "   ", None, 123])
def test_regulatory_context_denies_empty_or_non_str_proposed_action(bad_action) -> None:
    ctx = RegulatoryContext()
    res = ctx.check("high-risk", bad_action)  # type: ignore[arg-type]
    assert res.permitted is False


def test_regulatory_profile_rejects_non_str_and_invalid_profile_types() -> None:
    ctx = RegulatoryContext()
    with pytest.raises(ValueError, match="Invalid regulatory profile"):
        RegulatoryProfile.from_str(123)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="Invalid regulatory profile"):
        ctx.check(None, "read")  # type: ignore[arg-type]


def test_failure_modes_handles_unhashable_and_non_str_ids() -> None:
    assert get_fm(["FM1"]) is None  # type: ignore[arg-type]
    assert get_fm(None) is None  # type: ignore[arg-type]
    assert classify_subclass(["02"]) == []  # type: ignore[arg-type]
    assert classify_subclass(None) == []  # type: ignore[arg-type]
