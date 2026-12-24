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

"""Regression tests for ReasoningEngine input bounds and LLM output parsing."""

from __future__ import annotations

import json

import pytest
from hummbl_governance.reasoning import ReasoningEngine


def test_get_model_and_generate_system_prompt_bounds() -> None:
    engine = ReasoningEngine()
    assert engine.get_model(["P1"]) is None  # type: ignore[arg-type]
    assert engine.get_model(None) is None  # type: ignore[arg-type]

    for bad_depth in (0, -2, True, False, 1.5, "1"):
        with pytest.raises(ValueError, match="depth"):
            engine.generate_system_prompt("P1", depth=bad_depth)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "payload",
    [
        '{"analysis": {}, "recommendation": "ok", "confidence": "NaN"}',
        '{"analysis": {}, "recommendation": "ok", "confidence": "Infinity"}',
        '{"analysis": {}, "recommendation": "ok", "confidence": 1.5}',
        '{"analysis": {}, "recommendation": "ok", "confidence": -0.2}',
        '{"analysis": {}, "recommendation": "ok", "confidence": true}',
        '{"analysis": "not-a-dict", "recommendation": "ok", "confidence": 0.8}',
        '["list-root"]',
    ],
)
def test_parse_llm_output_rejects_malformed_confidence_and_shapes(payload: str) -> None:
    engine = ReasoningEngine()
    res = engine.parse_llm_output("P1", payload)
    assert res.confidence == 0.0
    assert "error" in res.analysis


def test_parse_llm_output_accepts_plain_markdown_fence_and_valid_json() -> None:
    engine = ReasoningEngine()
    body = json.dumps({"analysis": {"k": "v"}, "recommendation": "ship", "confidence": 0.9})
    res = engine.parse_llm_output("P1", f"```\n{body}\n```")
    assert res.confidence == 0.9
    assert res.recommendation == "ship"
    assert res.analysis == {"k": "v"}
