# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Keeps server.json (the MCP Registry listing) in step with the package.

The registry rejects a listing unless the published README carries the same
``mcp-name``. MCP clients start the server as ``uvx <identifier>``, so a console
script with the package's own name must exist.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LISTING = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
PACKAGE = LISTING["packages"][0]


def test_versions_match_the_package() -> None:
    assert LISTING["version"] == PACKAGE["version"] == PROJECT["version"]


def test_readme_proves_ownership() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert re.findall(r"^<!-- mcp-name: (\S+) -->$", readme, re.M) == [LISTING["name"]]


def test_package_name_starts_the_mcp_server() -> None:
    assert PACKAGE["identifier"] == PROJECT["name"]
    scripts = PROJECT["scripts"]
    assert scripts[PACKAGE["identifier"]] == scripts["hummbl-governance-mcp"]


def test_registry_length_limits() -> None:
    assert len(LISTING["description"]) <= 100
    assert len(LISTING["title"]) <= 100


def test_environment_variables_are_read_by_the_server() -> None:
    source = (ROOT / "hummbl_governance" / "mcp_server.py").read_text(encoding="utf-8")
    for variable in PACKAGE["environmentVariables"]:
        assert f'os.environ.get("{variable["name"]}"' in source
