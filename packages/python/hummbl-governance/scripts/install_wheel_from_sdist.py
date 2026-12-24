#!/usr/bin/env python3
# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Install wheel built from sdist for install-smoke CI job."""

import subprocess
import sys
from pathlib import Path

wheels = list(Path("dist-from-sdist").glob("hummbl_governance-*.whl"))
if len(wheels) != 1:
    raise SystemExit(f"expected exactly one wheel, found {len(wheels)}: {wheels}")
subprocess.check_call(
    [
        sys.executable,
        "-m",
        "pip",
        "install",
        "--force-reinstall",
        "--no-deps",
        str(wheels[0]),
    ]
)
