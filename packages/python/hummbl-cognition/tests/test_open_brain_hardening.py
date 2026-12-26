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
from hummbl_cognition import mcp_server
from hummbl_cognition import retriever as retriever_mod
from hummbl_cognition.indexer import BM25Index
from hummbl_cognition.models import VALID_VENDORS, LedgerEntry, _is_valid_id
from hummbl_cognition.retriever import (
    OpenBrainRetriever,
    _iter_store_memory_entries,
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

    def test_mcp_first_call_reindex_preserves_disk_counters_and_repairs_corrupt(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        ledger = tmp_path / "ledger.jsonl"
        index = tmp_path / "index.json"
        e1 = _entry("first call reindex persisted history")
        _write_entries(ledger, [e1])

        seed = BM25Index(str(index))
        seed.build(ledger_path=str(ledger))
        seed.record_retrieval(e1.id, timestamp="2026-10-01T12:00:00Z")
        seed.record_retrieval(e1.id, timestamp="2026-10-02T12:00:00Z")
        seed.save(str(index))

        monkeypatch.setattr(mcp_server, "LEDGER_DIR", tmp_path)
        monkeypatch.setattr(mcp_server, "LEDGER_FILE", ledger)
        monkeypatch.setattr(mcp_server, "INDEX_FILE", index)
        monkeypatch.setattr(mcp_server, "_indexer", None)

        res = mcp_server.handle_tool("reindex", {})
        assert res["reindexed"] is True
        reloaded = BM25Index(str(index))
        assert reloaded.load(index) is True
        assert reloaded.retrieval_counts.get(e1.id) == 2
        assert reloaded.retrieval_last_at.get(e1.id) == "2026-10-02T12:00:00Z"

        # Corrupt index on disk must still rebuild cleanly when _indexer is None
        index.write_text("{not valid json", encoding="utf-8")
        monkeypatch.setattr(mcp_server, "_indexer", None)
        repaired = mcp_server.handle_tool("reindex", {})
        assert repaired["reindexed"] is True
        assert repaired["entries_indexed"] == 1

    def test_mcp_reindex_skips_non_string_content_record(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        ledger = tmp_path / "ledger.jsonl"
        index = tmp_path / "index.json"
        good = _entry("healthy record survives malformed sibling")
        bad = good.to_dict()
        bad["id"] = "clp-deadbeef0001"
        bad["content"] = 123
        with open(ledger, "w", encoding="utf-8") as fh:
            fh.write(good.to_jsonl() + "\n")
            fh.write(json.dumps(bad) + "\n")

        monkeypatch.setattr(mcp_server, "LEDGER_DIR", tmp_path)
        monkeypatch.setattr(mcp_server, "LEDGER_FILE", ledger)
        monkeypatch.setattr(mcp_server, "INDEX_FILE", index)
        monkeypatch.setattr(mcp_server, "_indexer", None)

        res = mcp_server.handle_tool("reindex", {})
        assert res["reindexed"] is True
        assert res["entries_indexed"] == 1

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
        real_reader = retriever_mod._read_verified_memory_text

        def counting_reader(resolved: Path, root_resolved: Path, stat_sig) -> str | None:
            nonlocal read_calls
            if resolved == note.resolve():
                read_calls += 1
            return real_reader(resolved, root_resolved, stat_sig)

        with patch.object(retriever_mod, "_read_verified_memory_text", counting_reader):
            r1 = retriever._search_memory_md("alpha cached", limit=5)
            assert len(r1) == 1
            assert read_calls == 1

            # Second search hits cache without re-reading disk
            r2 = retriever._search_memory_md("alpha cached", limit=5)
            assert len(r2) == 1
            assert read_calls == 1

            # Mutate content + bump mtime -> cache invalidates and supersedes prior entry
            note.write_text("beta refreshed updated phrase", encoding="utf-8")
            st = note.stat()
            os.utime(note, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))

            r3 = retriever._search_memory_md("beta refreshed", limit=5)
            assert len(r3) == 1
            assert read_calls == 2
            assert len(retriever_mod._MEMORY_MD_FILE_CACHE) == 1

            # Atomic replacement preserving exact mtime and size still invalidates
            # via inode/ctime identity change
            orig_st = note.stat()
            tmp_replace = note.with_suffix(".tmp")
            replacement_text = "gamma atomically swapped text"
            assert len(replacement_text) == len("beta refreshed updated phrase")
            tmp_replace.write_text(replacement_text, encoding="utf-8")
            os.utime(tmp_replace, ns=(orig_st.st_atime_ns, orig_st.st_mtime_ns))
            os.replace(tmp_replace, note)

            r4 = retriever._search_memory_md("gamma atomically", limit=5)
            assert len(r4) == 1
            assert read_calls == 3
            assert len(retriever_mod._MEMORY_MD_FILE_CACHE) == 1

            r5 = retriever._search_memory_md("alpha cached", limit=5)
            assert r5 == []
            assert read_calls == 3

    def test_memory_md_cache_respects_byte_budget(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        clear_memory_md_cache()
        monkeypatch.setattr(retriever_mod, "_MEMORY_MD_CACHE_MAX_BYTES", 120)
        root = tmp_path / "notes"
        root.mkdir()
        root_resolved = root.resolve()

        for i in range(4):
            f = root / f"note_{i}.md"
            f.write_text(f"token_{i} " + ("x" * 50), encoding="utf-8")
            st = f.stat()
            res = retriever_mod._read_cached_memory_file(
                f, f.resolve(), retriever_mod._stat_signature(st), root_resolved
            )
            assert res is not None

        assert retriever_mod._MEMORY_MD_CACHE_BYTES <= 120
        assert len(retriever_mod._MEMORY_MD_FILE_CACHE) <= 2

    def test_store_memory_entries_blocks_symlink_swap_toctou(
        self, tmp_path: Path
    ) -> None:
        home = tmp_path / "home"
        store = home / ".codex" / "memories"
        sub = store / "nested"
        sub.mkdir(parents=True)
        in_root = sub / "ok.md"
        in_root.write_text("in root secret safe", encoding="utf-8")
        flat_ok = store / "flat.md"
        flat_ok.write_text("flat safe note", encoding="utf-8")

        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "nested").mkdir()
        (outside / "nested" / "leak.md").write_text("leaked recursive", encoding="utf-8")
        (outside / "leak.md").write_text("leaked flat", encoding="utf-8")

        # Verify in-root notes remain discoverable
        rec_entries = _iter_store_memory_entries(store, "**/*.md", boundary=home)
        assert {r for _, r, _, _ in rec_entries} == {in_root.resolve(), flat_ok.resolve()}

        # Simulate TOCTOU: os.scandir yields entries pointing outside root_resolved
        real_scandir = os.scandir

        def swapped_scandir(path):
            p = Path(path)
            if p == store.resolve():
                return real_scandir(outside)
            return real_scandir(path)

        with patch.object(retriever_mod.os, "scandir", side_effect=swapped_scandir):
            assert _iter_store_memory_entries(store, "**/*.md", boundary=home) == []
            assert _iter_store_memory_entries(store, "*.md", boundary=home) == []

    def test_resolve_state_dirs_tolerates_symlink_loop_runtime_error(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        valid_state = tmp_path / "_state"
        valid_state.mkdir()
        loop_state = tmp_path / "loop_state"
        monkeypatch.setenv("HUMMBL_COGNITION_STATE", str(loop_state))

        real_resolve = Path.resolve

        def looping_resolve(self: Path, *args, **kwargs) -> Path:
            if self == loop_state:
                raise RuntimeError("Symlink loop from loop_state")
            return real_resolve(self, *args, **kwargs)

        with patch.object(Path, "resolve", looping_resolve), patch(
            "subprocess.check_output", return_value=""
        ):
            resolved = _resolve_state_dirs(valid_state)
        assert valid_state in resolved
        assert loop_state in resolved

    def test_aliased_state_dirs_preserve_distinct_sibling_pools(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        proj_root = tmp_path / "project"
        proj_state = proj_root / "_state"
        proj_state.mkdir(parents=True)
        proj_brief = proj_root / "state" / "briefings"
        proj_brief.mkdir(parents=True)
        (proj_brief / "2026-12-25.md").write_text(
            "project sibling briefing sentinel", encoding="utf-8"
        )
        proj_sess = proj_root / "state" / "cognition" / "session-claims"
        proj_sess.mkdir(parents=True)
        (proj_sess / "claim.md").write_text(
            "project sibling session sentinel", encoding="utf-8"
        )

        alias_root = tmp_path / "alias"
        alias_state = alias_root / "_state"
        alias_root.mkdir(parents=True)
        alias_brief = alias_root / "state" / "briefings"
        alias_brief.mkdir(parents=True)
        (alias_brief / "2026-12-25.md").write_text(
            "alias sibling briefing sentinel", encoding="utf-8"
        )

        real_resolve = Path.resolve

        def alias_resolve(self: Path, *args, **kwargs) -> Path:
            if self == alias_state:
                return real_resolve(proj_state, *args, **kwargs)
            return real_resolve(self, *args, **kwargs)

        monkeypatch.delenv("HUMMBL_BRIEFINGS_DIRS", raising=False)
        monkeypatch.setenv("HUMMBL_COGNITION_STATE", str(proj_state))
        with patch.object(Path, "resolve", alias_resolve), patch(
            "subprocess.check_output", return_value=""
        ):
            retriever = OpenBrainRetriever(state_dir=alias_state)
            assert len(retriever.state_dirs) == 1
            assert len(retriever._state_dir_aliases) == 2

            brief_hits = retriever.search(
                "sibling briefing sentinel", sources=["briefings"], limit=10
            )
            brief_contents = " ".join(r.content for r in brief_hits)
            assert "project sibling briefing" in brief_contents
            assert "alias sibling briefing" in brief_contents

            sess_hits = retriever.search(
                "project sibling session sentinel", sources=["session"], limit=10
            )
            assert any("project sibling session" in r.content for r in sess_hits)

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

    def test_state_dir_only_aligns_ledger_and_index(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        other_ledger = _write_entries(
            tmp_path / "other" / "ledger.jsonl",
            [_entry("unrelated default ledger entry one"), _entry("unrelated two")],
        )
        monkeypatch.setenv("COGNITION_LEDGER", str(other_ledger))

        state_dir = tmp_path / "isolated_state"
        expected_ledger = _write_entries(
            state_dir / "cognition" / "ledger.jsonl",
            [_entry("isolated state ledger entry")],
        )
        state = OpenBrainState(state_dir=state_dir)
        assert Path(state.ledger_path or "") == expected_ledger
        assert state._index_path == state_dir / "cognition" / "index.json"
        assert state.index.total_docs == 1

    def test_ledger_only_honors_cognition_index_env_before_sibling(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        ledger = _write_entries(
            tmp_path / "ro_ledger" / "ledger.jsonl",
            [_entry("ledger only index env test")],
        )
        custom_index = tmp_path / "writable_idx" / "custom_index.json"
        monkeypatch.setenv("COGNITION_INDEX", str(custom_index))
        state = OpenBrainState(ledger_path=ledger)
        assert state._index_path == custom_index
        assert custom_index.exists()

        monkeypatch.delenv("COGNITION_INDEX", raising=False)
        state2 = OpenBrainState(ledger_path=ledger)
        assert state2._index_path == ledger.parent / "index.json"

    def test_concurrent_retrieval_updates_do_not_abort_reindex(
        self, tmp_path: Path
    ) -> None:
        cog_dir = tmp_path / "cognition"
        entries = [_entry(f"concurrent retrieval doc {i}") for i in range(5)]
        _write_entries(cog_dir / "ledger.jsonl", entries)
        state = OpenBrainState(
            state_dir=tmp_path,
            ledger_path=cog_dir / "ledger.jsonl",
        )

        stop = threading.Event()
        errors: list[Exception] = []

        def writer() -> None:
            counter = 0
            while not stop.is_set() and counter < 2000:
                try:
                    state.index.record_retrieval(f"clp-{counter:012x}")
                    counter += 1
                    time.sleep(0.0002)
                except Exception as exc:  # pragma: no cover
                    errors.append(exc)
                    return

        t = threading.Thread(target=writer)
        t.start()
        try:
            for _ in range(5):
                state.reindex()
        finally:
            stop.set()
            t.join(timeout=5)

        assert errors == []
        assert len(state.index.retrieval_counts) > 0

    def test_startup_preserves_persisted_state_dir_retrieval_statistics(
        self, tmp_path: Path
    ) -> None:
        state_dir = tmp_path / "state"
        cog_dir = state_dir / "cognition"
        entry = _entry("persisted retrieval counter survival")
        ledger = _write_entries(cog_dir / "ledger.jsonl", [entry])
        index_path = cog_dir / "index.json"

        initial = BM25Index(index_path)
        assert initial.build(ledger_path=ledger) == 1
        initial.record_retrieval(entry.id)
        initial.save(index_path)
        assert initial.retrieval_counts[entry.id] == 1

        # Cold server startup must retain existing persisted stats in memory and on disk.
        state = OpenBrainState(state_dir=state_dir)
        assert state.index.retrieval_counts.get(entry.id) == 1
        assert entry.id in state.index.retrieval_last_at

        reloaded = BM25Index()
        assert reloaded.load(index_path) is True
        assert reloaded.retrieval_counts.get(entry.id) == 1
        assert reloaded.retrieval_last_at.get(entry.id) == initial.retrieval_last_at[entry.id]

    def test_concurrent_ledger_append_during_reindex_reports_not_fresh(
        self, tmp_path: Path
    ) -> None:
        state_dir = tmp_path / "state"
        cog_dir = state_dir / "cognition"
        first = _entry("first ledger entry before concurrent append")
        second = _entry("second ledger entry appended mid rebuild")
        ledger = _write_entries(cog_dir / "ledger.jsonl", [first])
        state = OpenBrainState(state_dir=state_dir)
        assert state.status()["index"]["ledger_fresh"] is True

        real_build = BM25Index.build
        appended = False

        def build_with_concurrent_append(self_idx: BM25Index, *args, **kwargs) -> int:
            nonlocal appended
            count = real_build(self_idx, *args, **kwargs)
            if not appended:
                appended = True
                with ledger.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(second.to_dict()) + "\n")
            return count

        with patch.object(BM25Index, "build", build_with_concurrent_append):
            count = state._reindex()

        assert count == 1
        assert state.status()["index"]["ledger_fresh"] is False

        # A subsequent clean reindex picks up both entries and restores freshness.
        assert state._reindex() == 2
        assert state.status()["index"]["ledger_fresh"] is True


class TestIndexerSaveIntegrity:
    def _build_large_index(self, n_docs: int) -> BM25Index:
        idx = BM25Index()
        for i in range(n_docs):
            idx.add_document(
                f"clp-{i:012x}",
                f"unique_token_{i} " + ("padding_word " * 20),
                metadata={"type": "discovery", "scope": "project", "content_preview": "x"},
            )
        return idx

    def test_duplicate_top_level_stats_key_does_not_bypass_anti_shrink(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "index.json"
        padding = "x" * 70_000
        raw = (
            '{"stats":{"entry_count":1},"inverted_index":{},'
            f'"pad":"{padding}",'
            '"stats":{"entry_count":100}}'
        )
        path.write_text(raw, encoding="utf-8")
        assert path.stat().st_size > 65_536

        with pytest.raises(RuntimeError, match="refusing to shrink"):
            self._build_large_index(2).save(path)

    def test_large_index_shrink_refused_and_truncated_repaired(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "index.json"
        self._build_large_index(40).save(path)

        # Valid large file still refuses shrink
        with pytest.raises(RuntimeError, match="refusing to shrink"):
            self._build_large_index(10).save(path)

        # Truncated large file (corrupt tail) allows repair
        raw = path.read_bytes()
        path.write_bytes(raw[: len(raw) // 2])
        self._build_large_index(10).save(path)
        reloaded = BM25Index()
        assert reloaded.load(path) is True
        assert reloaded.entry_count == 10

    def test_large_foreign_schema_refused(self, tmp_path: Path) -> None:
        path = tmp_path / "index.json"
        foreign = {"docs": {f"k{i}": "x" * 40 for i in range(40)}, "n_docs": 40}
        path.write_text(json.dumps(foreign), encoding="utf-8")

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

        # Malformed UUID-shaped supersedes (non-hex 'g') must be rejected while
        # preserving legacy _is_valid_id compatibility for historical entries.
        bad_uuid = "ae2cf62b-10a9-479d-85fc-fd651b1ad30g"
        assert _is_valid_id(bad_uuid) is True
        with pytest.raises(ValueError, match="supersedes"):
            _entry("invalid uuid supersede target", supersedes=bad_uuid)

        # Malformed field types raise ValueError rather than TypeError
        bad_payload = _entry("good").to_dict()
        bad_payload["content"] = 123
        with pytest.raises(ValueError, match="Content must be a string"):
            LedgerEntry.from_dict(bad_payload)
