"""Schema loader for bundled HUMMBL contract schemas.

Discovers and loads JSON Schema files from the schemas/ directory
shipped with the package.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

# Root of the schemas directory, relative to this file's package
_SCHEMAS_DIR = Path(__file__).resolve().parent.parent / "schemas"


def _schema_name(path: Path) -> str:
    """Convert a schema file path to a logical name.

    Example: schemas/cognition/clp.ledger_entry.schema.json -> cognition/clp.ledger_entry
    """
    relative = path.relative_to(_SCHEMAS_DIR)
    name = relative.as_posix()
    # Strip .schema.json or .json suffix
    if name.endswith(".schema.json"):
        name = name[: -len(".schema.json")]
    elif name.endswith(".json"):
        name = name[: -len(".json")]
    return name


def list_schemas() -> list[str]:
    """List all available schema names.

    Returns sorted list of schema names like:
        ['cognition/clp.ledger_entry', 'governance/governor_decision_record', ...]
    """
    if not _SCHEMAS_DIR.exists():
        return []
    schemas = []
    for path in sorted(_SCHEMAS_DIR.rglob("*.json")):
        if path.name == ".gitkeep":
            continue
        schemas.append(_schema_name(path))
    return schemas


def _resolve_schema_file(name: str) -> Path:
    """Resolve a logical schema name strictly within _SCHEMAS_DIR."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Schema name must be a non-empty string")
    if "\x00" in name or "\\" in name or name.startswith("/") or ":" in name:
        raise ValueError(f"Invalid schema name: {name!r}")
    if ".." in Path(name).parts:
        raise ValueError(f"Schema name must not contain path traversal: {name!r}")
    if any(part in ("", ".") for part in name.split("/")):
        raise ValueError(f"Invalid schema name: {name!r}")

    base = _SCHEMAS_DIR.resolve()
    for suffix in (".schema.json", ".json"):
        candidate = (base / f"{name}{suffix}").resolve()
        try:
            candidate.relative_to(base)
        except ValueError as exc:
            raise ValueError(
                f"Schema name escapes schemas directory: {name!r}"
            ) from exc
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(f"Schema not found: {name!r}")


def load_schema(name: str) -> dict[str, Any]:
    """Load a schema by logical name.

    Args:
        name: Schema name like 'cognition/clp.ledger_entry' or
              'governance/governor_decision_record'.

    Returns:
        Parsed JSON Schema dict.

    Raises:
        ValueError: If *name* is invalid or attempts path traversal.
        FileNotFoundError: If the schema file does not exist.
    """
    try:
        path = _resolve_schema_file(name)
    except FileNotFoundError as exc:
        available = list_schemas()
        raise FileNotFoundError(
            f"Schema not found: {name!r}. Available schemas: {available}"
        ) from exc
    return json.loads(path.read_text(encoding="utf-8"))


def schema_path(name: str) -> Path:
    """Return the filesystem path for a schema by logical name.

    Raises:
        ValueError: If *name* is invalid or attempts path traversal.
        FileNotFoundError: If the schema file does not exist.
    """
    return _resolve_schema_file(name)
