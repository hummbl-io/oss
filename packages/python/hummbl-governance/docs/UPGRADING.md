# Upgrading from 1.6.0

Two changes can stop existing code from working. Most users do not need to do
anything.

## Who is affected

> Search your code for `DoctrineEngine`, `.promote(`, `strict_law`, `guard_mutation`,
> `check_mutation`, `evidence_grade`, `ApprovalManager`, `HumanReviewGate` and `approval_approve`.

| Your code | What to do |
|---|---|
| Uses none of them | Nothing |
| Promotes through `Kernel.doctrine` | Use a stored receipt from an `OWNER` agent. See step 1 |
| Creates its own `DoctrineEngine` | Pass a `receipt_verifier`. See step 2 |
| Catches `TypeError` from `store_receipt(strict_law=True)` | Catch `KernelPanic` instead |
| Approves HIGH or CRITICAL requests, including through `HumanReviewGate` | Set up a reviewer. See step 3 |
| Calls the `approval_approve` MCP tool | A person runs `python3 mcp_approval.py approve REQUEST_ID` instead |
| Makes HIGH or CRITICAL changes through `guard_mutation` or `check_mutation` | Pass a `rollback_declaration`. See "Changes that need a way back" |
| Passes `evidence_grade` | Put the evidence in `payload["claims"]`. The Kernel grades it |

## Why it changed

Up to 1.6.0, a promotion accepted any receipt with `action_type` `PROMOTE` and
some text in `signature`. A made-up approval passed. A promotion now needs a
receipt that can be checked. Without a way to check it, the promotion is refused.

## Changes that need a way back

Pass `rollback_declaration` with every HIGH or CRITICAL change. An unknown
change type is HIGH.

```python
from pathlib import Path

from hummbl_governance.kernel import Kernel

rollback_declaration = {
    "schema_version": "1.0.0",
    "action_id": "archive-old-repo",
    "reversibility": "reversible",
    "rollback_plan": {"rollback_steps": [{"step_id": "1", "description": "Unarchive it"}]},
    "authority": {"declared_by": "agent"},
    "receipt": {"receipt_hash": "hash of the approval receipt"},
}
Kernel.boot(Path("state")).validate_rollback(rollback_declaration)  # Raises if it is wrong.
```

If it cannot be undone, use `"reversibility": "irreversible"` and replace
`rollback_plan` with `irreversibility_acceptance`. Its `acceptor_id` must be
someone who issued an approval receipt for the change, and not the agent.

The `operator_decision_receipt` must come from an agent with trust tier `OWNER`.
An agent cannot be the second approver of its own change unless it is an `OWNER`.
If you create your own `MutationGate`, pass `receipt_issuer`, a function that
returns who issued a receipt.

## Step 1: promote through the Kernel

Register the operator with trust tier `OWNER`, store the approval, then promote.

```python
from dataclasses import asdict
from pathlib import Path

from hummbl_governance.kernel import Kernel

kernel = Kernel.boot(Path("state"))
if kernel.identity.resolve("operator") is None:
    kernel.identity.register("operator", trust_tier="OWNER")

approval = kernel.create_receipt("operator", "PROMOTE")
kernel.store_receipt(approval)

kernel.doctrine.promote("playground", "sandbox", {"id": "my-artifact"}, asdict(approval))
```

An agent can be registered only once, so the example checks first. That check
does not change an existing agent. If your operator is already registered with
another trust tier, its approvals are refused until you raise it with
`kernel.identity.update_tier("operator", "OWNER")`.

A receipt that was created but not stored is also refused.

## Step 2: if you create your own `DoctrineEngine`

Pass the Kernel's check:

```python
from dataclasses import asdict
from pathlib import Path

from hummbl_governance.kernel import Kernel
from hummbl_governance.kernel.doctrine_engine import DoctrineEngine

kernel = Kernel.boot(Path("state"))
if kernel.identity.resolve("operator") is None:
    kernel.identity.register("operator", trust_tier="OWNER")
engine = DoctrineEngine(Path("doctrine"), receipt_verifier=kernel.verify_promotion_receipt)

approval = kernel.create_receipt("operator", "PROMOTE")
kernel.store_receipt(approval)
engine.promote("playground", "sandbox", {"id": "my-artifact"}, asdict(approval))
```

If you keep approvals somewhere else, pass your own function. It receives the
receipt and must return exactly `True` to allow the promotion. Look the receipt
up in your own records and check who issued it. Do not trust the fields you are
given, and do not use a function that always returns `True`: that brings the
old problem back.

## Step 3: if you approve risky requests

Give each reviewer a credential that your agents cannot read, and store only
its verifier.

```python
from hummbl_governance import ApprovalManager, RiskLevel
from hummbl_governance.kill_switch import OperatorReleaseAuthority

verifier = OperatorReleaseAuthority.create_verifier("a long random credential")
manager = ApprovalManager(
    reviewers=[OperatorReleaseAuthority("operator", verifier)],
    action_risk={"read_file": RiskLevel.LOW, "deploy": RiskLevel.CRITICAL},
)

request = manager.request_approval("agent", "deploy", "prod", RiskLevel.LOW, "release")
manager.approve(request.request_id, "operator", credential="a long random credential")
```

`action_risk` is optional. With it, an agent cannot rate its own action lower,
and an action you did not list is at least HIGH.

`HumanReviewGate.record_reviewer_decision` takes the same `credential` argument.
Requests are HIGH by default there, so most gates need a reviewer.

## What this does not fix

- **An approval can be used more than once.** It is not tied to one artifact or
  stage. If that matters to you, use your own `receipt_verifier` and refuse a
  `receipt_id` you have already accepted.
- **The Kernel does not check who is calling it.** Code that can reach the
  Kernel can register an `OWNER`. Keep it out of reach of the agents it governs.
