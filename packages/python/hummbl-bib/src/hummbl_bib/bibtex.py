"""Brace-depth state-machine BibTeX parser with lossless UTF-8 byte-offset tracking.

Maintains semantic parity with `hummbl-bibliography/toolkit/src/build-scientific-grounding.js`
(`parseBibEntriesFromFile`) while using C-speed regex brace scanning (20x+ faster than
per-character Python loops across 623+ MB corpora) and exact `(byte_offset, byte_len)` tracking.
"""

from __future__ import annotations

import re
from pathlib import Path

from hummbl_bib.models import BibEntry

_HEADER_RE = re.compile(r"@([A-Za-z][A-Za-z0-9_-]*)\s*\{")
_FIELD_NAME_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
_BRACE_RE = re.compile(r"[{}]")
_QUOTE_RE = re.compile(r'"')
_SKIP_WS_COMMA_RE = re.compile(r"[\s,]*")
_SKIP_WS_RE = re.compile(r"\s*")
_ESCAPE_RE = re.compile(r"\\([{}%_#&$])")
_WS_RE = re.compile(r"\s+")
_TIER_RE = re.compile(r"^(T\d+)_")
_BIB_TYPE_RE = re.compile(r"[^A-Za-z]")
_BIB_KEY_RE = re.compile(r"[^A-Za-z0-9_.:/-]")
_BIB_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")


def derive_tier_from_filename(filename: str) -> str:
    """Derive canonical tier tag (e.g., 'T7') from a shard filename."""
    match = _TIER_RE.match(Path(filename).name)
    return match.group(1) if match else ""


def _is_escaped(text: str, index: int) -> bool:
    if index <= 0 or text[index - 1] != "\\":
        return False
    escapes = 1
    cursor = index - 2
    while cursor >= 0 and text[cursor] == "\\":
        escapes += 1
        cursor -= 1
    return (escapes & 1) == 1


def _has_balanced_braces(value: str) -> bool:
    depth = 0
    for m in _BRACE_RE.finditer(value):
        pos = m.start()
        if _is_escaped(value, pos):
            continue
        if value[pos] == "{":
            depth += 1
        else:
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


def normalize_text_value(value: str) -> str:
    """Normalize a BibTeX field value identically to build-scientific-grounding.js."""
    text = value.strip()
    if not text:
        return ""
    while len(text) > 1:
        first, last = text[0], text[-1]
        if first == "{" and last == "}" and _has_balanced_braces(text[1:-1]):
            text = text[1:-1].strip()
            continue
        if first == '"' and last == '"':
            text = text[1:-1].strip()
            continue
        break
    if "\n" in text or "\r" in text or "\t" in text or "  " in text:
        text = _WS_RE.sub(" ", text)
    if "\\" in text:
        text = _ESCAPE_RE.sub(r"\1", text)
    return text.strip()


def _find_matching_brace(source: str, open_index: int) -> int:
    """Find the index of the '}' matching the '{' at open_index using C-speed regex."""
    depth = 0
    for m in _BRACE_RE.finditer(source, open_index):
        pos = m.start()
        if _is_escaped(source, pos):
            continue
        if source[pos] == "{":
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                return pos
    return -1


def _read_bib_value(source: str, start: int) -> tuple[str, int]:
    n = len(source)
    ws = _SKIP_WS_RE.match(source, start)
    i = ws.end() if ws is not None else start
    if i >= n:
        return ("", i)

    val_start = i
    first = source[i]
    if first == "{":
        close_idx = _find_matching_brace(source, i)
        if close_idx < 0:
            raise ValueError(
                f'Malformed brace-delimited field while parsing "{source[start : start + 80]}..."'
            )
        return (source[val_start : close_idx + 1], close_idx + 1)

    if first == '"':
        for m in _QUOTE_RE.finditer(source, i + 1):
            pos = m.start()
            if not _is_escaped(source, pos):
                return (source[val_start : pos + 1], pos + 1)
        raise ValueError(
            f'Malformed quote-delimited field while parsing "{source[start : start + 80]}..."'
        )

    comma = source.find(",", i)
    end = n if comma < 0 else comma
    return (source[val_start:end].strip(), end)


def parse_bib_fields(body: str) -> dict[str, str]:
    """Parse key = value pairs from the interior of a BibTeX entry."""
    fields: dict[str, str] = {}
    cursor = 0
    n = len(body)

    while cursor < n:
        m_skip = _SKIP_WS_COMMA_RE.match(body, cursor)
        if m_skip is not None:
            cursor = m_skip.end()
        if cursor >= n:
            break
        if body[cursor] == "%":
            next_nl = body.find("\n", cursor)
            cursor = n if next_nl < 0 else next_nl + 1
            continue

        name_match = _FIELD_NAME_RE.match(body, cursor)
        if not name_match:
            cursor += 1
            continue

        name = name_match.group(0)
        cursor = name_match.end()
        m_ws = _SKIP_WS_RE.match(body, cursor)
        if m_ws is not None:
            cursor = m_ws.end()
        if cursor >= n or body[cursor] != "=":
            cursor += 1
            continue

        cursor += 1
        raw_val, cursor = _read_bib_value(body, cursor)
        fields[name.lower()] = normalize_text_value(raw_val)

        while cursor < n and body[cursor] != ",":
            if body[cursor] == "\n" or not body[cursor].isspace():
                break
            cursor += 1
        if cursor < n and body[cursor] == ",":
            cursor += 1

    return fields


def parse_bib_entries_from_bytes(
    raw_bytes: bytes,
    shard_path: str = "",
    tier: str = "",
    require_title: bool = False,
) -> list[BibEntry]:
    """Parse all BibTeX entries from raw UTF-8 bytes with exact byte offsets."""
    raw = raw_bytes.decode("utf-8")
    is_ascii = len(raw) == len(raw_bytes)
    entries: list[BibEntry] = []

    pos = 0
    prev_char = 0
    byte_cursor = 0

    def _to_byte_offset(char_idx: int) -> int:
        nonlocal prev_char, byte_cursor
        if is_ascii:
            return char_idx
        if char_idx >= prev_char:
            byte_cursor += len(raw[prev_char:char_idx].encode("utf-8"))
        else:
            byte_cursor -= len(raw[char_idx:prev_char].encode("utf-8"))
        prev_char = char_idx
        return byte_cursor

    derived_tier = tier or derive_tier_from_filename(shard_path)

    while True:
        header_match = _HEADER_RE.search(raw, pos)
        if header_match is None:
            break

        entry_start = header_match.start()
        entry_type = header_match.group(1).lower()
        open_index = header_match.end() - 1

        close_index = _find_matching_brace(raw, open_index)
        if close_index < 0:
            raise ValueError(
                f"Malformed bibliography entry in {shard_path}: missing closing brace at char {entry_start}"
            )

        pos = close_index + 1
        if entry_type in {"comment", "string", "preamble"}:
            continue

        comma_index = raw.find(",", open_index + 1, close_index)
        if comma_index < 0:
            raise ValueError(
                f"Malformed bibliography entry in {shard_path}: missing key delimiter"
            )

        bibkey = raw[open_index + 1 : comma_index].strip()
        if not bibkey:
            raise ValueError(f"Malformed bibliography entry in {shard_path}: empty citation key")

        body = raw[comma_index + 1 : close_index]
        fields = parse_bib_fields(body)
        if require_title and "title" not in fields:
            raise ValueError(
                f'Malformed bibliography entry "{bibkey}" in {shard_path}: missing title'
            )

        b_start = _to_byte_offset(entry_start)
        b_end = _to_byte_offset(close_index + 1)

        entries.append(
            BibEntry(
                bibkey=bibkey,
                entry_type=entry_type,
                fields=fields,
                shard_path=shard_path,
                tier=derived_tier,
                byte_offset=b_start,
                byte_len=b_end - b_start,
            )
        )

    return entries


def parse_bib_entries_from_file(
    file_path: str | Path,
    relative_to: str | Path | None = None,
    require_title: bool = False,
) -> list[BibEntry]:
    """Parse a `.bib` file from disk with exact byte-offset tracking."""
    p = Path(file_path)
    raw_bytes = p.read_bytes()
    if relative_to is not None:
        try:
            shard_rel = p.resolve().relative_to(Path(relative_to).resolve()).as_posix()
        except ValueError:
            shard_rel = p.as_posix()
    else:
        shard_rel = p.as_posix()
    return parse_bib_entries_from_bytes(
        raw_bytes,
        shard_path=shard_rel,
        tier=derive_tier_from_filename(p.name),
        require_title=require_title,
    )


def recover_raw_bibtex(
    shard_path: str | Path,
    byte_offset: int,
    byte_len: int,
    root_dir: str | Path | None = None,
) -> str | None:
    """Recover lossless original BibTeX entry in O(1) via file seek."""
    if byte_len <= 0 or byte_offset < 0:
        return None
    p = Path(shard_path)
    if root_dir is not None:
        root_resolved = Path(root_dir).resolve()
        candidate = (p if p.is_absolute() else root_resolved / p).resolve()
        if not candidate.is_relative_to(root_resolved):
            return None
        p = candidate
    if not p.is_file():
        return None
    with p.open("rb") as fh:
        fh.seek(byte_offset)
        chunk = fh.read(byte_len)
    return chunk.decode("utf-8", errors="replace")


def split_bib_authors(author_field: str) -> list[str]:
    """Split a BibTeX author field on ' and '."""
    if not author_field:
        return []
    return [part.strip() for part in re.split(r"\s+and\s+", author_field) if part.strip()]


def _sanitize_bibtex_field(value: str) -> str:
    """Neutralize braces, control chars, and trailing escapes in synthesized BibTeX fields."""
    cleaned = _BIB_CTRL_RE.sub(" ", value)
    cleaned = cleaned.replace("{", "(").replace("}", ")")
    cleaned = _WS_RE.sub(" ", cleaned).strip()
    return cleaned.rstrip("\\").strip()


def synthesize_bibtex(
    bibkey: str,
    entry_type: str,
    title: str | None,
    authors: list[str],
    year: int | None,
    venue: str | None,
    doi: str | None,
    abstract: str | None = None,
) -> str:
    """Synthesize a clean BibTeX string when raw shard recovery is unavailable (e.g., L2 hits)."""
    safe_type = _BIB_TYPE_RE.sub("", entry_type).lower() or "misc"
    safe_key = _BIB_KEY_RE.sub("", bibkey) or "unknown"
    lines = [f"@{safe_type}{{{safe_key},"]
    if title:
        lines.append(f"  title = {{{_sanitize_bibtex_field(title)}}},")
    if authors:
        safe_authors = [_sanitize_bibtex_field(a) for a in authors if a.strip()]
        if safe_authors:
            lines.append(f"  author = {{{' and '.join(safe_authors)}}},")
    if year is not None:
        lines.append(f"  year = {{{int(year)}}},")
    if venue:
        venue_key = "booktitle" if safe_type == "inproceedings" else "journal"
        lines.append(f"  {venue_key} = {{{_sanitize_bibtex_field(venue)}}},")
    if doi:
        lines.append(f"  doi = {{{_sanitize_bibtex_field(doi)}}},")
    if abstract:
        lines.append(f"  abstract = {{{_sanitize_bibtex_field(abstract)}}},")
    lines.append("}")
    return "\n".join(lines)
