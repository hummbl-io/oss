#!/usr/bin/env python3
# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Build wheel from sdist for install-smoke CI job."""

import subprocess
import sys
from pathlib import Path

sdists = list(Path("dist-smoke").glob("hummbl_governance-*.tar.gz"))
if len(sdists) != 1:
    raise SystemExit(f"expected exactly one sdist, found {len(sdists)}: {sdists}")
subprocess.check_call(
    [
        sys.executable,
        "-m",
        "pip",
        "wheel",
        str(sdists[0]),
        "--no-deps",
        "--wheel-dir",
        "dist-from-sdist",
    ]
)
