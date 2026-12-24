# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Script modules for governance validations.

This package structure allows correct module resolution in tests (e.g.
importing from scripts.validate_evidence_cells) without shadowing or conflicts
with other packages in sys.path.
"""
