from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from pathlib import Path


def _extract_sarif_runs(document: object, path: Path) -> list[dict[str, object]]:
    if not isinstance(document, dict):
        raise TypeError(f"SARIF document in {path} must be a JSON object")
    runs = document.get("runs", [])
    if not isinstance(runs, list):
        raise TypeError(f"SARIF 'runs' in {path} must be a list")
    validated: list[dict[str, object]] = []
    for run in runs:
        if not isinstance(run, dict):
            raise TypeError(f"SARIF run entry in {path} must be a JSON object")
        validated.append(run)
    return validated


def summarize_sarif(directory: Path) -> tuple[int, dict[str, int]]:
    sarif_paths = sorted(directory.rglob("*.sarif"))
    if not sarif_paths:
        raise FileNotFoundError(f"no SARIF files found under {directory}")

    rule_counts: Counter[str] = Counter()
    for path in sarif_paths:
        document = json.loads(path.read_text(encoding="utf-8"))
        for run in _extract_sarif_runs(document, path):
            results = run.get("results", [])
            if not isinstance(results, list):
                raise TypeError(f"SARIF 'results' in {path} must be a list")
            for result in results:
                if not isinstance(result, dict):
                    raise TypeError(f"SARIF result entry in {path} must be a JSON object")
                raw_rule = result.get("ruleId")
                rule_id = raw_rule if isinstance(raw_rule, str) and raw_rule else "unknown-rule"
                rule_counts[rule_id] += 1

    return len(sarif_paths), dict(sorted(rule_counts.items()))


def render_summary(file_count: int, rule_counts: dict[str, int]) -> str:
    finding_count = sum(rule_counts.values())
    lines = [
        "# CodeQL local SARIF gate",
        "",
        f"SARIF files: {file_count}",
        f"Findings: {finding_count}",
    ]
    if rule_counts:
        lines.extend(["", "## Rules"])
        lines.extend(f"- {rule_id}: {count}" for rule_id, count in rule_counts.items())
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Fail on CodeQL SARIF findings without printing result messages.",
    )
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()

    try:
        file_count, rule_counts = summarize_sarif(args.directory)
    except (FileNotFoundError, json.JSONDecodeError, TypeError) as exc:
        print(f"CodeQL SARIF gate error: {exc}")
        return 2

    summary = render_summary(file_count, rule_counts)
    print(summary, end="")

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with Path(summary_path).open("a", encoding="utf-8") as handle:
            handle.write(summary)

    return 1 if rule_counts else 0


if __name__ == "__main__":
    raise SystemExit(main())
