"""Local stdio MCP server for hummbl-gitops.

Exposes the gitops loop as JSON-RPC tools via the Model Context Protocol.
Transport: local stdio (no network, no port). This is the MVP transport.

Future: remote MCP server over HTTP for fleet-wide tool access. The tool
schema will be identical; only the transport changes.

Tools (8):
    pre_push_check     — Run local CI + agent review before push
    pre_pr_gate        — Check branch readiness before PR creation
    claim_review       — Claim a review aspect on a PR
    review_coverage    — Query coverage matrix for a PR
    watch_ci           — Start/stop CI watching for a PR
    check_main_moved   — Check if origin/main advanced
    sync_receipts      — Pull and verify CI receipts
    auto_rebase        — Rebase stale branches
"""

from __future__ import annotations

import json
import sys
from typing import Any

from . import __version__

# --- Tool definitions ---

TOOLS = [
    {
        "name": "pre_push_check",
        "description": (
            "Run CI contract locally before push. Scopes checks to the diff. "
            "Returns per-check results (pass/fail) and overall verdict."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo": {"type": "string", "description": "Path to target repo", "default": "."},
                "full_contract": {
                    "type": "boolean",
                    "description": "Run all checks including install-smoke and arbiter",
                    "default": False,
                },
            },
        },
    },
    {
        "name": "pre_pr_gate",
        "description": (
            "Check branch readiness before PR creation. Verifies branch freshness, "
            "conflict risk, scope, and PR metadata."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo": {"type": "string", "default": "."},
                "branch": {"type": "string", "description": "Branch to check"},
            },
        },
    },
    {
        "name": "claim_review",
        "description": (
            "Claim a review aspect on a PR to prevent duplicate work. "
            "Aspects: security, logic, tests, docs, style, ci, performance, breaking."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "pr": {"type": "integer", "description": "PR number"},
                "aspect": {"type": "string", "description": "Review aspect to claim"},
                "agent": {"type": "string", "description": "Agent name", "default": "devin"},
            },
            "required": ["pr", "aspect"],
        },
    },
    {
        "name": "review_coverage",
        "description": "Query the review coverage matrix for a PR. Shows which aspects have been reviewed.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "pr": {"type": "integer", "description": "PR number"},
            },
            "required": ["pr"],
        },
    },
    {
        "name": "watch_ci",
        "description": (
            "Watch CI status for a PR. Polls at the given interval and returns "
            "when CI completes (pass or fail). Posts CI_COMPLETED to bus."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "pr": {"type": "integer", "description": "PR number (0 for all open PRs)"},
                "interval": {"type": "integer", "description": "Poll interval in seconds", "default": 60},
                "max_polls": {"type": "integer", "description": "Max poll cycles", "default": 10},
            },
        },
    },
    {
        "name": "check_main_moved",
        "description": "Check if origin/main advanced relative to local. Reports stale branches.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo": {"type": "string", "default": "."},
            },
        },
    },
    {
        "name": "sync_receipts",
        "description": (
            "Pull CI receipts and verify them. Loose mode (default) stores receipts "
            "and posts RECEIPT_VERIFIED. Tight mode (requires [governance] extra) "
            "verifies against K11 receipt integrity monitor."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo": {"type": "string", "default": "."},
                "pr": {"type": "integer", "description": "Specific PR (default: all recent)"},
                "tight": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "auto_rebase",
        "description": (
            "Detect stale branches and optionally rebase. Without --execute, reports "
            "which branches can be cleanly rebased. With --execute, performs the rebase."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo": {"type": "string", "default": "."},
                "branch": {"type": "string", "description": "Specific branch"},
                "execute": {"type": "boolean", "default": False},
            },
        },
    },
]


def _tool_error(message: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": message}], "isError": True}


def _parse_int_arg(
    value: Any,
    *,
    name: str,
    minimum: int = 0,
    maximum: int | None = None,
) -> tuple[int | None, str | None]:
    if isinstance(value, bool) or not isinstance(value, int):
        return None, f"Invalid {name}: expected integer"
    if value < minimum:
        return None, f"Invalid {name}: must be >= {minimum}"
    if maximum is not None and value > maximum:
        return None, f"Invalid {name}: must be <= {maximum}"
    return value, None


def _parse_repo_arg(arguments: dict[str, Any]) -> tuple[str | None, str | None]:
    repo = arguments.get("repo", ".")
    if not isinstance(repo, str) or not repo.strip():
        return None, "Invalid repo: expected non-empty string"
    return repo, None


def _tool_pre_push_check(arguments: dict[str, Any]) -> dict[str, Any]:
    from pathlib import Path

    from hummbl_gitops.forward.local_ci import run_local_ci

    repo, err = _parse_repo_arg(arguments)
    if err or repo is None:
        return _tool_error(err or "Invalid repo")
    full_contract = arguments.get("full_contract", False)
    if not isinstance(full_contract, bool):
        return _tool_error("Invalid full_contract: expected boolean")
    result = run_local_ci(Path(repo), full_contract=full_contract)
    return {"content": [{"type": "text", "text": result.summary()}]}


def _tool_watch_ci(arguments: dict[str, Any]) -> dict[str, Any]:
    from hummbl_gitops.return_.ci_watcher import get_open_pr_numbers, watch_prs

    pr, err = _parse_int_arg(arguments.get("pr", 0), name="pr", minimum=0)
    if err or pr is None:
        return _tool_error(err or "Invalid pr")
    interval, err = _parse_int_arg(
        arguments.get("interval", 60), name="interval", minimum=5, maximum=3600
    )
    if err or interval is None:
        return _tool_error(err or "Invalid interval")
    max_polls, err = _parse_int_arg(
        arguments.get("max_polls", 10), name="max_polls", minimum=1, maximum=100
    )
    if err or max_polls is None:
        return _tool_error(err or "Invalid max_polls")

    pr_numbers = [pr] if pr > 0 else get_open_pr_numbers()
    if not pr_numbers:
        return {"content": [{"type": "text", "text": "No open PRs to watch."}]}

    results = watch_prs(
        pr_numbers=pr_numbers,
        interval_seconds=interval,
        max_polls=max_polls,
    )
    if not results:
        return {"content": [{"type": "text", "text": "No CI completions detected."}]}
    lines = [r.completion.to_bus_message() for r in results if r.completion]
    return {"content": [{"type": "text", "text": "\n".join(lines)}]}


def _tool_check_main_moved(arguments: dict[str, Any]) -> dict[str, Any]:
    from pathlib import Path

    from hummbl_gitops.return_.main_moved import check_main_moved

    repo, err = _parse_repo_arg(arguments)
    if err or repo is None:
        return _tool_error(err or "Invalid repo")
    result = check_main_moved(Path(repo))
    if result is None:
        return {"content": [{"type": "text", "text": "No remote tracking branch found."}]}
    return {"content": [{"type": "text", "text": result.to_bus_message()}]}


def _tool_auto_rebase(arguments: dict[str, Any]) -> dict[str, Any]:
    from pathlib import Path

    from hummbl_gitops.return_.auto_rebase import check_stale_branches

    repo, err = _parse_repo_arg(arguments)
    if err or repo is None:
        return _tool_error(err or "Invalid repo")
    stale = check_stale_branches(Path(repo))
    if not stale:
        return {"content": [{"type": "text", "text": "No stale branches."}]}
    lines = [f"{b.branch}: behind={b.behind} can_rebase={b.can_rebase}" for b in stale]
    return {"content": [{"type": "text", "text": "\n".join(lines)}]}


def _tool_claim_review(arguments: dict[str, Any]) -> dict[str, Any]:
    from hummbl_gitops.protocol import REVIEW_ASPECTS, ReviewClaim, validate_aspect
    from hummbl_gitops.remote.coverage_matrix import record_review

    pr, err = _parse_int_arg(arguments.get("pr"), name="pr", minimum=1)
    if err or pr is None:
        return _tool_error(err or "Missing required argument: pr")
    aspect = arguments.get("aspect", "")
    if not isinstance(aspect, str) or not validate_aspect(aspect):
        return _tool_error(
            f"Invalid aspect: {aspect}. Valid: {', '.join(sorted(REVIEW_ASPECTS))}"
        )
    agent = arguments.get("agent", "devin")
    if not isinstance(agent, str) or not agent.strip():
        return _tool_error("Invalid agent: expected non-empty string")
    claim = ReviewClaim(
        pr_number=pr,
        aspect=aspect,
        agent=agent.strip(),
        host="unknown",
    )
    record_review(pr, agent.strip(), aspect)
    return {"content": [{"type": "text", "text": claim.to_bus_message()}]}


def _tool_review_coverage(arguments: dict[str, Any]) -> dict[str, Any]:
    from hummbl_gitops.remote.coverage_matrix import get_coverage

    pr, err = _parse_int_arg(arguments.get("pr"), name="pr", minimum=1)
    if err or pr is None:
        return _tool_error(err or "Missing required argument: pr")
    coverage = get_coverage(pr)
    return {"content": [{"type": "text", "text": coverage.summary()}]}


def _tool_sync_receipts(arguments: dict[str, Any]) -> dict[str, Any]:
    from pathlib import Path

    from hummbl_gitops.return_.receipt_sync import sync_receipts

    repo, err = _parse_repo_arg(arguments)
    if err or repo is None:
        return _tool_error(err or "Invalid repo")
    raw_pr = arguments.get("pr")
    pr_number: int | None = None
    if raw_pr is not None:
        pr_number, err = _parse_int_arg(raw_pr, name="pr", minimum=1)
        if err:
            return _tool_error(err)
    tight = arguments.get("tight", False)
    if not isinstance(tight, bool):
        return _tool_error("Invalid tight: expected boolean")
    result = sync_receipts(Path(repo), pr_number=pr_number, tight=tight)
    return {"content": [{"type": "text", "text": result.summary()}]}


def _tool_pre_pr_gate(_arguments: dict[str, Any]) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": "pre_pr_gate: not yet implemented (Phase 2)"}]}


_TOOL_DISPATCH = {
    "pre_push_check": _tool_pre_push_check,
    "watch_ci": _tool_watch_ci,
    "check_main_moved": _tool_check_main_moved,
    "auto_rebase": _tool_auto_rebase,
    "claim_review": _tool_claim_review,
    "review_coverage": _tool_review_coverage,
    "sync_receipts": _tool_sync_receipts,
    "pre_pr_gate": _tool_pre_pr_gate,
}


def handle_tool_call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Handle a single tool call and return the result."""
    if not isinstance(arguments, dict):
        return _tool_error("Invalid arguments: expected an object")
    handler = _TOOL_DISPATCH.get(name)
    if handler is None:
        return _tool_error(f"Unknown tool: {name}")
    return handler(arguments)


def _dispatch_rpc(request: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Dispatch a single validated JSON-RPC dict. Returns (response, should_stop)."""
    method = request.get("method", "")
    req_id = request.get("id")
    params = request.get("params", {})
    if not isinstance(params, dict):
        params = {}

    if method == "initialize":
        return (
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "hummbl-gitops", "version": __version__},
                },
            },
            False,
        )
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}, False
    if method == "shutdown":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}, True
    if method == "tools/call":
        tool_name = params.get("name", "")
        tool_args = params.get("arguments", {})
        if not isinstance(tool_args, dict):
            return (
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {
                        "code": -32602,
                        "message": "Invalid params: arguments must be an object",
                    },
                },
                False,
            )
        try:
            result = handle_tool_call(tool_name, tool_args)
            return {"jsonrpc": "2.0", "id": req_id, "result": result}, False
        except Exception as e:  # noqa: BLE001 - tool-call boundary: convert to JSON-RPC error
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32603, "message": str(e)},
            }, False
    return (
        {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        },
        False,
    )


def serve_stdio() -> None:
    """Serve MCP over stdio. Reads JSON-RPC from stdin, writes to stdout.

    This is a minimal stdio loop implementing the MCP protocol.
    For production use, consider using the `mcp` Python package.
    """
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue

        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            response = {"jsonrpc": "2.0", "error": {"code": -32700, "message": "Parse error"}}
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()
            continue

        if not isinstance(request, dict):
            response = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32600, "message": "Invalid Request"},
            }
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()
            continue

        response, should_stop = _dispatch_rpc(request)
        sys.stdout.write(json.dumps(response) + "\n")
        sys.stdout.flush()
        if should_stop:
            break


def main() -> int:
    """Entry point for hummbl-gitops-mcp."""
    serve_stdio()
    return 0


if __name__ == "__main__":
    sys.exit(main())
