# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Check each structured operator reference in the Base120 source docs."""

from __future__ import annotations

import re
from typing import NamedTuple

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


class _Row(NamedTuple):
    entries: list[str]
    family: str | None = None
    catalog: str | None = None
    prompt_code: str | None = None


def _parse_row(line: str, domain: str | None) -> _Row | None:
    if bullet := _BULLET.fullmatch(line):
        return _Row([bullet[1]], domain, catalog="list")
    if line.startswith("|"):
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) < 3 or cells[1] not in FAMILIES:
            return None
        entries = re.split(r",\s*(?=[A-Z]+\d+\b)", cells[-1])
        return _Row(entries, family=cells[1])
    if _REFERENCE.match(line) and "|" in line:
        return _Row(line.split("|"), domain, catalog="index")
    if step := _STEP.match(line):
        prompt_code = step[1] if line.startswith("#") else None
        return _Row([f"{step[1]} {step[2]}"], prompt_code=prompt_code)
    return None


def _check_entries(
    row: _Row, location: str, canonical: dict[str, str], listings: dict[str, set[str]]
) -> list[str]:
    errors: list[str] = []
    for entry in row.entries:
        code, _, name = _normalize(entry).partition(" ")
        if code not in canonical:
            if not _REFERENCE.fullmatch(code):
                errors.append(f"{location}: invalid operator code {code!r}")
            continue
        if row.family and code.rstrip("0123456789") != row.family:
            errors.append(f"{location}: {code} does not belong to family {row.family}")
        # Examples may repeat a code. Within each catalog it must occur once.
        if row.catalog:
            seen = listings.setdefault(row.catalog, set())
            if code in seen:
                errors.append(f"{location}: duplicate {code} in {row.catalog}")
            seen.add(code)
        if name != _normalize(canonical[code]):
            errors.append(
                f"{location}: {code} is labeled {name!r}, expected {canonical[code]!r}"
            )
    return errors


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
        row = _parse_row(line, domain)
        if row is None:
            continue
        if row.prompt_code:
            call = _PROMPT.match(lines[number]) if number < len(lines) else None
            if not call or call[1] != row.prompt_code:
                errors.append(
                    f"{location}: expected a prompt for {row.prompt_code} on the next line"
                )
        errors.extend(_check_entries(row, location, canonical, listings))

    for label, seen in listings.items():
        missing = canonical.keys() - seen
        if missing:
            errors.append(f"{filename}: {label} missing {', '.join(sorted(missing))}")
    return errors
