# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""HUMMBL Governance Kernel — Minimal substrate for AI fleet governance.

The Kernel is not a role. It is the operating system of the fleet — the shared
substrate that guarantees every agent action is observable, every observation is
checkable, and every check is against empirical law.

Fourteen kernel invariants (K1-K14) and seven doctrine invariants (D1-D7), with
their engines, provide the foundation for AI officer roles, compliance
enforcement, and scaling-law governance. They are not all enforced the same way:
some apply to every receipt, some only where the caller uses a gate or check, and
K12-K14 are not wired into the Kernel. See "Enforcement status" in PRIMITIVES.md.
Each kernel invariant has a default severity tier (CRITICAL → HIGH → MEDIUM → LOW)
via the Severity enum.

All engines are stdlib-only. No vendor-specific APIs, models, or runtimes.

Usage:
    from hummbl_governance.kernel import Kernel
    kernel = Kernel.boot()
    receipt = kernel.receipt.create(agent_id="devin", ...)
    violations = kernel.law.evaluate(receipt)

__dissect__
-----------
- surface: kernel (governance operating system)
- dependencies: bus_writer_core (for receipt storage), schema_validator (for validation)
- receipts: KERNEL_BOOT, KERNEL_HEALTH, KERNEL_PANIC
- telemetry: engine health, invariant checks, role status
- imports-stdlib: json, hashlib, hmac, os, pathlib, re, datetime, typing
- imports-internal: bus_writer_core (receipt storage), cognition/schema_validator
- imports-third-party: none
- mutable-state: identity registry, role registry, sequence counters
- feature-flags: KERNEL_BOOT_ON_IMPORT (default: False)
- side-effects: writes to _state/kernel/ (receipts, registry, health)
- thread-safe: TBD — engines use file locking via bus_writer patterns
- async: no
"""

from __future__ import annotations

__version__ = "1.2.2"
__spec_version__ = "1.2.2"

from .kernel import Kernel
from .invariants import KernelInvariant, KernelPanic, Severity, default_severity
from .receipt_engine import Receipt, ReceiptEngine
from .law_engine import LawEngine
from .identity_engine import IdentityEngine
from .sequence_engine import SequenceEngine
from .evidence_engine import EvidenceEngine
from .authority_engine import AuthorityEngine
from .schedule_engine import ScheduleEngine
from .doctrine_engine import DoctrineEngine, Stage
from .mutation_gate import MutationGate, MutationRequest, GateResult, MutationLevel
from .agent_registry import (
    AgentEntry,
    AgentRegistry,
    AgentStatus,
    SenderClass,
)

__all__ = [
    "Kernel",
    "KernelInvariant",
    "KernelPanic",
    "Severity",
    "default_severity",
    "Receipt",
    "ReceiptEngine",
    "LawEngine",
    "IdentityEngine",
    "SequenceEngine",
    "EvidenceEngine",
    "AuthorityEngine",
    "ScheduleEngine",
    "DoctrineEngine",
    "Stage",
    "MutationGate",
    "MutationRequest",
    "GateResult",
    "MutationLevel",
    "AgentEntry",
    "AgentRegistry",
    "AgentStatus",
    "SenderClass",
]
