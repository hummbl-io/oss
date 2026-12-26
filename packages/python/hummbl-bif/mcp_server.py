#!/usr/bin/env python3
"""Run the BIF MCP server from a source checkout.

The server is ``bif_server``. This launcher keeps existing
``/path/to/hummbl-bif/mcp_server.py`` configurations working. It is not
installed, because ``mcp_server`` is a name other packages also use.
"""

from bif_server import main

if __name__ == "__main__":
    main()
