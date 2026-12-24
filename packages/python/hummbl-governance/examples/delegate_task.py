#!/usr/bin/env python3
# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Delegation Token: Create and verify a signed capability token.

Demonstrates HMAC-SHA256 signed tokens for agent-to-agent delegation
with least-privilege enforcement.
"""

from hummbl_governance import (
    Caveat,
    ResourceSelector,
    TokenBinding,
    create_token,
    validate_token,
)

# Create a token: agent-orchestrator delegates to agent-worker
token = create_token(
    issuer="agent-orchestrator",
    subject="agent-worker",
    resource_selectors=[ResourceSelector(resource_type="file", pattern="/data/*.csv")],
    ops_allowed=["read", "summarize"],
    caveats=[Caveat(caveat_type="TIME_BOUND")],
    binding=TokenBinding(task_id="task-001", contract_id="contract-001"),
)

print(f"Token ID:  {token.token_id}")
print(f"Issuer:    {token.issuer}")
print(f"Subject:   {token.subject}")
print(f"Ops:       {token.ops_allowed}")
print(f"Signed:    {token.signature[:16]}...")

# Verify the token
result = validate_token(token)
print(f"Valid:     {result}")
