# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Check each structured operator reference in the Base120 source docs."""

from __future__ import annotations

import re

from base120.engine import FAMILIES

_CODE = rf"(?:{'|'.join(FAMILIES)})\d+"
_REFERENCE = re.compile(rf"\b{_CODE}\b")
_BULLET = re.compile(rf"-\s+({_CODE}\b.*)")
_DOMAIN = re.compile(r"### (?:Domain ([A-Z]+)\b|\w+ \(([A-Z]+)\))")
_STEP = re.compile(r"#?\s*Step\s+\d+\s+[—–-]\s+(\S+)\s+\((.+?)\)\s*:")
_PROMPT = re.compile(r"""\s*(?:print\(\s*)?engine\.prompt\(\s*['"]([^'"]+)['"]\s*,""")


def _normalize(name: str) -> str:
    # The frozen seed uses a Unicode arrow where the SDK uses ASCII.
    return " ".join(name.replace("→", "->").split())


def check_operator_names(
    filename: str, text: str, canonical: dict[str, str]
) -> list[str]:
    """Verify catalog lists, family tables and numbered steps in the source docs."""
    errors: list[str] = []
    listings: dict[str, set[str]] = {"list": set()}
    lines = text.splitlines()
    domain = None

    for number, raw in enumerate(lines, start=1):
        line = raw.strip()
        location = f"{filename}:{number}"
        for code in _REFERENCE.findall(line):
            if code not in canonical:
                errors.append(f"{location}: unknown operator {code}")

        if line.startswith("##"):
            heading = _DOMAIN.match(line)
            domain = (heading[1] or heading[2]) if heading else None
            continue

        # An example may repeat a code. Within each catalog it must occur once.
        catalog = None
        family = None
        if bullet := _BULLET.fullmatch(line):
            catalog = "list"
            family = domain
            entries = [bullet[1]]
        elif line.startswith("|"):
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            if len(cells) < 3 or cells[1] not in FAMILIES:
                continue
            family = cells[1]
            entries = re.split(r",\s*(?=[A-Z]+\d+\b)", cells[-1])
        elif _REFERENCE.match(line) and "|" in line:
            catalog = "index"
            family = domain
            entries = line.split("|")
        elif step := _STEP.match(line):
            entries = [f"{step[1]} {step[2]}"]
            if line.startswith("#"):
                call = _PROMPT.match(lines[number]) if number < len(lines) else None
                if not call or call[1] != step[1]:
                    errors.append(
                        f"{location}: expected a prompt for {step[1]} on the next line"
                    )
        else:
            continue

        for entry in entries:
            code, _, name = _normalize(entry).partition(" ")
            if code not in canonical:
                if not _REFERENCE.fullmatch(code):
                    errors.append(f"{location}: invalid operator code {code!r}")
                continue
            if family and code.rstrip("0123456789") != family:
                errors.append(f"{location}: {code} does not belong to family {family}")
            if catalog:
                seen = listings.setdefault(catalog, set())
                if code in seen:
                    errors.append(f"{location}: duplicate {code} in {catalog}")
                seen.add(code)
            if name != _normalize(canonical[code]):
                errors.append(
                    f"{location}: {code} is labeled {name!r}, expected {canonical[code]!r}"
                )

    for label, seen in listings.items():
        missing = canonical.keys() - seen
        if missing:
            errors.append(f"{filename}: {label} missing {', '.join(sorted(missing))}")
    return errors
