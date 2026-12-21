"""Edge 3 (Governance -> Tuples) bridge tests.

Governance tuples must be producible/consumable as hummbl_tuples types
through the public API, behind governance's existing BaseNTuple API.
"""

import pytest
from hummbl_governance.primitives.basen_tuple import BaseNTuple
from hummbl_tuples import BaseNTuple as HummblTuplesBaseNTuple


def test_governance_tuple_produces_hummbl_tuple():
    g = BaseNTuple(agent="harness", tool="bus.post", contract_id="c-1", dct_id="d-1", tier=2)
    t = g.to_hummbl_tuple()
    assert isinstance(t, HummblTuplesBaseNTuple)
    assert t.tuple_type == "GOVERNANCE_BASEN"
    assert t.problem_id == "c-1"
    assert t.run_id == "d-1"
    assert t.control_mode == "2"
    # The produced tuple hashes and serialises under hummbl_tuples rules.
    assert len(t.hash) == 64
    assert HummblTuplesBaseNTuple.from_dict(t.to_dict()) == t


def test_hummbl_tuple_consumed_by_governance():
    t = HummblTuplesBaseNTuple(
        tuple_type="GOVERNANCE_BASEN", problem_id="c-9", run_id="d-9", control_mode="3"
    )
    g = BaseNTuple.from_hummbl_tuple(t)
    assert g.contract_id == "c-9"
    assert g.dct_id == "d-9"
    assert g.tier == 3


@pytest.mark.parametrize("tier", [0, 1, 2, 3])
def test_governance_tuple_roundtrips_tiers_0_to_3(tier):
    g = BaseNTuple(contract_id=f"c-{tier}", dct_id=f"d-{tier}", tier=tier)
    rebuilt = BaseNTuple.from_hummbl_tuple(g.to_hummbl_tuple())
    assert rebuilt.contract_id == f"c-{tier}"
    assert rebuilt.dct_id == f"d-{tier}"
    assert rebuilt.tier == tier


def test_from_hummbl_tuple_rejects_wrong_tuple_type():
    t = HummblTuplesBaseNTuple(
        tuple_type="MODEL_INFERENCE", problem_id="c-1", run_id="d-1", control_mode="2"
    )
    with pytest.raises(ValueError, match="GOVERNANCE_BASEN"):
        BaseNTuple.from_hummbl_tuple(t)


@pytest.mark.parametrize("bad_mode", ["invalid", "", "   ", "-1", True, None])
def test_from_hummbl_tuple_rejects_invalid_control_mode(bad_mode):
    t = HummblTuplesBaseNTuple(
        tuple_type="GOVERNANCE_BASEN", problem_id="c-1", run_id="d-1", control_mode="1"
    )
    object.__setattr__(t, "control_mode", bad_mode)
    with pytest.raises(ValueError, match="control_mode"):
        BaseNTuple.from_hummbl_tuple(t)
