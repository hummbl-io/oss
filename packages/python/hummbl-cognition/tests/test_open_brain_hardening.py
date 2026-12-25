"""Regression tests for Open Brain hardening across MCP, retriever, server, indexer, client, and models."""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from hummbl_cognition import client as client_mod
from hummbl_cognition import indexer as indexer_mod
from hummbl_cognition import mcp_server
from hummbl_cognition.indexer import BM25Index
from hummbl_cognition.models import VALID_VENDORS, LedgerEntry
from hummbl_cognition.retriever import (
    OpenBrainRetriever,
    _resolve_state_dirs,
    clear_memory_md_cache,
)
from hummbl_cognition.server import OpenBrainState


def _entry(content: str, **overrides) -> LedgerEntry:
    kwargs = dict(
        agent="tester",
        vendor="google",
        model="test-model",
        entry_type="discovery",
        scope="project",
        content=content,
    )
    kwargs.update(overrides)
    return LedgerEntry.create(**kwargs)


def _write_entries(path: Path, entries: list[LedgerEntry]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for e in entries:
            fh.write(e.to_jsonl() + "\n")
    return path


class TestMCPReindexAndPost:
    def test_mcp_reindex_preserves_metadata_built_at_and_retrieval_counts(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        ledger = tmp_path / "ledger.jsonl"
        index = tmp_path / "index.json"
        e1 = _entry("quantum decoherence benchmark study", tags=("physics",))
        e2 = _entry("symbolic integration algebra note", tags=("math",))
        _write_entries(ledger, [e1, e2])

        monkeypatch.setattr(mcp_server, "LEDGER_DIR", tmp_path)
        monkeypatch.setattr(mcp_server, "LEDGER_FILE", ledger)
        monkeypatch.setattr(mcp_server, "INDEX_FILE", index)
        monkeypatch.setattr(mcp_server, "_indexer", None)
        monkeypatch.setattr(mcp_server, "_index_dirty", True)

        # Seed existing stigmergic count on prior in-memory indexer
        prior = BM25Index(str(index))
        prior.record_retrieval(e1.id, timestamp="2026-07-13T10:00:00Z")
        monkeypatch.setattr(mcp_server, "_indexer", prior)

        res = mcp_server.handle_tool("reindex", {})
        assert res["reindexed"] is True
        assert res["entries_indexed"] == 2
        assert res["built_at"].endswith("Z")
        assert mcp_server._index_dirty is False

        # Persisted file must reload with real CLP IDs, full doc_meta, and valid built_at
        reloaded = BM25Index(str(index))
        assert reloaded.load(index) is True
        assert reloaded.built_at == res["built_at"]
        assert set(reloaded.doc_meta) == {e1.id, e2.id}
        assert "0" not in reloaded.doc_meta
        assert reloaded.retrieval_counts.get(e1.id) == 1

        # Search immediately returns hits via MCP
        hits = mcp_server.handle_tool("ledger_search", {"query": "quantum decoherence"})
        assert hits["count"] == 1
        assert hits["results"][0]["doc_id"] == e1.id
        assert hits["results"][0]["meta"]["tags"] == ["physics"]

    def test_mcp_ledger_post_optional_fields_and_dynamic_vendors(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        ledger = tmp_path / "ledger.jsonl"
        monkeypatch.setattr(mcp_server, "LEDGER_DIR", tmp_path)
        monkeypatch.setattr(mcp_server, "LEDGER_FILE", ledger)
        monkeypatch.setattr(mcp_server, "INDEX_FILE", tmp_path / "index.json")
        monkeypatch.delenv("COGNITION_VENDOR", raising=False)
        monkeypatch.delenv("COGNITION_MODEL", raising=False)

        # Missing identity error dynamically lists all VALID_VENDORS
        err = mcp_server.handle_tool(
            "ledger_post",
            {"title": "T", "content": "C", "entry_type": "discovery"},
        )
        assert "error" in err
        for vendor in VALID_VENDORS:
            assert vendor in err["error"]

        # Schema vendor description also lists all VALID_VENDORS
        post_tool = next(t for t in mcp_server.TOOLS if t["name"] == "ledger_post")
        vendor_desc = post_tool["inputSchema"]["properties"]["vendor"]["description"]
        for vendor in VALID_VENDORS:
            assert vendor in vendor_desc

        # Post with evidence, legacy UUID supersedes, and assurance_level
        legacy_uuid = "ae2cf62b-10a9-479d-85fc-fd651b1ad308"
        posted = mcp_server.handle_tool(
            "ledger_post",
            {
                "title": "Correction",
                "content": "Updated verified count",
                "entry_type": "correction",
                "agent": "tester",
                "vendor": "google",
                "model": "test-model",
                "evidence": "https://example.org/report",
                "supersedes": legacy_uuid,
                "assurance_level": "PEER",
            },
        )
        assert posted["posted"] is True
        saved = json.loads(ledger.read_text(encoding="utf-8").strip())
        assert saved["evidence"] == "https://example.org/report"
        assert saved["supersedes"] == legacy_uuid
        assert saved["assurance_level"] == "PEER"


class TestRetrieverCachingAndPaths:
    def test_memory_md_cache_reuses_unchanged_and_invalidates_on_edit(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        clear_memory_md_cache()
        home = tmp_path / "home"
        note = home / ".claude" / "projects" / "demo" / "memory" / "MEMORY.md"
        note.parent.mkdir(parents=True)
        note.write_text("alpha unique cached phrase", encoding="utf-8")

        monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
        retriever = OpenBrainRetriever(state_dir=tmp_path / "state")

        read_calls = 0
        real_read_text = Path.read_text

        def counting_read_text(self: Path, *args, **kwargs) -> str:
            nonlocal read_calls
            if self == note:
                read_calls += 1
            return real_read_text(self, *args, **kwargs)

        with patch.object(Path, "read_text", counting_read_text):
            r1 = retriever._search_memory_md("alpha cached", limit=5)
            assert len(r1) == 1
            assert read_calls == 1

            # Second search hits cache without re-reading disk
            r2 = retriever._search_memory_md("alpha cached", limit=5)
            assert len(r2) == 1
            assert read_calls == 1

            # Mutate content + bump mtime -> cache invalidates immediately
            note.write_text("beta refreshed updated phrase", encoding="utf-8")
            st = note.stat()
            os.utime(note, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))

            r3 = retriever._search_memory_md("beta refreshed", limit=5)
            assert len(r3) == 1
            assert read_calls == 2

            r4 = retriever._search_memory_md("alpha cached", limit=5)
            assert r4 == []
            assert read_calls == 2

    def test_retrieval_log_does_not_double_nest_cognition_dir(
        self, tmp_path: Path
    ) -> None:
        cog_dir = tmp_path / "cognition"
        entry = _entry("nested cognition directory regression")
        ledger = _write_entries(cog_dir / "ledger.jsonl", [entry])

        idx = BM25Index(cog_dir / "index.json")
        idx.build(ledger_path=ledger)

        retriever = OpenBrainRetriever(state_dir=cog_dir, index=idx)
        retriever._index_loaded = True
        results = retriever.search("nested cognition", sources=["ledger"], agent="tester")
        assert len(results) == 1

        assert (cog_dir / "retrieval_log.jsonl").exists()
        assert not (cog_dir / "cognition" / "retrieval_log.jsonl").exists()

    def test_resolve_state_dirs_deduplicates_matching_paths(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        state_dir = tmp_path / "_state"
        state_dir.mkdir()
        monkeypatch.setenv("HUMMBL_COGNITION_STATE", str(state_dir))
        with patch("subprocess.check_output", return_value=str(tmp_path) + "\n"):
            resolved = _resolve_state_dirs(state_dir)
        assert len(resolved) == 1
        assert resolved[0] == state_dir


class TestServerConcurrencyAndPaths:
    def test_bus_path_avoids_double_state_nesting(self, tmp_path: Path) -> None:
        state_dir = tmp_path / "_state"
        cog_dir = state_dir / "cognition"
        _write_entries(cog_dir / "ledger.jsonl", [_entry("bus path test")])

        state = OpenBrainState(
            state_dir=state_dir,
            ledger_path=cog_dir / "ledger.jsonl",
        )
        assert Path(state.bus_path or "") == state_dir / "coordination" / "messages.tsv"

        plain_dir = tmp_path / "plain"
        plain_cog = plain_dir / "cognition"
        _write_entries(plain_cog / "ledger.jsonl", [_entry("plain bus path")])
        state2 = OpenBrainState(
            state_dir=plain_dir,
            ledger_path=plain_cog / "ledger.jsonl",
        )
        assert (
            Path(state2.bus_path or "")
            == plain_dir / "_state" / "coordination" / "messages.tsv"
        )

    def test_concurrent_reindex_is_serialized(self, tmp_path: Path) -> None:
        cog_dir = tmp_path / "cognition"
        _write_entries(cog_dir / "ledger.jsonl", [_entry("concurrency lock test")])
        state = OpenBrainState(
            state_dir=tmp_path,
            ledger_path=cog_dir / "ledger.jsonl",
        )

        active = 0
        max_active = 0
        counter_lock = threading.Lock()
        real_build = BM25Index.build

        def slow_build(self: BM25Index, ledger_path=None) -> int:
            nonlocal active, max_active
            with counter_lock:
                active += 1
                max_active = max(max_active, active)
            try:
                time.sleep(0.05)
                return real_build(self, ledger_path=ledger_path)
            finally:
                with counter_lock:
                    active -= 1

        results: list[dict] = []
        with patch.object(BM25Index, "build", slow_build):
            threads = [
                threading.Thread(target=lambda: results.append(state.reindex()))
                for _ in range(3)
            ]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=5)

        assert len(results) == 3
        assert max_active == 1


class TestIndexerSaveFastPath:
    def _build_large_index(self, n_docs: int) -> BM25Index:
        idx = BM25Index()
        for i in range(n_docs):
            idx.add_document(
                f"clp-{i:012x}",
                f"unique_token_{i} " + ("padding_word " * 20),
                metadata={"type": "discovery", "scope": "project", "content_preview": "x"},
            )
        return idx

    def test_large_index_growth_skips_full_json_parse(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        monkeypatch.setattr(indexer_mod, "_INDEX_HEADER_FAST_PATH_MIN_BYTES", 1024)
        path = tmp_path / "index.json"
        self._build_large_index(40).save(path)
        assert path.stat().st_size >= 1024

        larger = self._build_large_index(45)
        with patch.object(
            indexer_mod.json, "loads", side_effect=AssertionError("should not full-parse")
        ):
            larger.save(path)

        reloaded = BM25Index()
        assert reloaded.load(path) is True
        assert reloaded.entry_count == 45

    def test_large_index_shrink_still_refused_and_truncated_repaired(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        monkeypatch.setattr(indexer_mod, "_INDEX_HEADER_FAST_PATH_MIN_BYTES", 1024)
        path = tmp_path / "index.json"
        self._build_large_index(40).save(path)

        # Valid large file still refuses shrink
        with pytest.raises(RuntimeError, match="refusing to shrink"):
            self._build_large_index(10).save(path)

        # Truncated large file (corrupt tail) falls back to full check and allows repair
        raw = path.read_bytes()
        path.write_bytes(raw[: len(raw) // 2])
        self._build_large_index(10).save(path)
        reloaded = BM25Index()
        assert reloaded.load(path) is True
        assert reloaded.entry_count == 10

    def test_large_foreign_schema_still_refused(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        monkeypatch.setattr(indexer_mod, "_INDEX_HEADER_FAST_PATH_MIN_BYTES", 1024)
        path = tmp_path / "index.json"
        foreign = {"docs": {f"k{i}": "x" * 40 for i in range(40)}, "n_docs": 40}
        path.write_text(json.dumps(foreign), encoding="utf-8")
        assert path.stat().st_size >= 1024

        with pytest.raises(RuntimeError, match="unrecognized schema"):
            self._build_large_index(50).save(path)


class TestClientAndModelsParity:
    def test_client_cli_accepts_all_ten_memory_pools(self) -> None:
        all_pools = [
            "ledger",
            "bus",
            "briefings",
            "findings",
            "session",
            "memory_md",
            "bibliography",
            "closeouts",
            "handoffs",
            "aar",
        ]
        with patch.object(client_mod.OpenBrainClient, "search", return_value=[]) as search:
            rc = client_mod.main(["search", "test query", "--sources", *all_pools])
        assert rc == 0
        search.assert_called_once()
        assert search.call_args.kwargs["sources"] == all_pools

    def test_models_supersedes_accepts_legacy_uuid_and_thoth_ids(self) -> None:
        legacy_uuid = "ae2cf62b-10a9-479d-85fc-fd651b1ad308"
        e_uuid = _entry("corrects legacy uuid", supersedes=legacy_uuid)
        assert e_uuid.supersedes == legacy_uuid

        e_thoth = _entry("corrects legacy thoth", supersedes="thoth-legacy-01")
        assert e_thoth.supersedes == "thoth-legacy-01"

        with pytest.raises(ValueError, match="supersedes"):
            _entry("invalid supersede target", supersedes="not-a-valid-id")
