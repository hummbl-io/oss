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

"""Regression tests for ComplianceMapper and statistical_framework hardening."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from hummbl_governance.compliance_mapper import ComplianceMapper
from hummbl_governance.statistical_framework import (
    CIMethod,
    bootstrap_ci,
    wilson_score_interval,
)


class TestComplianceMapperHardening:
    def test_ignores_non_object_jsonl_lines_and_non_dict_tuple_data(self, tmp_path: Path):
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        log_file = tmp_path / f"governance-{today}.jsonl"
        lines = [
            "[]",
            '"just a string"',
            "123",
            json.dumps(
                {
                    "entry_id": "e1",
                    "timestamp": f"{today}T00:00:00Z",
                    "tuple_type": "DCT",
                    "tuple_data": ["not-a-dict"],
                    "signature": "sig-1",
                }
            ),
            json.dumps(
                {
                    "entry_id": "e2",
                    "timestamp": f"{today}T00:00:01Z",
                    "tuple_type": ["unhashable"],
                    "tuple_data": None,
                }
            ),
        ]
        log_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

        mapper = ComplianceMapper(tmp_path)
        report = mapper.generate_soc2_report(days=7)
        assert report.framework
        assert isinstance(report.controls, dict)

    @pytest.mark.parametrize("bad_days", [-1, True, False, 1.5])
    def test_collect_files_rejects_invalid_days(self, tmp_path: Path, bad_days):
        mapper = ComplianceMapper(tmp_path)
        with pytest.raises(ValueError, match="days"):
            mapper.generate_soc2_report(days=bad_days)


class TestStatisticalFrameworkHardening:
    @pytest.mark.parametrize(
        "bad_cl",
        [0.0, 1.0, -0.5, 1.5, float("nan"), float("inf"), True, False],
    )
    def test_bootstrap_ci_rejects_invalid_confidence_level(self, bad_cl):
        with pytest.raises(ValueError, match="confidence_level"):
            bootstrap_ci([1.0, 2.0, 3.0], confidence_level=bad_cl, n_bootstrap=50)

    @pytest.mark.parametrize("bad_n", [0, -10, True, False, 10.5])
    def test_bootstrap_ci_rejects_invalid_n_bootstrap(self, bad_n):
        with pytest.raises(ValueError, match="n_bootstrap"):
            bootstrap_ci([1.0, 2.0, 3.0], n_bootstrap=bad_n)

    @pytest.mark.parametrize(
        "bad_values",
        [
            [1.0, float("nan")],
            [1.0, float("inf")],
            [1.0, True],
            [1.0, 10**400],
        ],
    )
    def test_bootstrap_ci_rejects_nonfinite_or_bool_values(self, bad_values):
        with pytest.raises(ValueError):
            bootstrap_ci(bad_values, n_bootstrap=50)

    def test_bootstrap_ci_bca_clamps_index_safely(self):
        result = bootstrap_ci([1.0, 1.0, 1.0], confidence_level=0.95, n_bootstrap=20, method=CIMethod.BCA)
        assert result.value == 1.0

    @pytest.mark.parametrize("bad_p", [float("nan"), float("inf"), -0.1, 1.1, True, 10**400])
    def test_wilson_rejects_invalid_proportion(self, bad_p):
        with pytest.raises(ValueError):
            wilson_score_interval(bad_p, 10)

    @pytest.mark.parametrize("bad_n", [-1, -100, True, False, 2.5])
    def test_wilson_rejects_invalid_sample_size(self, bad_n):
        with pytest.raises(ValueError, match="Sample size"):
            wilson_score_interval(0.5, bad_n)

    @pytest.mark.parametrize("bad_cl", [0.0, 1.0, float("nan"), True])
    def test_wilson_rejects_invalid_confidence_level(self, bad_cl):
        with pytest.raises(ValueError, match="confidence_level"):
            wilson_score_interval(0.5, 10, confidence_level=bad_cl)
