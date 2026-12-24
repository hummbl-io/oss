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
def generated_attacks() -> dict[str, BaseNTuple]:
    """Generate all attack vectors once per module."""
    return AdversarialTupleGenerator().all_attacks()


def test_duplicate_module_not_shipped_in_primitives() -> None:
    """Ensure the duplicate test_adversarial_tuples module stays absent."""
    assert (
        importlib.util.find_spec("hummbl_governance.primitives.test_adversarial_tuples")
        is None
    )
    assert primitives_pkg.AdversarialTupleGenerator is AdversarialTupleGenerator


def test_adversarial_tuple_generators_produce_attacks(
    generated_attacks: dict[str, BaseNTuple],
) -> None:
    """Verify generator output completeness without recursion or TypeError entries."""
    expected_err_keys: set[str] = set()
    if TEST_ED25519_PUB is None:
        expected_err_keys.update(f"{name}_ERROR" for name in _NEEDS_ED25519)

    unexpected_errors = [
        key
        for key in generated_attacks
        if key.endswith("_ERROR") and key not in expected_err_keys
    ]
    assert unexpected_errors == []
    assert "all_attacks_list" not in generated_attacks

    attack_list = AdversarialTupleGenerator().all_attacks_list()
    assert len(attack_list) == len(generated_attacks) > 0

    pairs = adversarial_tuples()
    assert len(pairs) == len(generated_attacks)
    assert [name for name, _ in pairs] == list(generated_attacks.keys())
    for name, value in pairs:
        if not name.endswith("_ERROR"):
            assert isinstance(value, BaseNTuple)


def test_fake_schema_version_embeds_version_in_signed_evidence() -> None:
    """Ensure fake_schema_version signs a valid BaseNTuple with evidence version."""
    tuple_obj = AdversarialTupleGenerator().fake_schema_version()
    assert isinstance(tuple_obj, BaseNTuple)
    assert tuple_obj.evidence.get("schema_version") == "99.99.99"
    assert tuple_obj.signature is not None
    assert (
        verify_tuple(
            tuple_obj,
            contract_ops_allowed=["read"],
            secret=TEST_HMAC_SECRET,
            ed25519_public_key=TEST_ED25519_PUB,
        )
        == (True, None)
    )


def test_all_attacks_excludes_all_attacks_list(
    generated_attacks: dict[str, BaseNTuple],
) -> None:
    """Ensure all_attacks() does not invoke all_attacks_list() recursively."""
    assert "all_attacks_list" not in generated_attacks


@pytest.mark.parametrize("attack_name,expected", sorted(EXPECTED_VERIFICATION_RESULTS.items()))
def test_expected_verification_result(
    attack_name: str,
    expected: tuple[bool, str | None],
    generated_attacks: dict[str, BaseNTuple],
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
