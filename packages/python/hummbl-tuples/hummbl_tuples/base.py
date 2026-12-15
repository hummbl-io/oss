from __future__ import annotations

import dataclasses
import hmac
import uuid
from dataclasses import dataclass, field, fields
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Sequence, Type, TypeVar

from .canonical import (
    canonical_content_hash,
    canonical_hash,
    canonical_json,
    sha256_hex,
)

T = TypeVar("T", bound="TypedTuple")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _short_id() -> str:
    return str(uuid.uuid4())[:12]


def _sha256_hex(payload: str) -> str:
    """SHA-256 hex digest of a UTF-8 encoded string."""
    return sha256_hex(payload)


@dataclass(frozen=True, slots=True, kw_only=True)
class TypedTuple:
    """Base class for all HUMMBL Typed Tuples (Layer 1).

    Layer 1 (universal): tuple_type, id, time, tuple_data
    Subclasses add Layer 2 (governance), Layer 3 (domain), Layer 4 (integrity).

    Tuples are immutable (frozen) and include a deterministic SHA-256 hash
    of their content for cryptographic integrity and chaining.
    """

    tuple_type: str
    id: str = field(default_factory=_short_id)
    time: str = field(default_factory=_utc_now)

    # -- serialisation helpers ------------------------------------------------

    @classmethod
    def _envelope_fields(cls) -> tuple[str, ...]:
        """Field names that belong in the top-level envelope."""
        return ("tuple_type", "id", "time")

    @classmethod
    def _data_fields(cls) -> tuple[str, ...]:
        """Field names that belong inside ``tuple_data``."""
        envelope = set(cls._envelope_fields())
        return tuple(f.name for f in fields(cls) if f.name not in envelope)

    def to_dict(self) -> Dict[str, Any]:
        """Produce the canonical envelope + tuple_data dict."""
        envelope: Dict[str, Any] = {}
        for name in self._envelope_fields():
            val = getattr(self, name)
            if val is not None:
                envelope[name] = val
        data: Dict[str, Any] = {}
        for name in self._data_fields():
            val = getattr(self, name)
            if val is not None:
                data[name] = val
        envelope["tuple_data"] = data
        return envelope

    def to_json(self) -> str:
        """Deterministic RFC 8785 (JCS) JSON representation.

        Canonical serialization per CANONICAL_SERIALIZATION_v1.md (v2 / RFC 8785):
        - Compact separators (no whitespace)
        - Keys sorted by UTF-16BE code-unit order (RFC 8785 §3.2.3)
        - ES6 shortest round-trip numbers (rejects NaN/Infinity)
        - Non-ASCII emitted as raw UTF-8
        - Null/None object properties omitted recursively
        """
        return canonical_json(self.to_dict())

    @property
    def hash(self) -> str:
        """Transitive SHA-256 hash over RFC 8785 canonical JSON.

        Excludes only ``signature``. Because ``previous_hash`` IS included,
        every chained tuple's hash commits transitively to its full ancestry
        (Git-commit model). For unchained tuples (``previous_hash is None``),
        ``hash == content_hash`` (unless ``args_hash`` is set).
        """
        return canonical_hash(self.to_dict())

    @property
    def content_hash(self) -> str:
        """Chain-independent SHA-256 content hash over RFC 8785 canonical JSON.

        Excludes ``previous_hash``, ``args_hash``, and ``signature`` so
        identical tuple content yields the same digest regardless of chain
        position.
        """
        return canonical_content_hash(self.to_dict())

    def with_chain(self, previous_hash: str | None) -> "TypedTuple":
        """Return a new tuple with ``previous_hash`` set to link it into a chain.

        This is an optional Layer 4 integrity operation. The returned tuple
        is a new frozen instance (the original is unchanged). If
        ``previous_hash`` is None, the chain link is cleared.

        Raises TypeError if the tuple class does not support ``previous_hash``.
        """
        if not hasattr(type(self), "previous_hash"):
            raise TypeError(
                f"{type(self).__name__} does not support hash chaining (no previous_hash field)"
            )
        updates: Dict[str, Any] = {}
        for f in fields(self):
            updates[f.name] = getattr(self, f.name)
        updates["previous_hash"] = previous_hash
        return type(self)(**updates)

    def verify_chain(self, predecessor_hash: str | None) -> bool:
        """Verify that ``self.previous_hash`` matches the given predecessor hash.

        Returns True if:
        - previous_hash is set and matches predecessor_hash, or
        - previous_hash is None and predecessor_hash is None (unchained)

        Returns False if the hashes don't match.
        Raises TypeError if the tuple class does not support previous_hash.
        """
        if not hasattr(type(self), "previous_hash"):
            raise TypeError(
                f"{type(self).__name__} does not support hash chaining (no previous_hash field)"
            )
        current = getattr(self, "previous_hash", None)
        if current is None or predecessor_hash is None:
            return current is None and predecessor_hash is None
        if not isinstance(current, str) or not isinstance(predecessor_hash, str):
            return False
        return hmac.compare_digest(
            current.encode("utf-8"), predecessor_hash.encode("utf-8")
        )

    @classmethod
    def _flatten_payload(
        cls: Type[T], data: Dict[str, Any], envelope_names: set[str]
    ) -> Dict[str, Any]:
        """Flatten nested tuple_data without allowing it to shadow envelope keys."""
        flat: Dict[str, Any] = {}
        if "tuple_data" in data:
            raw_tuple_data = data["tuple_data"]
            if not isinstance(raw_tuple_data, dict):
                raise ValueError(
                    f"{cls.__name__}.from_dict(): 'tuple_data' must be a dict, "
                    f"got {type(raw_tuple_data).__name__}"
                )
            flat.update(
                {k: v for k, v in raw_tuple_data.items() if k not in envelope_names}
            )
        for key in envelope_names:
            if key in data:
                flat[key] = data[key]
        return flat

    @classmethod
    def from_dict(cls: Type[T], data: Dict[str, Any]) -> T:
        """Create a tuple from an envelope + tuple_data dictionary.

        Accepts the canonical schema shape (top-level envelope keys plus a
        nested ``tuple_data`` object) and flattens it into keyword arguments
        for the dataclass constructor.

        Raises ValueError with field-level detail if input is invalid.
        """
        if not isinstance(data, dict):
            raise ValueError(
                f"{cls.__name__}.from_dict() expected dict, got {type(data).__name__}"
            )
        envelope_names = set(cls._envelope_fields())
        flat = cls._flatten_payload(data, envelope_names)
        # Only pass keys that correspond to declared fields.
        valid = {f.name for f in fields(cls)}
        kwargs = {k: v for k, v in flat.items() if k in valid}
        # Check for required fields without defaults.
        for f in fields(cls):
            if (
                f.default is f.default_factory is dataclasses.MISSING
                and f.name not in kwargs
            ):
                raise ValueError(
                    f"{cls.__name__}.from_dict(): missing required field '{f.name}'"
                )
        return cls(**kwargs)


# ---------------------------------------------------------------------------
# Domain-specific envelope base classes
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class IDPTuple(TypedTuple):
    """Base for IDP governance tuples (Layer 1 + 2 + 3/IDP).

    Layer 2 (governance): state, drift, tier, agent, tool
    Layer 3 (IDP): intent_id, task_id
    Layer 4 (integrity): signature
    """

    # Layer 2 — Governance (Krineia-aligned)
    state: str = "ok"
    drift: float = 0.0
    tier: int = 1
    agent: str = ""
    tool: str = ""

    # Layer 3 — IDP domain
    intent_id: str = ""
    task_id: str = ""

    # Layer 4 — Integrity
    signature: Optional[str] = None
    previous_hash: Optional[str] = None

    @classmethod
    def _envelope_fields(cls) -> tuple[str, ...]:
        return (
            "tuple_type",
            "id",
            "time",
            "state",
            "drift",
            "tier",
            "agent",
            "tool",
            "intent_id",
            "task_id",
            "signature",
            "previous_hash",
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class BaseNTuple(TypedTuple):
    """Base for BaseN experiment tuples (Layer 1 + 3/BaseN).

    Layer 3 (BaseN): problem_id, run_id, control_mode
    No Layer 2 — research tuples are not governed.
    """

    problem_id: str = ""
    run_id: str = ""
    control_mode: str = ""

    @classmethod
    def _envelope_fields(cls) -> tuple[str, ...]:
        return ("tuple_type", "id", "time", "problem_id", "run_id", "control_mode")


@dataclass(frozen=True, slots=True, kw_only=True)
class NodezeroTuple(TypedTuple):
    """Base for Nodezero experiment-control tuples (Layer 1 + 3/Nodezero).

    Layer 3 (Nodezero): run_id
    """

    run_id: str = ""

    @classmethod
    def _envelope_fields(cls) -> tuple[str, ...]:
        return ("tuple_type", "id", "time", "run_id")


@dataclass(frozen=True, slots=True, kw_only=True)
class NodezeroExperimentTuple(NodezeroTuple):
    """Nodezero tuple that also carries a problem_id."""

    problem_id: str = ""

    @classmethod
    def _envelope_fields(cls) -> tuple[str, ...]:
        return ("tuple_type", "id", "time", "problem_id", "run_id")


def verify_sequence(
    tuples: Sequence[TypedTuple],
    *,
    require_genesis: bool = True,
) -> bool:
    """Verify full transitive hash-chain integrity across an ordered sequence.

    Checks that:
    - If ``require_genesis`` is True (default), ``tuples[0].previous_hash`` is None.
    - For every ``i >= 1``, ``tuples[i].verify_chain(tuples[i - 1].hash)`` is True.

    Returns True for an empty sequence.
    Raises TypeError if any tuple in the sequence does not support chaining.
    """
    if not tuples:
        return True
    first = tuples[0]
    if not hasattr(type(first), "previous_hash"):
        raise TypeError(
            f"{type(first).__name__} does not support hash chaining (no previous_hash field)"
        )
    if require_genesis and getattr(first, "previous_hash", None) is not None:
        return False
    for prev, curr in zip(tuples, tuples[1:]):
        if not curr.verify_chain(prev.hash):
            return False
    return True
