# Canonical Tuple Serialization v1

Status: v2 (RFC 8785 / JCS — adopted in `hummbl-tuples` 0.3.0)
Scope: cross-language byte-identical serialization for HUMMBL tuples
Related: TUPLES_v2.md, HASH_CHAINING_DESIGN.md, conformance/spec.md, issue #33

## 1. Purpose

A tuple's content hash must be identical regardless of which programming language
serialized it. Without canonical serialization, the hash chain breaks silently
across languages: Python, TypeScript, Rust, and Go all serialize JSON differently
in key ordering, float formatting, whitespace, and Unicode handling.

This spec defines the single canonical form. All language implementations MUST
produce byte-identical output for the same logical tuple.

## 2. Design Goals

1. **Byte-identical across languages** — same tuple, same bytes, same hash
2. **Simple enough to implement in any language** — no exotic algorithms
3. **Stable** — the canonical form does not change between versions
4. **Forward-compatible** — new fields can be added without breaking existing hashes
5. **Hash-excludes-integrity** — integrity-layer fields excluded from content hash (per HASH_CHAINING_DESIGN.md)

## 3. Canonical Serialization Rules

### 3.1 Encoding

- UTF-8, no BOM
- JSON object (not array, not bare value)
- Compact form: no whitespace between tokens, no trailing whitespace
- No trailing newline (the changelog appends `\n` as record separator)
- Field order: keys sorted lexicographically by UTF-8 code point order (see §4)

### 3.2 String Escaping

- Standard JSON string escaping per RFC 8259
- `\u` escape ONLY for characters that require it (control characters U+0000-U+001F)
- ASCII printable characters (U+0020-U+007E) are NOT `\u`-escaped
- Non-ASCII characters (U+0080 and above) are emitted as raw UTF-8 bytes, NOT `\u`-escaped
  - Rationale: `\u` escaping is locale-dependent in some implementations; raw UTF-8 is unambiguous
  - This means the canonical form is NOT ASCII-safe — it contains raw UTF-8 bytes
  - Transport layers that require ASCII safety must apply base64 or similar AFTER canonical serialization

### 3.3 Numbers (RFC 8785 §3.2.2.3 / ECMAScript `Number::toString`)

- **Standard:** Exact **RFC 8785 (JCS)** shortest round-trip IEEE-754 representation
  (matching ECMAScript `Number::toString` / `JSON.stringify` for finite numbers).
- **Zero / integer-valued floats:** `0.0` and `-0.0` → `0`; `1.0` → `1`; `42.0` → `42`
  (eliminates cross-language `int` vs `float` divergence across Python, JS/TS, Go, and Rust).
- **Fractional & scientific boundaries:**
  - Fixed notation for `1e-6 <= |x| < 1e21`: `0.75`, `0.00001`, `0.000001`, `100000000000000000000`
  - Exponential notation for `|x| < 1e-6` or `|x| >= 1e21`: `1e-7`, `1e+21`, `1e+30`
- **Non-finite numbers forbidden:** `NaN`, `+Infinity`, and `-Infinity` are invalid per
  RFC 8259 / RFC 8785 and MUST raise an error at serialization time.
- **Why v1 4-decimal stringification was replaced in 0.3.0:**
  - Truncating to 4dp caused silent hash collisions on small floats (`0.00001` vs `0.00004`),
  - Round-half-to-even (Python) diverged from round-half-away-from-zero (JS `toFixed`),
  - Emitting quoted strings for numeric fields violated HUMMBL's own JSON Schemas (`"type": "number"`).

### 3.4 Null and Absent

- `null` values are **omitted** (absent key = null, present key = explicit value)
- This is the existing convention in both Python implementations
- An explicit `null` in input is treated the same as an absent key

### 3.5 Arrays

- Preserve insertion order (do NOT sort array elements)
- Arrays of objects: each object is serialized with sorted keys, but array order is preserved
- Empty arrays: `[]` (present, not omitted)

### 3.6 Booleans

- `true` or `false` (lowercase, per JSON spec)

## 4. Key Ordering (RFC 8785 §3.2.3 — UTF-16 Code Units)

Keys are sorted by **UTF-16 code-unit order** per RFC 8785 §3.2.3 (identical to
UTF-8 byte order for all ASCII and Basic Multilingual Plane U+0000–U+FFFF keys,
and exact across astral U+10000+ keys):

- Python: `sorted(keys, key=lambda s: s.encode("utf-16-be"))`
- TypeScript/JavaScript: `keys.sort((a, b) => (a < b ? -1 : a > b ? 1 : 0))`
- Go: compare `utf16.Encode([]rune(a))` vs `utf16.Encode([]rune(b))`
- Rust: `keys.sort_by(|a, b| a.encode_utf16().cmp(b.encode_utf16()))`

## 5. Hash Computation (Transitive `.hash` vs. Chain-Independent `.content_hash`)

As of `hummbl-tuples` 0.3.0, two explicit SHA-256 digests are defined over RFC 8785
canonical JSON (UTF-8 bytes, lowercase 64-char hex):

1. **Transitive hash (`.hash` / `canonical_hash`) — default for chaining and signing:**
   - Excludes **only `signature`**.
   - **Includes `previous_hash`** (top-level envelope field across all 4 languages) and
     `args_hash` when present.
   - Commits transitively to the entire ancestry (Git-commit model): tampering with any
     ancestor changes its hash, propagating through every downstream `previous_hash` to
     the tip hash.
2. **Content hash (`.content_hash` / `canonical_content_hash`) — chain-independent identity:**
   - Excludes `previous_hash`, `args_hash`, and `signature`.
   - Stable across chain positions for content deduplication.
   - For unchained tuples (`previous_hash` absent/null and `args_hash` absent),
     `tuple.hash == tuple.content_hash`.

## 6. Separator Standard

**Canonical:** compact separators — `","` and `":"` (no spaces)

This matches `basen_tuple.py` (the runtime implementation). The `base.py` (spec
implementation) must be updated to use compact separators.

**Rationale:** compact form is smaller, produces consistent bytes, and is the
convention in hash-chain systems (Bitcoin, IPFS, etc.).

## 7. Field Naming Convention

All tuple field names are:
- ASCII (no non-ASCII field names)
- snake_case (lowercase with underscores)
- No leading or trailing underscores
- Maximum length: 64 characters

This ensures key ordering is unambiguous across all implementations.

## 8. Language Implementation Notes

### Python
```python
import json


def canonical_json(obj: dict) -> str:
    return json.dumps(obj, separators=(",", ":"), sort_keys=True, ensure_ascii=False)
```

### TypeScript
```typescript
function canonicalJson(obj: Record<string, unknown>): string {
  return JSON.stringify(sortKeysByUtf8(obj));
}
function sortKeysByUtf8(obj: Record<string, unknown>): Record<string, unknown> {
  const sorted: Record<string, unknown> = {};
  const keys = Object.keys(obj).sort((a, b) =>
    Buffer.compare(Buffer.from(a, 'utf-8'), Buffer.from(b, 'utf-8'))
  );
  for (const key of keys) {
    const val = obj[key];
    if (val === null || val === undefined) continue;
    if (typeof val === 'number' && !Number.isInteger(val)) {
      sorted[key] = val.toFixed(4);
    } else {
      sorted[key] = val;
    }
  }
  return sorted;
}
```

### Rust
```rust
// Use serde_json with BTreeMap (auto-sorts keys by byte order)
// Floats must be string-serialized before serde_json::to_string
// See reference_impl/rust/src/lib.rs for full implementation
```

### Go
```go
// Use sort.Strings(keys) for key ordering (byte order = UTF-8 code point order)
// Custom encoder for compact JSON with raw UTF-8 and float string-serialization
// See reference_impl/go/tuple.go for full implementation
```

## 9. Conformance

A conformant implementation MUST:
1. Produce byte-identical output to the Python reference for all test vectors
2. Sort keys by UTF-8 code point order
3. Use compact separators (no whitespace)
4. String-serialize floats with 4 decimal places
5. Omit null/absent values
6. Exclude integrity-layer fields from hash computation
7. Compute SHA-256 over the UTF-8 bytes of the canonical form

A conformant implementation MUST NOT:
1. Use locale-dependent string comparison for key sorting
2. Use default JSON.stringify without key sorting
3. Include whitespace in the output
4. Serialize floats as JSON numbers (must be strings)
5. Include integrity-layer fields in the hash payload

## 10. Test Vectors

The existing `conformance/test_vectors.jsonl` has 8 vectors. This spec requires
expanding to at least 20 vectors covering:
- Tuples with only Layer 1 fields
- Tuples with Layer 2 governance fields
- Tuples with Layer 3 domain fields
- Tuples with Layer 4 integrity fields (hash excludes these)
- Tuples with float values (verify string serialization)
- Tuples with non-ASCII string values (verify raw UTF-8)
- Tuples with nested objects (verify recursive key sorting)
- Tuples with arrays (verify insertion order preserved)
- Tuples with empty arrays
- Tuples with null values (verify omission)
- Tuples with boolean values
- Tuples with mixed types

Each vector includes the expected canonical JSON bytes and the expected SHA-256 hash.

## 11. Non-Goals

- This spec does not define transport (how tuples are sent between systems)
- This spec does not define storage (how tuples are persisted)
- This spec does not define the tuple taxonomy (what fields exist)
- This spec does not define governance (who can create tuples)
- This spec does not address natural-language content inside tuple fields (see §12)

## 12. Natural-Language Content (Future)

### 12.1 Audit of Text-Bearing Fields (2026-08-19)

Audit of all 34 schemas identified the following tuple fields that carry
natural-language text and would need `lang` tags in a future i18n extension:

| Field | Schemas | Type |
|---|---|---|
| `override_reason` | bio_override, hitl_override | Free-text justification for overriding a decision |
| `rationale` | control_mode_set | Free-text explanation of control mode choice |
| `notes` | experiment_run_assigned, path_comparison, trace_evidence_record, trace_evidence_tuple | Free-text annotations |
| `selection_rationale` | model_candidate, model_selected, posttraining_trace, transformation_candidate, transformation_selected | Free-text explanation of model/operator selection |
| `reason` | revocation | Free-text reason for revocation |
| `claim` | trace_evidence_tuple, trace_evidence_record | Free-text factual or analytical claim |
| `objective` | contract, pretraining_trace, posttraining_trace | Free-text task or training objective |
| `content` | reasoning_step | Free-text reasoning step body |

**Total: 8 field names across 17 schemas.** These are the fields that carry
natural-language text. All other string fields are identifiers, hashes, enums,
or structured values that don't require language tags.

JSON Schema metadata fields (`title`, `description`) are NOT tuple data — they
are schema documentation and do not need lang tags.

### 12.2 Future Extension Plan

For cross-language TEXT durability (English vs Japanese vs Arabic), a future
v1.1 extension may add:
- A `lang` field tag on text-bearing fields (e.g., `lang: "en"`, `lang: "ja"`)
- Unicode normalization form (NFC recommended for canonical text)
- This is deferred to v1.1 — current spec handles ASCII field names and raw UTF-8 values correctly
- When implemented, the 5 fields above are the complete set that need `lang` tags
