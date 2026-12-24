# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Shared helpers for kernel tests.

K3 fail-closed enforcement requires an IdentityEngine before receipts
can be created. These helpers wire one up automatically.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from hummbl_governance.kernel import IdentityEngine, ReceiptEngine


def make_receipt_engine(
    state_dir: Path,
    agent_ids: tuple[str, ...] = ("test-agent",),
    **kwargs: Any,
) -> ReceiptEngine:
    """Create a ReceiptEngine with an IdentityEngine wired in.

    Registers each agent_id in the IdentityEngine, then returns a
    ReceiptEngine with the identity_engine wired. Forward any
    ReceiptEngine kwargs (e.g. signing_secret) via **kwargs.
    """
    identity = IdentityEngine(state_dir)
    for aid in agent_ids:
        if identity.resolve(aid) is None:
            identity.register(agent_id=aid)
    return ReceiptEngine(state_dir, identity_engine=identity, **kwargs)
