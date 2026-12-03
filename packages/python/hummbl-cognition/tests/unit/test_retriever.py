"""Tests for hummbl_cognition.retriever -- OpenBrainRetriever.

Covers:
- MemoryResult construction and serialization
- Token estimation
- State dir resolution
- Search with token budgeting
- Ledger pool search via mocked BM25Index
- Text pool search (bus TSV, briefings)
- Findings search (autoresearch JSON)
- Session search (session-claims/session-ledgers)
- Memory MD search
- TSV message extraction
- Snippet extraction
- Source filtering
- Feedback tracking integration
- Edge cases (missing dirs, empty queries, malformed data)
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from hummbl_cognition.retriever import (
    MemoryResult,
    OpenBrainRetriever,
    _estimate_tokens,
    _extract_snippet,
    _extract_tsv_messages,
)
from hummbl_cognition.retriever import (
    _resolve_state_dirs as _resolve_state_dir,
)

# ---------------------------------------------------------------------------
# _estimate_tokens
# ---------------------------------------------------------------------------


class TestEstimateTokens:
    def test_short_string(self):
        assert _estimate_tokens("hi") == 1  # 2 chars // 4 = 0 -> max(1,0) = 1

    def test_typical_string(self):
        text = "a" * 100
        assert _estimate_tokens(text) == 25

    def test_empty_string(self):
        assert _estimate_tokens("") == 1  # max(1, 0)


# ---------------------------------------------------------------------------
# _resolve_state_dir
# ---------------------------------------------------------------------------


class TestResolveStateDir:
    def test_override_path(self, tmp_path):
        result = _resolve_state_dir(tmp_path / "custom")
        assert result[0] == tmp_path / "custom"

    def test_override_string(self):
        result = _resolve_state_dir("/some/path")
        assert result[0] == Path("/some/path")

    def test_env_var(self, monkeypatch, tmp_path):
        monkeypatch.setenv("HUMMBL_COGNITION_STATE", str(tmp_path / "env_state"))
        result = _resolve_state_dir()
        assert result[0] == tmp_path / "env_state"

    def test_git_root_fallback(self, monkeypatch, tmp_path):
        monkeypatch.delenv("HUMMBL_COGNITION_STATE", raising=False)
        # Create the _state dir so it passes the exists() check
        state_dir = tmp_path / "_state"
        state_dir.mkdir()
        with patch("subprocess.check_output", return_value=str(tmp_path) + "\n"):
            result = _resolve_state_dir()
            assert state_dir in result

    def test_no_git_fallback(self, monkeypatch):
        monkeypatch.delenv("HUMMBL_COGNITION_STATE", raising=False)
        import subprocess

        with patch(
            "subprocess.check_output",
            side_effect=subprocess.CalledProcessError(1, "git"),
        ):
            result = _resolve_state_dir()
            assert result[0] == Path("_state")


# ---------------------------------------------------------------------------
# MemoryResult
# ---------------------------------------------------------------------------


class TestMemoryResult:
    def test_basic_construction(self):
        r = MemoryResult(
            source="ledger",
            entry_id="clp-123",
            score=0.85,
            content="test content here",
            metadata={"type": "DISCOVERY"},
        )
        assert r.source == "ledger"
        assert r.entry_id == "clp-123"
        assert r.score == 0.85
        assert r.content == "test content here"
        assert r.metadata == {"type": "DISCOVERY"}
        assert r.tokens > 0

    def test_explicit_tokens(self):
        r = MemoryResult(
            source="bus",
            entry_id="bus:1",
            score=0.5,
            content="x",
            metadata={},
            tokens=42,
        )
        assert r.tokens == 42

    def test_auto_token_estimation(self):
        content = "a" * 80
        r = MemoryResult(
            source="bus",
            entry_id="bus:1",
            score=0.5,
            content=content,
            metadata={},
        )
        assert r.tokens == 20  # 80 / 4

    def test_to_dict(self):
        r = MemoryResult(
            source="findings",
            entry_id="f-1",
            score=0.12345,
            content="claim",
            metadata={"k": "v"},
            tokens=10,
        )
        d = r.to_dict()
        assert d["source"] == "findings"
        assert d["entry_id"] == "f-1"
        assert d["score"] == 0.1235  # rounded to 4 decimal places
        assert d["content"] == "claim"
        assert d["metadata"] == {"k": "v"}
        assert d["tokens"] == 10


# ---------------------------------------------------------------------------
# _extract_tsv_messages
# ---------------------------------------------------------------------------


class TestExtractTsvMessages:
    def test_basic_extraction(self):
        tsv = (
            "2026-03-01T00:00:00Z\tagent-a\tall\tSTATUS\thello world\n"
            "2026-03-02T00:00:00Z\tagent-b\tall\tSITREP\tgoodbye world\n"
        )
        result = _extract_tsv_messages(tsv)
        assert "agent-a STATUS hello world" in result
        assert "agent-b SITREP goodbye world" in result

    def test_since_filter(self):
        tsv = (
            "2026-03-01T00:00:00Z\tagent-a\tall\tSTATUS\told message\n"
            "2026-03-10T00:00:00Z\tagent-b\tall\tSITREP\tnew message\n"
        )
        result = _extract_tsv_messages(tsv, since="2026-03-05")
        assert "old message" not in result
        assert "new message" in result

    def test_malformed_lines_skipped(self):
        tsv = "incomplete\tline\n2026-03-01T00:00:00Z\ta\tb\tSTATUS\tok\n"
        result = _extract_tsv_messages(tsv)
        assert "ok" in result
        # The incomplete line should be skipped (< 5 columns)

    def test_max_lines_cap(self):
        lines = [
            f"2026-03-{i:02d}T00:00:00Z\ta\tb\tSTATUS\tmsg{i}" for i in range(1, 31)
        ]
        tsv = "\n".join(lines)
        result = _extract_tsv_messages(tsv, max_lines=5)
        # Should only get last 5
        assert "msg26" in result
        assert "msg30" in result
        assert "msg1" not in result

    def test_empty_input(self):
        assert _extract_tsv_messages("") == ""


# ---------------------------------------------------------------------------
# _extract_snippet
# ---------------------------------------------------------------------------


class TestExtractSnippet:
    def test_finds_relevant_section(self):
        text = (
            "unrelated intro " * 50
            + "important keyword section " * 5
            + "trailing " * 50
        )
        tokens = {"important", "keyword"}
        snippet = _extract_snippet(text, tokens, max_chars=200)
        assert "important" in snippet.lower() or "keyword" in snippet.lower()

    def test_short_text(self):
        text = "hello world"
        tokens = {"hello"}
        snippet = _extract_snippet(text, tokens, max_chars=500)
        assert "hello world" in snippet

    def test_ellipsis_markers(self):
        text = "prefix " * 200 + "target keyword here" + " suffix" * 200
        tokens = {"target", "keyword"}
        snippet = _extract_snippet(text, tokens, max_chars=100)
        # Should have leading ellipsis since best_pos > 0
        assert snippet.startswith("...") or "target" in snippet

    def test_empty_query_tokens(self):
        snippet = _extract_snippet("some text", set(), max_chars=100)
        # With no matching tokens, best_pos stays 0
        assert "some text" in snippet


# ---------------------------------------------------------------------------
# OpenBrainRetriever -- initialization
# ---------------------------------------------------------------------------


class TestRetrieverInit:
    def test_default_init(self, tmp_path):
        r = OpenBrainRetriever(state_dir=tmp_path)
        assert tmp_path in r.state_dirs
        assert r._index_loaded is False

    def test_custom_index(self, tmp_path):
        idx = MagicMock()
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        assert r.index is idx


# ---------------------------------------------------------------------------
# OpenBrainRetriever.ensure_index
# ---------------------------------------------------------------------------


class TestEnsureIndex:
    def test_loads_from_disk_if_exists(self, tmp_path):
        idx = MagicMock()
        idx.load.return_value = True
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        r.ensure_index()
        idx.load.assert_called_once()
        assert r._index_loaded is True

    def test_builds_if_no_saved_index(self, tmp_path):
        idx = MagicMock()
        idx.load.return_value = False
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        r.ensure_index()
        idx.build.assert_called_once()
        idx.save.assert_called_once()

    def test_save_failure_non_fatal(self, tmp_path):
        idx = MagicMock()
        idx.load.return_value = False
        idx.save.side_effect = OSError("disk full")
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        # Should not raise
        r.ensure_index()
        assert r._index_loaded is True

    def test_idempotent(self, tmp_path):
        idx = MagicMock()
        idx.load.return_value = True
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        r.ensure_index()
        r.ensure_index()
        # load only called once
        assert idx.load.call_count == 1


# ---------------------------------------------------------------------------
# OpenBrainRetriever._search_ledger
# ---------------------------------------------------------------------------


class TestSearchLedger:
    def test_returns_memory_results(self, tmp_path):
        idx = MagicMock()
        idx.load.return_value = True
        idx.search.return_value = [
            {
                "id": "clp-001",
                "score": 2.5,
                "meta": {
                    "content_preview": "some discovery",
                    "type": "DISCOVERY",
                    "scope": "project",
                    "agent": "claude",
                    "timestamp": "2026-03-01T00:00:00Z",
                    "confidence": 0.9,
                    "tags": ["ai"],
                },
            },
        ]
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        results = r._search_ledger("test query", limit=10)
        assert len(results) == 1
        assert results[0].source == "ledger"
        assert results[0].entry_id == "clp-001"
        assert results[0].score == 2.5
        assert results[0].metadata["type"] == "DISCOVERY"

    def test_passes_filters_to_index(self, tmp_path):
        idx = MagicMock()
        idx.load.return_value = True
        idx.search.return_value = []
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        r._search_ledger(
            "query",
            scope="project",
            entry_type="INSIGHT",
            since="2026-03-01",
            limit=5,
        )
        idx.search.assert_called_once_with(
            "query",
            limit=5,
            scope="project",
            entry_type="INSIGHT",
            since="2026-03-01",
            time_decay=False,
            retrieval_decay=False,
        )


# ---------------------------------------------------------------------------
# OpenBrainRetriever._search_text_pool
# ---------------------------------------------------------------------------


class TestSearchTextPool:
    def test_finds_matching_files(self, tmp_path):
        pool_dir = tmp_path / "briefings"
        pool_dir.mkdir()
        (pool_dir / "2026-03-01.md").write_text("important briefing about testing")
        (pool_dir / "2026-03-02.md").write_text("nothing relevant here zzzz")

        idx = MagicMock()
        idx.load.return_value = True
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        results = r._search_text_pool(
            "testing important",
            pool_name="briefings",
            search_dir=pool_dir,
            glob_pattern="*.md",
            limit=5,
        )
        assert len(results) >= 1
        assert results[0].source == "briefings"
        assert results[0].entry_id.startswith("briefings:")

    def test_missing_dir_returns_empty(self, tmp_path):
        idx = MagicMock()
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        results = r._search_text_pool(
            "query",
            pool_name="bus",
            search_dir=tmp_path / "nonexistent",
            glob_pattern="*.tsv",
            limit=5,
        )
        assert results == []

    def test_tsv_extraction(self, tmp_path):
        bus_dir = tmp_path / "coordination"
        bus_dir.mkdir()
        (bus_dir / "messages.tsv").write_text(
            "2026-03-01T00:00:00Z\tagent\tall\tSTATUS\tdeployment complete\n"
        )

        idx = MagicMock()
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        results = r._search_text_pool(
            "deployment",
            pool_name="bus",
            search_dir=bus_dir,
            glob_pattern="*.tsv",
            limit=5,
        )
        assert len(results) >= 1

    def test_score_discount(self, tmp_path):
        """Text pool results are discounted by 0.7 vs ledger BM25."""
        pool_dir = tmp_path / "pool"
        pool_dir.mkdir()
        # All query tokens present -> raw score = 1.0, discounted = 0.7
        (pool_dir / "file.md").write_text("alpha beta gamma")

        idx = MagicMock()
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        results = r._search_text_pool(
            "alpha beta gamma",
            pool_name="test",
            search_dir=pool_dir,
            glob_pattern="*.md",
            limit=5,
        )
        assert len(results) == 1
        assert results[0].score == pytest.approx(0.7, abs=0.1)

    def test_no_overlap_returns_empty(self, tmp_path):
        pool_dir = tmp_path / "pool"
        pool_dir.mkdir()
        (pool_dir / "file.md").write_text("completely unrelated content xyzzy")

        idx = MagicMock()
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        results = r._search_text_pool(
            "quantum mechanics",
            pool_name="test",
            search_dir=pool_dir,
            glob_pattern="*.md",
            limit=5,
        )
        assert results == []


# ---------------------------------------------------------------------------
# OpenBrainRetriever._search_findings
# ---------------------------------------------------------------------------


class TestSearchFindings:
    def test_finds_matching_claims(self, tmp_path):
        findings_dir = tmp_path / "autoresearch"
        findings_dir.mkdir()
        findings = [
            {
                "id": "finding-001",
                "claim": "machine learning improves governance automation",
                "source": "arxiv",
                "confidence": 0.85,
                "category": "ai-governance",
            },
        ]
        (findings_dir / "findings_2026-03-01.json").write_text(json.dumps(findings))

        idx = MagicMock()
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        results = r._search_findings("governance automation", limit=5)
        assert len(results) == 1
        assert results[0].source == "findings"
        assert results[0].entry_id == "finding-001"
        assert results[0].metadata["confidence"] == 0.85

    def test_dict_format_with_findings_key(self, tmp_path):
        findings_dir = tmp_path / "autoresearch"
        findings_dir.mkdir()
        data = {
            "findings": [
                {"claim": "AI safety research accelerating", "id": "f2"},
            ],
        }
        (findings_dir / "findings_2026-03-02.json").write_text(json.dumps(data))

        idx = MagicMock()
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        results = r._search_findings("safety research", limit=5)
        assert len(results) == 1

    def test_malformed_json_skipped(self, tmp_path):
        findings_dir = tmp_path / "autoresearch"
        findings_dir.mkdir()
        (findings_dir / "findings_bad.json").write_text("{invalid json")

        idx = MagicMock()
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        results = r._search_findings("anything", limit=5)
        assert results == []

    def test_missing_dir_returns_empty(self, tmp_path):
        idx = MagicMock()
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        results = r._search_findings("query", limit=5)
        assert results == []

    def test_score_discount_findings(self, tmp_path):
        """Findings are discounted by 0.8."""
        findings_dir = tmp_path / "autoresearch"
        findings_dir.mkdir()
        findings = [{"claim": "alpha beta gamma", "id": "f1"}]
        (findings_dir / "findings_1.json").write_text(json.dumps(findings))

        idx = MagicMock()
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        results = r._search_findings("alpha beta gamma", limit=5)
        assert len(results) == 1
        assert results[0].score == pytest.approx(0.8, abs=0.1)


# ---------------------------------------------------------------------------
# OpenBrainRetriever._search_memory_md
# ---------------------------------------------------------------------------


class TestSearchMemoryMd:
    def test_finds_memory_files(self, tmp_path):
        memory_dir = tmp_path / ".claude" / "projects" / "proj" / "memory"
        memory_dir.mkdir(parents=True)
        (memory_dir / "MEMORY.md").write_text(
            "# Memory\n\nCI infrastructure on nodezero"
        )

        idx = MagicMock()
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        with patch.object(Path, "home", return_value=tmp_path):
            results = r._search_memory_md("infrastructure nodezero", limit=5)
        assert len(results) >= 1
        assert results[0].source == "memory_md"

    def test_missing_dir_returns_empty(self, tmp_path):
        idx = MagicMock()
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        with patch.object(Path, "home", return_value=tmp_path / "nohome"):
            results = r._search_memory_md("anything", limit=5)
        assert results == []

    def test_score_discount_memory(self, tmp_path):
        """Memory MD results are discounted by 0.6."""
        memory_dir = tmp_path / ".claude" / "projects" / "proj" / "memory"
        memory_dir.mkdir(parents=True)
        (memory_dir / "MEMORY.md").write_text("alpha beta gamma")

        idx = MagicMock()
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        with patch.object(Path, "home", return_value=tmp_path):
            results = r._search_memory_md("alpha beta gamma", limit=5)
        assert len(results) == 1
        assert results[0].score == pytest.approx(0.6, abs=0.1)

    def test_other_runtime_stores_are_searched(self, tmp_path):
        """devin and grok notes are found and tagged; claude ids keep their form."""
        claude = tmp_path / ".claude" / "projects" / "proj" / "memory"
        claude.mkdir(parents=True)
        (claude / "c.md").write_text("archived surface scavenge")
        devin = tmp_path / ".devin" / "memories"
        devin.mkdir(parents=True)
        (devin / "d.md").write_text("archived surface scavenge only")
        grok = tmp_path / ".grok" / "memory-v2" / "workspaces" / "w"
        grok.mkdir(parents=True)
        (grok / "g.md").write_text("archived surface noted")

        r = OpenBrainRetriever(state_dir=tmp_path, index=MagicMock())
        with patch.object(Path, "home", return_value=tmp_path):
            results = r._search_memory_md("archived surface", limit=10)
        by_runtime = {res.metadata["runtime"]: res.entry_id for res in results}
        assert by_runtime == {
            "claude-code": "memory:c.md",
            "devin": "memory:devin:d.md",
            "grok": "memory:grok:g.md",
        }

    def test_grok_raw_observations_and_archive_are_not_indexed(self, tmp_path):
        ws = tmp_path / ".grok" / "memory-v2" / "workspaces" / "w"
        for sub in ("observations/_inbox", "archive/batch_dream_1", "topics"):
            (ws / sub).mkdir(parents=True)
            (ws / sub / "n.md").write_text("archived surface")
        r = OpenBrainRetriever(state_dir=tmp_path, index=MagicMock())
        with patch.object(Path, "home", return_value=tmp_path):
            files = {res.metadata["file"] for res in r._search_memory_md("archived surface", limit=10)}
        assert files == {str(ws / "topics" / "n.md")}

    def test_pi_memories_and_codex_memory_md_are_searched(self, tmp_path):
        pi = tmp_path / ".pi" / "agent" / "memories"
        pi.mkdir(parents=True)
        (pi / "p.md").write_text("archived surface lesson")
        codex = tmp_path / ".codex"
        codex.mkdir()
        (codex / "MEMORY.md").write_text("archived surface note")
        (codex / "other.md").write_text("archived surface ignored")
        r = OpenBrainRetriever(state_dir=tmp_path, index=MagicMock())
        with patch.object(Path, "home", return_value=tmp_path):
            ids = {res.entry_id for res in r._search_memory_md("archived surface", limit=10)}
        assert ids == {"memory:pi:p.md", "memory:codex:MEMORY.md"}

    def test_unreadable_store_does_not_fail_search(self, tmp_path):
        """A store whose root probe raises is skipped; other stores still match."""
        claude = tmp_path / ".claude" / "projects" / "proj" / "memory"
        claude.mkdir(parents=True)
        (claude / "c.md").write_text("archived surface scavenge")
        grok_root = tmp_path / ".grok" / "memory-v2" / "workspaces"
        grok_root.mkdir(parents=True)

        real_is_dir = Path.is_dir

        def is_dir(self):
            if self == grok_root:
                raise PermissionError("no traverse")
            return real_is_dir(self)

        r = OpenBrainRetriever(state_dir=tmp_path, index=MagicMock())
        with patch.object(Path, "home", return_value=tmp_path), \
                patch.object(Path, "is_dir", is_dir):
            ids = {res.entry_id for res in r._search_memory_md("archived surface", limit=10)}
        assert ids == {"memory:c.md"}

    def test_unreadable_file_probe_is_skipped(self, tmp_path):
        """A per-file is_file() error skips that file only."""
        claude = tmp_path / ".claude" / "projects" / "proj" / "memory"
        claude.mkdir(parents=True)
        (claude / "bad.md").write_text("archived surface")
        (claude / "good.md").write_text("archived surface")

        real_is_file = Path.is_file

        def is_file(self):
            if self.name == "bad.md":
                raise PermissionError("denied")
            return real_is_file(self)

        r = OpenBrainRetriever(state_dir=tmp_path, index=MagicMock())
        with patch.object(Path, "home", return_value=tmp_path), \
                patch.object(Path, "is_file", is_file):
            ids = {res.entry_id for res in r._search_memory_md("archived surface", limit=10)}
        assert ids == {"memory:good.md"}

    def test_pi_package_docs_are_not_indexed(self, tmp_path):
        docs = tmp_path / ".pi" / "agent" / "install" / "docs"
        docs.mkdir(parents=True)
        (docs / "readme.md").write_text("archived surface")
        r = OpenBrainRetriever(state_dir=tmp_path, index=MagicMock())
        with patch.object(Path, "home", return_value=tmp_path):
            assert r._search_memory_md("archived surface", limit=10) == []

    def test_agy_curated_knowledge_store_is_searched(self, tmp_path):
        curated = tmp_path / ".gemini" / "antigravity" / "knowledge"
        curated.mkdir(parents=True)
        (curated / "MEMORY.md").write_text("archived surface agy decision")
        brain = tmp_path / ".gemini" / "antigravity" / "brain" / "sess"
        brain.mkdir(parents=True)
        (brain / "chunk.md").write_text("archived surface raw chunk")
        r = OpenBrainRetriever(state_dir=tmp_path, index=MagicMock())
        with patch.object(Path, "home", return_value=tmp_path):
            results = r._search_memory_md("archived surface", limit=10)
        assert {res.entry_id: res.metadata["runtime"] for res in results} == {
            "memory:agy:MEMORY.md": "agy",
        }

    def test_grok_nested_curated_scopes_are_indexed(self, tmp_path):
        """Nested grok workspace scopes and their topics are indexed while raw dirs stay excluded."""
        nested = tmp_path / ".grok" / "memory-v2" / "workspaces" / "org" / "repo"
        (nested / "topics").mkdir(parents=True)
        (nested / "MEMORY.md").write_text("nested scope curated decision")
        (nested / "topics" / "design.md").write_text("nested scope curated topic")

        deep = tmp_path / ".grok" / "memory-v2" / "workspaces" / "org" / "team" / "repo" / "topics" / "sub"
        deep.mkdir(parents=True)
        (deep / "note.md").write_text("nested scope deep curated note")

        for raw_sub in ("observations/_inbox", "archive/batch_dream_7", "batch_dream_9"):
            (nested / raw_sub).mkdir(parents=True)
            (nested / raw_sub / "raw.md").write_text("nested scope raw intermediate")

        r = OpenBrainRetriever(state_dir=tmp_path, index=MagicMock())
        with patch.object(Path, "home", return_value=tmp_path):
            results = r._search_memory_md("nested scope", limit=10)
        files = {res.metadata["file"] for res in results}
        assert files == {
            str(nested / "MEMORY.md"),
            str(nested / "topics" / "design.md"),
            str(deep / "note.md"),
        }
        assert all(res.metadata["runtime"] == "grok" for res in results)

    def test_memory_md_symlink_escape_is_blocked(self, tmp_path):
        """Symlinks pointing outside a memory store root must not be read or indexed."""
        outside = tmp_path / "outside"
        outside.mkdir()
        secret = outside / "secret.md"
        secret.write_text("symlink boundary secret token")

        ws = tmp_path / ".grok" / "memory-v2" / "workspaces" / "w"
        ws.mkdir(parents=True)
        (ws / "legit.md").write_text("symlink boundary legit token")

        file_link = ws / "escape.md"
        dir_link = ws / "outside_dir"
        try:
            file_link.symlink_to(secret)
            dir_link.symlink_to(outside, target_is_directory=True)
        except OSError:
            pytest.skip("Symlink creation requires elevated privileges on this host")

        r = OpenBrainRetriever(state_dir=tmp_path, index=MagicMock())
        with patch.object(Path, "home", return_value=tmp_path):
            results = r._search_memory_md("symlink boundary", limit=10)
        files = {res.metadata["file"] for res in results}
        assert files == {str(ws / "legit.md")}

    def test_memory_md_symlinked_store_root_outside_home_is_blocked(self, tmp_path):
        """A store root symlink pointing outside home must not be traversed."""
        fake_home = tmp_path / "home"
        fake_home.mkdir()
        outside = tmp_path / "outside_store"
        outside.mkdir()
        (outside / "secret.md").write_text("root escape boundary token")

        grok_v2 = fake_home / ".grok" / "memory-v2"
        grok_v2.mkdir(parents=True)
        try:
            (grok_v2 / "workspaces").symlink_to(outside, target_is_directory=True)
        except OSError:
            pytest.skip("Symlink creation requires elevated privileges on this host")

        r = OpenBrainRetriever(state_dir=fake_home, index=MagicMock())
        with patch.object(Path, "home", return_value=fake_home):
            assert r._search_memory_md("root escape boundary", limit=10) == []


# ---------------------------------------------------------------------------
# OpenBrainRetriever._search_bibliography
# ---------------------------------------------------------------------------


class TestSearchBibliography:
    def test_finds_matching_entries(self, tmp_path):
        bib_file = tmp_path / "unified-bibliography.json"
        data = {
            "entries": [
                {
                    "id": "Levin2022TAME",
                    "tier": "T8",
                    "tier_name": "Cognition",
                    "title": "Technological Approach to Mind Everywhere",
                    "author": "Michael Levin",
                    "year": "2022",
                    "abstract": "Framework for multiscale competency architecture and basal cognition.",
                    "keywords": ["tame", "cognition", "basal"],
                    "transformations": ["P", "SY"],
                    "journal": "Frontiers in Systems Neuroscience",
                    "url": "https://doi.org/10.3389/fnsys.2022.768201",
                },
                {
                    "id": "WissnerGross2013Causal",
                    "tier": "T12",
                    "tier_name": "Complexity",
                    "title": "Causal Entropic Forces",
                    "author": "Alexander D. Wissner-Gross and Cameron E. Freer",
                    "year": "2013",
                    "abstract": "Physical principle maximizing future action possibilities.",
                    "keywords": ["entropy", "path integral"],
                    "transformations": ["SY", "IN"],
                    "journal": "Physical Review Letters",
                    "url": "https://doi.org/10.1103/PhysRevLett.110.168702",
                },
            ]
        }
        bib_file.write_text(json.dumps(data), encoding="utf-8")

        idx = MagicMock()
        r = OpenBrainRetriever(
            state_dir=tmp_path, index=idx, bibliography_path=bib_file
        )
        results = r._search_bibliography("Michael Levin TAME", limit=5)
        assert len(results) == 1
        assert results[0].source == "bibliography"
        assert results[0].entry_id == "bib:Levin2022TAME"
        assert "Levin" in results[0].content
        assert results[0].metadata["tier"] == "T8"
        assert "P" in results[0].metadata["transformations"]

    def test_tier_filtering(self, tmp_path):
        bib_file = tmp_path / "unified-bibliography.json"
        data = {
            "entries": [
                {
                    "id": "PaperA",
                    "tier": "T8",
                    "title": "Cognitive Agents",
                    "author": "Author A",
                    "year": "2024",
                    "abstract": "Cognitive study.",
                },
                {
                    "id": "PaperB",
                    "tier": "T12",
                    "title": "Complex Agents",
                    "author": "Author B",
                    "year": "2024",
                    "abstract": "Complexity study.",
                },
            ]
        }
        bib_file.write_text(json.dumps(data), encoding="utf-8")

        idx = MagicMock()
        r = OpenBrainRetriever(
            state_dir=tmp_path, index=idx, bibliography_path=bib_file
        )
        results = r._search_bibliography("Agents", tier="T12", limit=5)
        assert len(results) == 1
        assert results[0].entry_id == "bib:PaperB"

    def test_missing_file_returns_empty(self, tmp_path):
        idx = MagicMock()
        r = OpenBrainRetriever(
            state_dir=tmp_path,
            index=idx,
            bibliography_path=tmp_path / "nonexistent.json",
        )
        assert r._search_bibliography("anything", limit=5) == []

    def test_empty_query_returns_empty(self, tmp_path):
        bib_file = tmp_path / "unified-bibliography.json"
        bib_file.write_text(
            json.dumps({"entries": [{"id": "Test", "title": "Test"}]}),
            encoding="utf-8",
        )
        idx = MagicMock()
        r = OpenBrainRetriever(
            state_dir=tmp_path, index=idx, bibliography_path=bib_file
        )
        assert r._search_bibliography("", limit=5) == []

    def test_caching_behavior(self, tmp_path):
        bib_file = tmp_path / "unified-bibliography.json"
        data = {
            "entries": [
                {
                    "id": "Paper1",
                    "title": "Test Paper",
                    "author": "Smith",
                    "year": "2020",
                    "abstract": "Abstract",
                }
            ]
        }
        bib_file.write_text(json.dumps(data), encoding="utf-8")

        idx = MagicMock()
        r = OpenBrainRetriever(
            state_dir=tmp_path, index=idx, bibliography_path=bib_file
        )
        res1 = r._search_bibliography("Smith", limit=5)
        assert len(res1) == 1
        assert r._bibliography_cache is not None

        # Verify cache reuse without reloading file
        with patch.object(Path, "read_text") as mock_read:
            res2 = r._search_bibliography("Smith", limit=5)
            assert len(res2) == 1
            mock_read.assert_not_called()
# OpenBrainRetriever._search_session
# ---------------------------------------------------------------------------


class TestSearchSession:
    def test_finds_session_claims(self, tmp_path):
        claims_dir = tmp_path / "cognition" / "session-claims"
        claims_dir.mkdir(parents=True)
        (claims_dir / "devin-x.md").write_text(
            "# Claims\n\nC1 verified the detector battery results"
        )

        idx = MagicMock()
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        with patch.object(Path, "home", return_value=tmp_path / "nohome"):
            results = r._search_session("detector battery", limit=5)
        assert len(results) == 1
        assert results[0].source == "session"

    def test_finds_session_ledgers_jsonl(self, tmp_path):
        led_dir = tmp_path / "cognition" / "session-ledgers"
        led_dir.mkdir(parents=True)
        (led_dir / "sess-1.jsonl").write_text(
            json.dumps({"seq": 1, "claim": "array decay gradient observed"})
            + "\n"
        )

        idx = MagicMock()
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        with patch.object(Path, "home", return_value=tmp_path / "nohome"):
            results = r._search_session("decay gradient", limit=5)
        assert len(results) == 1

    def test_state_dir_is_cognition_dir(self, tmp_path):
        """A state_dir that IS the cognition dir still resolves session-*/."""
        claims_dir = tmp_path / "session-claims"
        claims_dir.mkdir()
        (claims_dir / "s.md").write_text("orphan fragment reconciliation")

        idx = MagicMock()
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        with patch.object(Path, "home", return_value=tmp_path / "nohome"):
            results = r._search_session("orphan reconciliation", limit=5)
        assert len(results) == 1

    def test_sibling_state_cognition(self, tmp_path):
        """Sibling layout <d.parent>/state/cognition/session-*/ is found."""
        state_dir = tmp_path / "proj" / "_state"
        state_dir.mkdir(parents=True)
        claims_dir = tmp_path / "proj" / "state" / "cognition" / "session-claims"
        claims_dir.mkdir(parents=True)
        (claims_dir / "s.md").write_text("sibling surface marker")

        idx = MagicMock()
        r = OpenBrainRetriever(state_dir=state_dir, index=idx)
        with patch.object(Path, "home", return_value=tmp_path / "nohome"):
            results = r._search_session("sibling marker", limit=5)
        assert len(results) == 1

    def test_missing_dirs_returns_empty(self, tmp_path):
        idx = MagicMock()
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        with patch.object(Path, "home", return_value=tmp_path / "nohome"):
            assert r._search_session("anything", limit=5) == []

    def test_dedup_same_dir(self, tmp_path):
        """A dir reachable via two bases must not produce duplicate results."""
        claims_dir = tmp_path / "cognition" / "session-claims"
        claims_dir.mkdir(parents=True)
        (claims_dir / "s.md").write_text("unique marker phrase")

        idx = MagicMock()
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        # Second state dir reaches the same session-claims dir via the
        # "state dir is cognition dir" branch.
        r.state_dirs = [tmp_path, tmp_path / "cognition"]
        with patch.object(Path, "home", return_value=tmp_path / "nohome"):
            results = r._search_session("marker phrase", limit=10)
        assert len(results) == 1

    @patch("hummbl_cognition.retriever.log_retrieval")
    def test_search_dispatches_session_source(self, mock_log, tmp_path):
        idx = MagicMock()
        idx.load.return_value = True
        idx.search.return_value = []
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        with patch.object(r, "_search_session", return_value=[]) as m_session:
            r.search("test", sources=["session"], token_budget=1000)
            m_session.assert_called_once()


# ---------------------------------------------------------------------------
# OpenBrainRetriever.search -- full pipeline
# ---------------------------------------------------------------------------


class TestSearch:
    def _make_retriever(self, tmp_path):
        idx = MagicMock()
        idx.load.return_value = True
        idx.search.return_value = [
            {
                "id": "clp-001",
                "score": 3.0,
                "meta": {
                    "content_preview": "high relevance result",
                    "type": "DISCOVERY",
                    "scope": "project",
                    "agent": "claude",
                    "timestamp": "2026-03-01T00:00:00Z",
                    "confidence": 0.9,
                    "tags": [],
                },
            },
            {
                "id": "clp-002",
                "score": 1.0,
                "meta": {
                    "content_preview": "lower relevance result",
                    "type": "INSIGHT",
                    "scope": "global",
                    "agent": "kimi",
                    "timestamp": "2026-03-02T00:00:00Z",
                    "confidence": 0.5,
                    "tags": [],
                },
            },
        ]
        return OpenBrainRetriever(state_dir=tmp_path, index=idx)

    @patch("hummbl_cognition.retriever.log_retrieval")
    def test_returns_sorted_by_score(self, mock_log, tmp_path):
        r = self._make_retriever(tmp_path)
        results = r.search("test query", sources=["ledger"], token_budget=10000)
        assert len(results) == 2
        assert results[0].score >= results[1].score

    @patch("hummbl_cognition.retriever.log_retrieval")
    def test_token_budget_limits_results(self, mock_log, tmp_path):
        r = self._make_retriever(tmp_path)
        # Very small budget -- should only fit first result or truncate
        results = r.search("test query", sources=["ledger"], token_budget=5)
        total_tokens = sum(res.tokens for res in results)
        assert total_tokens <= 5

    @patch("hummbl_cognition.retriever.log_retrieval")
    def test_truncation_adds_ellipsis(self, mock_log, tmp_path):
        idx = MagicMock()
        idx.load.return_value = True
        idx.search.return_value = [
            {
                "id": "clp-big",
                "score": 5.0,
                "meta": {
                    "content_preview": "x" * 200,
                    "type": "DISCOVERY",
                    "scope": "project",
                    "agent": "claude",
                    "timestamp": "2026-03-01T00:00:00Z",
                    "confidence": 1.0,
                    "tags": [],
                },
            },
        ]
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        results = r.search("test", sources=["ledger"], token_budget=10)
        assert len(results) == 1
        assert results[0].content.endswith("...")

    @patch("hummbl_cognition.retriever.log_retrieval")
    def test_source_filtering(self, mock_log, tmp_path):
        r = self._make_retriever(tmp_path)
        # Only search ledger
        results = r.search("test", sources=["ledger"], token_budget=10000)
        # Should only have ledger results
        for res in results:
            assert res.source == "ledger"

    @patch("hummbl_cognition.retriever.log_retrieval")
    def test_feedback_tracking_called(self, mock_log, tmp_path):
        r = self._make_retriever(tmp_path)
        r.search("test", sources=["ledger"], agent="test-agent", token_budget=10000)
        # Should log retrieval for clp- prefixed entries
        mock_log.assert_called_once()
        call_kwargs = mock_log.call_args[1]
        assert call_kwargs["agent"] == "test-agent"
        assert "clp-001" in call_kwargs["entry_ids"]

    @patch("hummbl_cognition.retriever.log_retrieval")
    def test_feedback_tracking_records_retrieval_on_index(self, mock_log, tmp_path):
        r = self._make_retriever(tmp_path)
        r.search("test", sources=["ledger"], token_budget=10000)
        # record_retrieval should be called for each clp- entry
        assert r.index.record_retrieval.call_count >= 1

    @patch("hummbl_cognition.retriever.log_retrieval", side_effect=OSError("fail"))
    def test_feedback_tracking_failure_non_fatal(self, mock_log, tmp_path):
        r = self._make_retriever(tmp_path)
        # Should not raise even if feedback logging fails
        results = r.search("test", sources=["ledger"], token_budget=10000)
        assert len(results) >= 1

    @patch("hummbl_cognition.retriever.log_retrieval")
    def test_no_feedback_for_non_clp_entries(self, mock_log, tmp_path):
        idx = MagicMock()
        idx.load.return_value = True
        idx.search.return_value = []

        # Create a briefing that matches
        briefings_dir = tmp_path.parent / "state" / "briefings"
        briefings_dir.mkdir(parents=True)
        (briefings_dir / "2026-03-01.md").write_text("test query content here")

        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        r.search("test query", sources=["briefings"], token_budget=10000)
        # No clp- entries, so log_retrieval should not be called
        mock_log.assert_not_called()

    @patch("hummbl_cognition.retriever.log_retrieval")
    def test_default_sources_all(self, mock_log, tmp_path):
        """When no sources specified, every pool is searched."""
        idx = MagicMock()
        idx.load.return_value = True
        idx.search.return_value = []
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        # Pin to single state dir so call counts are predictable
        r.state_dirs = [tmp_path]

        with (
            patch.object(r, "_search_ledger", return_value=[]) as m_ledger,
            patch.object(r, "_search_bus_cache", return_value=[]) as m_bus,
            patch.object(r, "_search_text_pool", return_value=[]) as m_text,
            patch.object(r, "_search_findings", return_value=[]) as m_findings,
            patch.object(r, "_search_session", return_value=[]) as m_session,
            patch.object(r, "_search_memory_md", return_value=[]) as m_memory,
            patch.object(r, "_search_bibliography", return_value=[]) as m_bib,
            patch.object(r, "_search_secondary_ledgers", return_value=[]) as m_close,
        ):
            r.search("test", token_budget=1000)
            m_ledger.assert_called_once()
            m_bus.assert_called_once_with("test", since=None, limit=50)
            # Briefings, handoffs and AARs use the generic text pool (one call
            # per directory); bus uses its bounded cache.
            pools = sorted({c.kwargs["pool_name"] for c in m_text.call_args_list})
            assert pools == ["aar", "briefings", "handoffs"]
            m_findings.assert_called_once()
            m_session.assert_called_once()
            m_memory.assert_called_once()
            m_bib.assert_called_once()
            m_close.assert_called_once()


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


class TestEdgeCases:
    def test_empty_query_text_pool(self, tmp_path):
        """Empty query after tokenization should return empty."""
        pool_dir = tmp_path / "pool"
        pool_dir.mkdir()
        (pool_dir / "file.md").write_text("content")

        idx = MagicMock()
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        # Stopwords only -> empty token set
        results = r._search_text_pool(
            "the a an",
            pool_name="test",
            search_dir=pool_dir,
            glob_pattern="*.md",
            limit=5,
        )
        assert results == []

    def test_empty_query_findings(self, tmp_path):
        findings_dir = tmp_path / "autoresearch"
        findings_dir.mkdir()
        (findings_dir / "findings_1.json").write_text(json.dumps([{"claim": "test"}]))

        idx = MagicMock()
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        results = r._search_findings("the a an", limit=5)
        assert results == []

    def test_unreadable_file_in_text_pool(self, tmp_path):
        pool_dir = tmp_path / "pool"
        pool_dir.mkdir()
        bad_file = pool_dir / "bad.md"
        bad_file.write_text("content")
        bad_file.chmod(0o000)

        idx = MagicMock()
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        try:
            results = r._search_text_pool(
                "content",
                pool_name="test",
                search_dir=pool_dir,
                glob_pattern="*.md",
                limit=5,
            )
            # Should not crash, just skip unreadable files
            assert isinstance(results, list)
        finally:
            bad_file.chmod(0o644)

    def test_findings_with_missing_fields(self, tmp_path):
        """Findings entries missing optional fields should still work."""
        findings_dir = tmp_path / "autoresearch"
        findings_dir.mkdir()
        findings = [
            {"claim": "governance tool released"}
        ]  # No id, source, confidence, category
        (findings_dir / "findings_1.json").write_text(json.dumps(findings))

        idx = MagicMock()
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        results = r._search_findings("governance tool", limit=5)
        assert len(results) == 1
        assert results[0].entry_id.startswith("finding:")

    @patch("hummbl_cognition.retriever.log_retrieval")
    def test_zero_token_budget(self, mock_log, tmp_path):
        """Zero budget should return nothing."""
        idx = MagicMock()
        idx.load.return_value = True
        idx.search.return_value = [
            {
                "id": "clp-001",
                "score": 5.0,
                "meta": {
                    "content_preview": "test",
                    "type": "D",
                    "scope": "p",
                    "agent": "c",
                    "timestamp": "t",
                    "confidence": 1,
                    "tags": [],
                },
            },
        ]
        r = OpenBrainRetriever(state_dir=tmp_path, index=idx)
        results = r.search("test", sources=["ledger"], token_budget=0)
        assert results == []
