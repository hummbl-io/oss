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

"""Tests for AdversarialTupleGenerator and package deduplication."""

from __future__ import annotations

import importlib.util

import pytest

import hummbl_governance.primitives as primitives_pkg
from hummbl_governance.primitives.adversarial_tuples import (
    EXPECTED_VERIFICATION_RESULTS,
    TEST_ED25519_PUB,
    TEST_HMAC_SECRET,
    AdversarialTupleGenerator,
    adversarial_tuples,
)
from hummbl_governance.primitives.basen_tuple import BaseNTuple, verify_tuple

_NEEDS_ED25519 = {
    "ed25519_wrong_key",
    "ed25519_tampered_content",
    "ops_not_subset_ed25519",
}


@pytest.fixture(scope="module")
def generated_attacks() -> dict[str, object]:
    """Generate attack fixtures once per module to limit recursion overhead."""
    return AdversarialTupleGenerator().all_attacks()


def test_duplicate_module_not_shipped_in_primitives() -> None:
    """Ensure the duplicate test_adversarial_tuples module stays absent."""
    assert (
        importlib.util.find_spec("hummbl_governance.primitives.test_adversarial_tuples")
        is None
    )
    assert primitives_pkg.AdversarialTupleGenerator is AdversarialTupleGenerator


def test_adversarial_tuple_generators_produce_attacks(
    generated_attacks: dict[str, object],
) -> None:
    """Verify generator output completeness aside from documented known bugs."""
    expected_err_keys = {"fake_schema_version_ERROR"}
    if TEST_ED25519_PUB is None:
        expected_err_keys.update(f"{name}_ERROR" for name in _NEEDS_ED25519)

    unexpected_errors = [
        key
        for key in generated_attacks
        if key.endswith("_ERROR") and key not in expected_err_keys
    ]
    assert unexpected_errors == []

    attack_list = AdversarialTupleGenerator().all_attacks_list()
    assert len(attack_list) == len(generated_attacks) > 0

    pairs = adversarial_tuples()
    assert len(pairs) == len(generated_attacks)
    assert [name for name, _ in pairs] == list(generated_attacks.keys())
    for name, value in pairs:
        if name != "all_attacks_list" and not name.endswith("_ERROR"):
            assert isinstance(value, BaseNTuple)


def test_fake_schema_version_known_basen_tuple_type_error() -> None:
    """Pin pre-existing BaseNTuple schema_version TypeError until fixed."""
    with pytest.raises(TypeError, match="schema_version"):
        AdversarialTupleGenerator().fake_schema_version()


@pytest.mark.xfail(
    strict=True,
    reason=(
        "Pre-existing bug: all_attacks() omits all_attacks_list from its "
        "exclusion tuple, causing self-recursion (adversarial_tuples.py:414)"
    ),
)
def test_all_attacks_excludes_all_attacks_list(
    generated_attacks: dict[str, object],
) -> None:
    """Pin pre-existing all_attacks_list recursion bug until fixed."""
    assert "all_attacks_list" not in generated_attacks


@pytest.mark.parametrize(
    "attack_name,expected",
    [
        pytest.param(
            k,
            v,
            marks=pytest.mark.xfail(
                strict=True,
                reason=(
                    "Pre-existing bug: BaseNTuple has no schema_version field "
                    "(adversarial_tuples.py:315-316)"
                ),
            ),
        )
        if k == "fake_schema_version"
        else (k, v)
        for k, v in sorted(EXPECTED_VERIFICATION_RESULTS.items())
    ],
)
def test_expected_verification_result(
    attack_name: str,
    expected: tuple[bool, str | None],
    generated_attacks: dict[str, object],
) -> None:
    """Check each attack vector matches its documented verify_tuple outcome."""
    if TEST_ED25519_PUB is None and attack_name in _NEEDS_ED25519:
        pytest.skip("cryptography not installed")

    assert attack_name in generated_attacks, f"Missing attack vector: {attack_name}"
    tuple_obj = generated_attacks[attack_name]
    assert isinstance(tuple_obj, BaseNTuple)
    actual = verify_tuple(
        tuple_obj,
        contract_ops_allowed=["read"],
        secret=TEST_HMAC_SECRET,
        ed25519_public_key=TEST_ED25519_PUB,
    )
    assert actual == expected
