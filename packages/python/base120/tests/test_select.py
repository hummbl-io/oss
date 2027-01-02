# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Tests for Engine.select() — operator recommendation from problem description."""

from __future__ import annotations

import pytest

from base120.engine import Engine, _tokenize
from base120.models import Operator

_engine = Engine()


# ---------------------------------------------------------------------------
# Return shape
# ---------------------------------------------------------------------------


class TestReturnShape:
    def test_returns_list(self):
        result = _engine.select("how to improve governance?")
        assert isinstance(result, list)

    def test_each_item_is_operator_float_tuple(self):
        result = _engine.select("root cause analysis")
        for item in result:
            assert isinstance(item, tuple) and len(item) == 2
            op, score = item
            assert isinstance(op, Operator)
            assert isinstance(score, float)

    def test_default_n_is_5(self):
        result = _engine.select("problem")
        assert len(result) == 5

    def test_custom_n(self):
        result = _engine.select("problem", n=3)
        assert len(result) == 3

    def test_n_1(self):
        result = _engine.select("problem", n=1)
        assert len(result) == 1

    def test_n_exceeds_total_returns_all(self):
        result = _engine.select("problem", n=999)
        assert len(result) == 120

    def test_n_0_returns_empty(self):
        result = _engine.select("problem", n=0)
        assert result == []

    def test_negative_n_raises(self):
        with pytest.raises(ValueError, match="non-negative"):
            _engine.select("problem", n=-1)

    def test_empty_problem_returns_n(self):
        result = _engine.select("", n=5)
        assert len(result) == 5


# ---------------------------------------------------------------------------
# Score invariants
# ---------------------------------------------------------------------------


class TestScores:
    def test_matches_only_filters_without_rescaling_or_reordering(self):
        ranked = _engine.select("root cause why", n=5)
        positive = [(op, score) for op, score in ranked if score > 0]
        assert 0 < len(positive) < 5
        assert _engine.select("root cause why", matches_only=True) == positive
        assert _engine.select("root cause why", 1, matches_only=True) == positive[:1]
        assert _engine.select("root cause why", 0, matches_only=True) == []

    @pytest.mark.parametrize("query", ["", " \t", "how to", "zxcvbnm qwerty", "供給不足"])
    def test_no_matching_tokens(self, query):
        rows = _engine.select(query)
        assert len(rows) == 5 and all(score == 0 for _, score in rows)
        assert _engine.select(query, matches_only=True) == []

    @pytest.mark.parametrize("value", [0, 1, "false", None])
    def test_matches_only_requires_bool(self, value):
        with pytest.raises(TypeError, match="matches_only must be a boolean"):
            _engine.select("decompose", matches_only=value)

    def test_scores_in_unit_interval(self):
        for _, score in _engine.select("governance risk analysis", n=20):
            assert 0.0 <= score <= 1.0, f"Score out of range: {score}"

    def test_sorted_descending(self):
        result = _engine.select("decompose root cause stakeholder", n=10)
        scores = [s for _, s in result]
        assert scores == sorted(scores, reverse=True)

    def test_no_duplicates(self):
        result = _engine.select("problem", n=10)
        codes = [op.code for op, _ in result]
        assert len(codes) == len(set(codes))


# ---------------------------------------------------------------------------
# Relevance — known matches from productization matrix
# ---------------------------------------------------------------------------


class TestRelevance:
    def test_root_cause_surfaces_de1(self):
        codes = [op.code for op, _ in _engine.select("root cause why", n=10)]
        assert "DE1" in codes, f"DE1 not in top 10 for 'root cause why': {codes}"

    def test_premortem_surfaces_in2(self):
        codes = [op.code for op, _ in _engine.select("premortem analysis", n=10)]
        assert "IN2" in codes, f"IN2 not in top 10 for 'premortem analysis': {codes}"

    def test_stakeholder_surfaces_p2(self):
        codes = [op.code for op, _ in _engine.select("stakeholder mapping", n=10)]
        assert "P2" in codes, f"P2 not in top 10 for 'stakeholder mapping': {codes}"

    def test_gibberish_still_returns_n(self):
        result = _engine.select("zxcvbnm qwerty asdfgh", n=5)
        assert len(result) == 5

    def test_exact_operator_name_scores_highly(self):
        # "5 Whys" is in DE1's name — should score very high
        result = _engine.select("5 whys", n=1)
        assert result[0][0].code == "DE1"

    def test_governance_problem_biases_toward_sy_or_de(self):
        result = _engine.select("governance patterns risk resilience", n=5)
        families = {op.family for op, _ in result}
        # Governance operators are primarily in SY and DE families
        assert families & {"SY", "DE"}, f"No SY/DE in top 5: {families}"


# ---------------------------------------------------------------------------
# Tie-breaking — exact name first, then operator specificity
# ---------------------------------------------------------------------------


class TestTieBreaking:
    def test_every_canonical_name_selects_its_own_operator(self):
        for op in _engine.list():
            assert _engine.select(op.name, n=1) == [(op, 1.0)]

    def test_exact_name_precedes_specificity_without_inflating_scores(self):
        rows = _engine.select("  LENS   shifting ", matches_only=True)
        assert [(op.code, score) for op, score in rows] == [("P4", 1.0), ("P9", 1.0)]
        assert _engine.select("cultural lens shifting", 1)[0][0].code == "P9"

    def test_equal_keyword_scores_survive_without_an_exact_name(self):
        rows = _engine.select("failure analysis", n=2, matches_only=True)
        assert {op.code for op, _ in rows} == {"IN2", "DE13"}
        assert [score for _, score in rows] == [1.0, 1.0]

    def test_score_ties_broken_by_specificity(self):
        # "analysis" matches several operators but isn't an exact name.
        result = _engine.select("analysis", n=120, matches_only=True)
        assert {s for _, s in result} == {1.0}
        sizes = [
            len(_tokenize(op.name + " " + op.definition)) for op, _ in result
        ]
        assert len(set(sizes)) > 1
        assert sizes == sorted(sizes), (
            f"equal scores not ordered by ascending operator size: {sizes}"
        )

    def test_select_still_returns_operator_score_tuples(self):
        for item in _engine.select("decompose", n=3):
            assert len(item) == 2
