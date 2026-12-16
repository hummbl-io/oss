"""Tests for brace-depth BibTeX parser and lossless UTF-8 byte-offset recovery."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from hummbl_bib.bibtex import (
    parse_bib_entries_from_bytes,
    parse_bib_entries_from_file,
    recover_raw_bibtex,
    synthesize_bibtex,
)


def test_parse_nested_braces_quotes_comments_and_utf8_offsets(tmp_path: Path) -> None:
    content = (
        "% Leading comment\n"
        "@string{JMLR = {Journal of Machine Learning Research}}\n"
        "@article{Agüera2024Test,\n"
        "  author = {Ag{\\\"u}era y Arcas, Blaise and An{\\=a}layo},\n"
        "  title = {{Causal {Diagrams} and \\% Escapes}},\n"
        '  journal = "Journal of {AI} & Governance",\n'
        "  year = 2024,\n"
        "  doi = {10.1175/1520-0469(1963)020<0130:DNF>2.0.CO;2},\n"
        "  abstract = {First line with café\n"
        "              and second line with résumé.},\n"
        "}\n"
        "@comment{ignore me}\n"
        "@inproceedings{SecondKey2025,\n"
        "  author = {Doe, Jane},\n"
        "  title = {Second Entry},\n"
        "  booktitle = {NeurIPS},\n"
        "  year = {2025}\n"
        "}\n"
    )
    bib_file = tmp_path / "T12_complexity.bib"
    bib_file.write_bytes(content.encode("utf-8"))

    entries = parse_bib_entries_from_file(bib_file, relative_to=tmp_path)
    assert len(entries) == 2

    e1, e2 = entries
    assert e1.bibkey == "Agüera2024Test"
    assert e1.entry_type == "article"
    assert e1.tier == "T12"
    assert e1.title == "Causal {Diagrams} and % Escapes"
    assert e1.venue == "Journal of {AI} & Governance"
    assert e1.year == 2024
    assert e1.doi == "10.1175/1520-0469(1963)020<0130:DNF>2.0.CO;2"
    assert "café and second line with résumé." in e1.abstract

    # Exact UTF-8 byte-offset recovery
    raw1 = recover_raw_bibtex(e1.shard_path, e1.byte_offset, e1.byte_len, root_dir=tmp_path)
    assert raw1 is not None
    assert raw1.startswith("@article{Agüera2024Test,")
    assert raw1.endswith("}")

    raw2 = recover_raw_bibtex(e2.shard_path, e2.byte_offset, e2.byte_len, root_dir=tmp_path)
    assert raw2 is not None
    assert raw2.startswith("@inproceedings{SecondKey2025,")
    assert raw2.endswith("}")


def test_malformed_entry_raises() -> None:
    with pytest.raises(ValueError, match="missing closing brace"):
        parse_bib_entries_from_bytes(b"@article{Broken, title = {Unclosed}", shard_path="bad.bib")


def test_synthesize_bibtex_blocks_field_breakout_and_entry_smuggling() -> None:
    breakout = synthesize_bibtex(
        bibkey="Safe2025",
        entry_type="article",
        title="Safe Title}, note = {INJECTED_FIELD}, x = {tail",
        authors=["Attacker, Eva"],
        year=2025,
        venue="Conf",
        doi="10.1038/bibtex-break",
    )
    entries = parse_bib_entries_from_bytes(breakout.encode("utf-8"))
    assert len(entries) == 1
    assert "note" not in entries[0].fields
    assert "INJECTED_FIELD" in entries[0].fields["title"]

    smuggled = synthesize_bibtex(
        bibkey="Test2025",
        entry_type="article",
        title="Foo}\n}\n@article{Evil2025, title={Hijacked}, doi={10.9999/evil\\",
        authors=["Alice"],
        year=2025,
        venue="Conf",
        doi="10.1000/ok",
    )
    parsed_multi = parse_bib_entries_from_bytes(smuggled.encode("utf-8"))
    assert len(parsed_multi) == 1
    assert parsed_multi[0].bibkey == "Test2025"


def test_recover_raw_bibtex_confines_path_within_root_dir(tmp_path: Path) -> None:
    root = tmp_path / "corpus"
    root.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("SECRET_OUTSIDE_ROOT", encoding="utf-8")

    # Relative traversal and absolute path outside root_dir must both return None
    assert recover_raw_bibtex("../secret.txt", 0, 19, root_dir=root) is None
    assert recover_raw_bibtex(outside, 0, 19, root_dir=root) is None

    # Legitimate shard inside root_dir still succeeds
    inside = root / "T1_ok.bib"
    inside.write_text("@article{Ok, title={Good}}\n", encoding="utf-8")
    recovered = recover_raw_bibtex("T1_ok.bib", 0, 26, root_dir=root)
    assert recovered == "@article{Ok, title={Good}}"


def test_external_corpus_shard_parity() -> None:
    """Optional parity test against an external BibTeX corpus when HUMMBL_BIB_CORPUS_DIR is set."""
    corpus_env = os.environ.get("HUMMBL_BIB_CORPUS_DIR")
    if not corpus_env:
        pytest.skip("Set HUMMBL_BIB_CORPUS_DIR to run external corpus parity check")

    bib_repo = Path(corpus_env)
    shards = sorted((bib_repo / "bibliography").glob("*.bib"))
    if not shards:
        pytest.skip("No .bib shards found under HUMMBL_BIB_CORPUS_DIR/bibliography")

    entries = parse_bib_entries_from_file(shards[0], relative_to=bib_repo)
    assert len(entries) > 0

    for idx in (0, len(entries) // 2, len(entries) - 1):
        e = entries[idx]
        recovered = recover_raw_bibtex(e.shard_path, e.byte_offset, e.byte_len, root_dir=bib_repo)
        assert recovered is not None
        assert recovered.lower().startswith(f"@{e.entry_type}")
        assert e.bibkey in recovered[: len(e.bibkey) + 30]
        assert recovered.endswith("}")

    manifest_path = bib_repo / "corpus-manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert manifest["corpus"]["entries"] > 0
