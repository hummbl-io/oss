# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""HUMMBL Governance integrations package.

Currently provides:
    - google_calendar_adapter: stub Google Calendar adapter.
"""

from __future__ import annotations

from hummbl_governance.integrations.google_calendar_adapter import (
    CalendarEntry,
    GoogleCalendarAdapter,
)

__all__ = ["CalendarEntry", "GoogleCalendarAdapter"]
