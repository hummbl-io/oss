#!/usr/bin/env python3
# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Run the hummbl-governance MCP server from a source checkout.

The server is ``hummbl_governance.mcp_server``. This launcher keeps existing
``/path/to/hummbl-governance/mcp_server.py`` configurations working. It is not
installed, because ``mcp_server`` is a name other packages also use.
"""

from hummbl_governance.mcp_server import main

if __name__ == "__main__":
    main()
