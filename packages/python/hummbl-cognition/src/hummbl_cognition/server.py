"""Open Brain HTTP Server -- serves the knowledge compiler over the network.

Runs on a designated hub host, accessible by all machines in the
hub-and-spoke system via Tailscale (or any private network). Stdlib-only
(http.server).

Endpoints:
    GET  /status          -- index stats, uptime, entry count
    POST /search          -- unified search across all memory pools
    POST /reindex         -- rebuild index from ledger
    POST /ingest          -- accept entries from remote brains (federation)
    POST /consolidate           -- run ledger consolidation (with file lock)
    POST /bus/post        -- append message to coordination bus via bus_writer
    GET  /health                -- simple health check
    POST /arbiter/evaluate      -- pre-execution risk gate (requires ENABLE_ARBITER)

Usage:
    python -m hummbl_cognition.server --port 11435 --host 0.0.0.0
    python -m hummbl_cognition.server --bind 127.0.0.1:11435

Default port 11435 (Ollama is 11434 — adjacent by convention).
"""

from __future__ import annotations

import argparse
import hmac
import json
import logging
import os
import sys
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

try:
    import fcntl  # type: ignore[attr-defined]
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]

try:
    import msvcrt  # type: ignore[attr-defined]
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore[assignment]

from hummbl_cognition.consolidator import run_consolidation
from hummbl_cognition.indexer import BM25Index
from hummbl_cognition.ledger_writer import _resolve_ledger_path
from hummbl_cognition.retriever import OpenBrainRetriever

logger = logging.getLogger(__name__)

DEFAULT_PORT = 11435
DEFAULT_HOST = "127.0.0.1"  # Localhost only — Tailscale handles remote access

# Max request body size (1 MB) to prevent abuse
MAX_REQUEST_BODY = 1_048_576


class OpenBrainHTTPServer(ThreadingHTTPServer):
    """Threaded HTTP server.

    Long-running endpoints (/reindex, /consolidate) must not starve
    /status and /search; daemon threads die with the process.
    """

    daemon_threads = True


class OpenBrainState:
    """Shared state for the server."""

    def __init__(
        self,
        *,
        state_dir: str | Path | None = None,
        ledger_path: str | Path | None = None,
    ) -> None:
        self.index = BM25Index()
        self.retriever = OpenBrainRetriever(state_dir=state_dir, index=self.index)
        if state_dir is not None:
            cognition_dir = self.retriever._cognition_dir()
            self._index_path: Path | None = cognition_dir / "index.json"
            self.ledger_path: str | Path | None = (
                ledger_path
                if ledger_path is not None
                else cognition_dir / "ledger.jsonl"
            )
        elif ledger_path is not None:
            self.ledger_path = ledger_path
            env_index = os.environ.get("COGNITION_INDEX")
            self._index_path = (
                Path(env_index)
                if env_index
                else Path(ledger_path).parent / "index.json"
            )
        else:
            self.ledger_path = None
            self._index_path = None
        resolved_state_dir = Path(state_dir) if state_dir else None
        if resolved_state_dir is None:
            self.bus_path = None
        elif resolved_state_dir.name.casefold() == "_state":
            self.bus_path = str(resolved_state_dir / "coordination" / "messages.tsv")
        else:
            self.bus_path = str(
                resolved_state_dir / "_state" / "coordination" / "messages.tsv"
            )
        self.started_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.request_count = 0
        self.lock = threading.Lock()
        self._reindex_lock = threading.Lock()
        self._ledger_sig: tuple[int, int] | None = None

        # Build index on startup
        self._reindex()

    def _ledger_signature(self) -> tuple[int, int] | None:
        """(mtime_ns, size) of the resolved ledger file, or None if unreadable."""
        try:
            st = _resolve_ledger_path(self.ledger_path).stat()
        except OSError:
            return None
        return (st.st_mtime_ns, st.st_size)

    def _reindex(self) -> int:
        """Rebuild the index from the ledger and swap it in atomically.

        Serializes concurrent rebuilds via ``_reindex_lock`` while building a
        replacement BM25Index off to the side so in-flight searches keep
        serving the previous index until the swap completes.
        """
        with self._reindex_lock:
            sig_before = self._ledger_signature()
            new_index = BM25Index(self._index_path)
            count = new_index.build(ledger_path=self.ledger_path)
            # Preserve persisted stigmergic counters from disk (e.g. cold startup
            # before self.index has loaded state_dir/cognition/index.json) as well
            # as live in-memory counters so replacement rebuilds never reset history.
            merged_counts: dict[str, int] = {}
            merged_last_at: dict[str, str] = {}
            if self._index_path is not None and self._index_path.exists():
                persisted = BM25Index(self._index_path)
                if persisted.load(self._index_path):
                    p_counts, p_last_at = persisted.snapshot_retrieval_stats()
                    merged_counts.update(p_counts)
                    merged_last_at.update(p_last_at)
            with self.lock:
                old_counts, old_last_at = self.index.snapshot_retrieval_stats()
            for eid, cnt in old_counts.items():
                if cnt > merged_counts.get(eid, 0):
                    merged_counts[eid] = cnt
            for eid, ts in old_last_at.items():
                if ts > merged_last_at.get(eid, ""):
                    merged_last_at[eid] = ts
            new_index.retrieval_counts = merged_counts
            new_index.retrieval_last_at = merged_last_at
            # Try to save index
            try:
                new_index.save(self._index_path)
            except (OSError, RuntimeError) as e:
                logger.warning("Could not save index: %s", e)
            with self.lock:
                # Merge any retrieval counts recorded while the rebuild ran
                # under the previous index's retrieval lock so concurrent
                # record_retrieval() calls cannot mutate the dicts mid-loop.
                old_index = self.index
                with old_index._retrieval_lock:
                    for eid, cnt in old_index.retrieval_counts.items():
                        if cnt > new_index.retrieval_counts.get(eid, 0):
                            new_index.retrieval_counts[eid] = cnt
                    for eid, ts in old_index.retrieval_last_at.items():
                        if ts > new_index.retrieval_last_at.get(eid, ""):
                            new_index.retrieval_last_at[eid] = ts
                    self.index = new_index
                    self.retriever.index = new_index
                    self.retriever._index_loaded = True
                sig_after = self._ledger_signature()
                # Only mark the index fresh if the ledger did not change during
                # build(); a concurrent append leaves the new index stale.
                self._ledger_sig = (
                    sig_before
                    if sig_before is not None and sig_before == sig_after
                    else None
                )
            return count

    def search(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        """Execute a search."""
        with self.lock:
            self.request_count += 1

        results = self.retriever.search(
            params.get("query", ""),
            token_budget=params.get("token_budget", 2000),
            scope=params.get("scope"),
            entry_type=params.get("entry_type"),
            since=params.get("since"),
            sources=params.get("sources"),
            agent=params.get("agent", "remote"),
            limit=params.get("limit", 20),
        )
        return [r.to_dict() for r in results]

    def status(self) -> dict[str, Any]:
        """Return server status."""
        sig = self._ledger_signature()
        ledger_last_write = None
        if sig is not None:
            ledger_last_write = datetime.fromtimestamp(
                sig[0] / 1e9, tz=timezone.utc
            ).strftime("%Y-%m-%dT%H:%M:%SZ")
        return {
            "service": "open-brain",
            "version": "0.1.0",
            "started_at": self.started_at,
            "request_count": self.request_count,
            "index": {
                "total_docs": self.index.total_docs,
                "term_count": len(self.index.inverted_index),
                "avg_doc_length": round(self.index.avg_doc_length, 1),
                "built_at": self.index.built_at,
                "ledger_fresh": sig is not None and sig == self._ledger_sig,
                "ledger_last_write_utc": ledger_last_write,
            },
        }

    def post_bus(self, params: dict[str, Any]) -> dict[str, Any]:
        """Relay a single bus message via bus_writer."""
        from_id = params.get("from") or params.get("sender")
        to_id = params.get("to", "all")
        msg_type = params.get("type", "STATUS")
        message = params.get("message")

        if not isinstance(from_id, str) or not from_id.strip():
            return {"error": "missing required field: from"}
        if not isinstance(to_id, str) or not to_id.strip():
            return {"error": "missing required field: to"}
        if not isinstance(msg_type, str) or not msg_type.strip():
            return {"error": "missing required field: type"}
        if not isinstance(message, str) or not message.strip():
            return {"error": "missing required field: message"}

        from hummbl_bus.bus_writer import DEFAULT_BUS_PATH, post_message

        bus_path = self.bus_path or DEFAULT_BUS_PATH
        try:
            post_message(
                bus_path=bus_path,
                from_id=from_id,
                to_id=to_id,
                msg_type=msg_type,
                message=message,
                correlation_id=params.get("correlation_id"),
            )
        except ValueError as err:
            return {"error": str(err)}

        return {
            "posted": True,
            "from": from_id,
            "to": to_id,
            "type": msg_type,
        }

    def reindex(self) -> dict[str, Any]:
        """Rebuild index."""
        count = self._reindex()
        return {
            "reindexed": True,
            "entry_count": count,
            "built_at": self.index.built_at,
        }

    def ingest(self, entries: list[dict[str, Any]]) -> dict[str, Any]:
        """Ingest entries from a remote brain (federation)."""
        from hummbl_cognition.ledger_writer import post_entry
        from hummbl_cognition.models import LedgerEntry

        ingested = 0
        errors = []
        for entry_data in entries:
            try:
                # Tag remote origin
                tags = list(entry_data["tags"]) if "tags" in entry_data else []
                if "remote-ingest" not in tags:
                    tags.append("remote-ingest")
                entry_data["tags"] = tags

                if "id" in entry_data and "content_hash" in entry_data:
                    entry = LedgerEntry.from_dict(entry_data)
                else:
                    # Partial entry (e.g., from bridge) — create with auto ID/hash
                    entry = LedgerEntry.create(
                        content=entry_data["content"],
                        agent=entry_data.get("agent", "remote"),
                        vendor=entry_data.get("vendor", "unknown"),
                        model=entry_data.get("model", "unknown"),
                        entry_type=entry_data.get("type", "discovery"),
                        scope=entry_data.get("scope", "project"),
                        tags=tags,
                        confidence=entry_data.get("confidence", 0.7),
                    )
                post_entry(entry, ledger_path=self.ledger_path)
                ingested += 1
            except (ValueError, KeyError) as e:
                errors.append(str(e))

        # Rebuild index if entries were added
        if ingested > 0:
            self._reindex()

        return {
            "ingested": ingested,
            "errors": errors[:10],  # Cap error reporting
        }

    def evaluate_arbiter(self, params: dict[str, Any]) -> dict[str, Any]:
        """Run a pre-execution risk gate evaluation via SecurityArbiter."""
        _enabled = os.environ.get("ENABLE_ARBITER", "").lower() in ("true", "1", "yes")
        if not _enabled:
            return {
                "verdict": "ALLOW",
                "score": 0.0,
                "allow": True,
                "reason": "arbiter disabled",
                "arbiter_enabled": False,
            }
        try:
            from hummbl_governance.security_arbiter import SecurityArbiter

            arbiter = SecurityArbiter()
            decision = arbiter.evaluate(
                operation=params.get("operation", "unknown"),
                agent_id=params.get("agent_id", "unknown"),
                context=params.get("context", {}),
            )
            return {
                "verdict": decision.verdict.value,
                "score": round(decision.risk_score, 4),
                "allow": decision.allow,
                "reason": decision.reason,
                "arbiter_enabled": True,
            }
        except ImportError:
            return {"error": "SecurityArbiter not available", "arbiter_enabled": False}

    def get_lineage(self, entry_id: str) -> dict[str, Any]:
        """Return the belief-DAG lineage graph for a given entry ID."""
        from hummbl_cognition.ledger_writer import read_entries

        all_entries = read_entries(ledger_path=self.ledger_path)
        by_id = {e.id: e for e in all_entries}

        target = by_id.get(entry_id)
        if target is None:
            return {"error": f"entry {entry_id!r} not found", "entry_id": entry_id}

        # Parents (entries this entry supersedes or contests)
        parents = []
        if target.supersedes and target.supersedes in by_id:
            parents.append({"id": target.supersedes, "relation": "supersedes"})
        if target.contests and target.contests in by_id:
            parents.append({"id": target.contests, "relation": "contests"})

        # Children (entries that supersede or contest this entry)
        children = []
        for e in all_entries:
            if e.supersedes == entry_id:
                children.append({"id": e.id, "relation": "superseded_by"})
            if e.contests == entry_id:
                children.append({"id": e.id, "relation": "contested_by"})

        return {
            "entry_id": entry_id,
            "entry": target.to_dict(),
            "parents": parents,
            "children": children,
            "previous_hash": target.previous_hash,
            "valid_time": target.valid_time,
        }

    def consolidate(self, *, dry_run: bool = False) -> dict[str, Any]:
        """Run ledger consolidation with a file lock to prevent concurrent runs."""
        # Determine lock path next to the ledger
        lock_dir = (
            Path(self.ledger_path).parent
            if self.ledger_path
            else Path("_state/cognition")
        )
        lock_dir.mkdir(parents=True, exist_ok=True)
        lock_path = lock_dir / "consolidator.lock"

        lock_fd = None
        try:
            lock_fd = open(lock_path, "w", encoding="utf-8")
            if fcntl is not None:
                fcntl.flock(lock_fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            elif msvcrt is not None:
                msvcrt.locking(lock_fd.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            if lock_fd is not None:
                lock_fd.close()
            return {"error": "consolidation already in progress"}

        try:
            result = run_consolidation(
                ledger_path=self.ledger_path,
                dry_run=dry_run,
            )
            # Rebuild index after consolidation if entries were written
            if not dry_run and result.get("consolidated", 0) > 0:
                self._reindex()
            return result
        finally:
            if fcntl is not None:
                fcntl.flock(lock_fd.fileno(), fcntl.LOCK_UN)
            elif msvcrt is not None:
                msvcrt.locking(lock_fd.fileno(), msvcrt.LK_UNLCK, 1)
            lock_fd.close()


class _RequestBodyError(Exception):
    """Structured HTTP error for invalid or oversized request bodies."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def _make_handler(state: OpenBrainState, *, auth_token: str | None = None) -> type:
    """Create a request handler class with access to shared state.

    Auth is fail-closed: if auth_token is unset, every endpoint except
    GET /health is denied. When auth_token is set, those endpoints
    require ``Authorization: Bearer <token>``. GET /health is always open.
    """

    class OpenBrainHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            logger.info(format, *args)

        def _send_json(self, data: Any, status: int = 200) -> None:
            body = json.dumps(data, separators=(",", ":")).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _check_auth(self) -> bool:
            """Return True if request is authorized. Sends 401 and returns False otherwise."""
            if not auth_token:
                self._send_json({"error": "unauthorized"}, 401)
                return False
            header = self.headers.get("Authorization", "")
            expected = f"Bearer {auth_token}"
            if hmac.compare_digest(
                header.encode("utf-8", errors="surrogateescape"),
                expected.encode("utf-8", errors="surrogateescape"),
            ):
                return True
            self._send_json({"error": "unauthorized"}, 401)
            return False

        def _read_body(self) -> bytes:
            raw_length = self.headers.get("Content-Length")
            if raw_length is None:
                return b""
            try:
                length = int(raw_length)
            except (TypeError, ValueError) as exc:
                raise _RequestBodyError(400, "invalid Content-Length") from exc
            if length < 0:
                raise _RequestBodyError(400, "invalid Content-Length")
            if length > MAX_REQUEST_BODY:
                raise _RequestBodyError(413, "request body too large")
            if length > 0:
                return self.rfile.read(length)
            return b""

        def _parse_json_object(self) -> dict[str, Any] | None:
            try:
                body = self._read_body()
            except _RequestBodyError as exc:
                self._send_json({"error": exc.message}, exc.status)
                return None

            try:
                params = json.loads(body) if body else {}
            except (json.JSONDecodeError, UnicodeDecodeError):
                self._send_json({"error": "invalid JSON"}, 400)
                return None

            if not isinstance(params, dict):
                self._send_json({"error": "JSON body must be an object"}, 400)
                return None
            return params

        def do_GET(self) -> None:
            if self.path == "/health":
                self._send_json({"status": "ok"})
            elif self.path == "/status":
                if not self._check_auth():
                    return
                self._send_json(state.status())
            elif self.path.startswith("/lineage/"):
                if not self._check_auth():
                    return
                entry_id = self.path[len("/lineage/") :].strip()
                result = state.get_lineage(entry_id)
                if "error" in result:
                    self._send_json(result, 404)
                else:
                    self._send_json(result)
            else:
                self._send_json({"error": "not found"}, 404)

        def do_POST(self) -> None:
            if not self._check_auth():
                return

            params = self._parse_json_object()
            if params is None:
                return

            if self.path == "/search":
                if "query" not in params:
                    self._send_json({"error": "missing 'query' field"}, 400)
                    return
                results = state.search(params)
                self._send_json({"results": results, "count": len(results)})

            elif self.path == "/reindex":
                result = state.reindex()
                self._send_json(result)

            elif self.path == "/ingest":
                entries = params.get("entries", [])
                if not isinstance(entries, list) or not entries:
                    self._send_json({"error": "missing 'entries' field"}, 400)
                    return
                result = state.ingest(entries)
                self._send_json(result)

            elif self.path == "/consolidate":
                dry_run = params.get("dry_run", False)
                if not isinstance(dry_run, bool):
                    self._send_json({"error": "'dry_run' must be a boolean"}, 400)
                    return
                result = state.consolidate(dry_run=dry_run)
                self._send_json(result)

            elif self.path == "/bus/post":
                result = state.post_bus(params)
                if "error" in result:
                    self._send_json({"error": result["error"]}, 400)
                else:
                    self._send_json(result)

            elif self.path == "/arbiter/evaluate":
                if "operation" not in params:
                    self._send_json({"error": "missing 'operation' field"}, 400)
                    return
                result = state.evaluate_arbiter(params)
                self._send_json(result)

            else:
                self._send_json({"error": "not found"}, 404)

    return OpenBrainHandler


def run_server(
    *,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    state_dir: str | Path | None = None,
    ledger_path: str | Path | None = None,
    auth_token: str | None = None,
) -> None:
    """Start the Open Brain HTTP server.

    Auth is fail-closed. OPEN_BRAIN_TOKEN or auth_token must be set;
    otherwise every endpoint except GET /health returns 401.
    """
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    token = auth_token or os.environ.get("OPEN_BRAIN_TOKEN")
    if token:
        logger.info("Bearer token auth enabled")
    else:
        logger.warning(
            "No auth token configured — denying all non-health requests (fail-closed)"
        )

    logger.info("Initializing Open Brain...")
    brain_state = OpenBrainState(state_dir=state_dir, ledger_path=ledger_path)
    logger.info(
        "Index ready: %d entries, %d terms",
        brain_state.index.total_docs,
        len(brain_state.index.inverted_index),
    )

    handler = _make_handler(brain_state, auth_token=token)
    server = OpenBrainHTTPServer((host, port), handler)
    logger.info("Open Brain listening on %s:%d", host, port)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("Shutting down...")
        server.shutdown()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Open Brain HTTP Server -- knowledge compiler for multi-agent systems",
    )
    parser.add_argument(
        "--host",
        default=DEFAULT_HOST,
        help=f"Bind address (default: {DEFAULT_HOST})",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"Port (default: {DEFAULT_PORT})",
    )
    parser.add_argument(
        "--bind",
        help="host:port shorthand (e.g., 0.0.0.0:11435)",
    )
    parser.add_argument(
        "--state-dir",
        help="Override state directory",
    )
    parser.add_argument(
        "--ledger",
        help="Override ledger path",
    )

    args = parser.parse_args(argv)

    host = args.host
    port = args.port
    if args.bind:
        parts = args.bind.rsplit(":", 1)
        host = parts[0]
        if len(parts) > 1:
            port = int(parts[1])

    run_server(
        host=host,
        port=port,
        state_dir=args.state_dir,
        ledger_path=args.ledger,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
