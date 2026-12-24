# HUMMBL Tuple Reference Implementations

Cross-language reference implementations of the HUMMBL Typed Tuple specification.

All implementations produce **byte-identical** canonical JSON and SHA-256 hashes
per [CANONICAL_SERIALIZATION_v1.md](../docs/specs/CANONICAL_SERIALIZATION_v1.md).

## Implementations

| Language | Directory | Conformance vectors | Dependencies |
|----------|-----------|---------------------|--------------|
| Python | `python/` | 24 of 24 | stdlib only |
| TypeScript | `typescript/` | 24 of 24 | Node.js stdlib |
| Go | `go/` | 24 of 24 | stdlib only |
| Rust | `rust/` | 24 of 24 | serde_json, sha2 |

Checked on 2026-12-24 with `python reference_impl/cross_lang_verify.py`.

## Canonical Serialization Rules

1. **Compact JSON** — no whitespace between tokens
2. **Sorted keys** — UTF-16 code-unit order (not locale-dependent)
3. **Raw UTF-8** — non-ASCII characters not `\u`-escaped
4. **Null keys omitted** — absent key = null; a null inside an array stays
5. **Shortest numbers** — `0.75` → `0.75`, `1.0` → `1`, `0.0000001` → `1e-7` (RFC 8785)
6. **Arrays preserve order** — do not sort array elements
7. **Two hashes** — `.hash` leaves out only `signature`; `.content_hash` also leaves out `previous_hash`, `previous_hashes` and `args_hash`

## Running Tests

### Python
```bash
python validate_examples.py
```

### TypeScript
```bash
npx ts-node conformance_test.ts
```

### Go
```bash
cd go && go test -v
```

### Rust
```bash
cd rust && cargo test
```

### Cross-Language Verification
```bash
python cross_lang_verify.py
```

## Conformance

Each implementation must pass the [conformance vectors](conformance_vectors.jsonl)
and produce identical SHA-256 hashes for the same logical tuple.
