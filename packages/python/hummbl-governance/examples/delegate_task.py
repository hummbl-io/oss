#!/usr/bin/env python3
# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Delegation Token: Create and verify a signed capability token.

Demonstrates HMAC-SHA256 signed tokens for agent-to-agent delegation
with least-privilege enforcement.
"""

from datetime import datetime, timedelta, timezone

from hummbl_governance import DelegationTokenManager
from hummbl_governance.delegation import Caveat, ResourceSelector, TokenBinding

# Use a secret from your own secret store. Everyone who checks tokens needs it.
manager = DelegationTokenManager(secret=b"example-only-secret")

# The worker may use the token for one hour.
one_hour = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()

# Create a token: agent-orchestrator delegates to agent-worker
token = manager.create_token(
    issuer="agent-orchestrator",
    subject="agent-worker",
    resource_selectors=[ResourceSelector(resource_type="file", resource_id="/data/report.csv")],
    ops_allowed=["read", "summarize"],
    caveats=[Caveat(caveat_id="one-hour", type="TIME_BOUND", parameters={"not_after": one_hour})],
    binding=TokenBinding(task_id="task-001", contract_id="contract-001"),
)

print(f"Token ID:  {token.token_id}")
print(f"Issuer:    {token.issuer}")
print(f"Subject:   {token.subject}")
print(f"Ops:       {token.ops_allowed}")
print(f"Signed:    {token.signature[:16]}...")

# Verify the token
valid, error = manager.validate_token(token)
print(f"Valid:     {valid} {error or ''}".rstrip())
