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

"""Security regression tests for hummbl-contracts schema_loader and schema_validator."""

from __future__ import annotations

import pytest
from hummbl_contracts.schema_loader import load_schema, schema_path
from hummbl_contracts.schema_validator import validate


def test_schema_loader_blocks_path_traversal(tmp_path):
    secret = tmp_path / "secret.json"
    secret.write_text('{"secret": true}', encoding="utf-8")
    abs_stem = str(secret.with_suffix("")).replace("\\", "/")

    for bad in (
        "../pyproject",
        "../../secret",
        abs_stem,
        "/etc/passwd",
        r"cognition\clp.ledger_entry",
        "bad\x00name",
        "",
    ):
        with pytest.raises(ValueError):
            load_schema(bad)
        with pytest.raises(ValueError):
            schema_path(bad)


def test_schema_validator_rejects_nan_and_infinity():
    num_schema = {"type": "number", "minimum": 0, "maximum": 100}
    for bad in (float("nan"), float("inf"), float("-inf")):
        assert validate(bad, num_schema) != []
        assert validate(bad, {"minimum": 0, "maximum": 100}) != []
    assert validate(42.5, num_schema) == []
