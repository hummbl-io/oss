# Hash Chaining Layer Design

Status: draft
Scope: optional Layer 4 integrity extension for tuple accountability chains
Related: issue #29, `schemas/extensions/hash_chaining.schema.json`, `tests/test_hash_chaining.py`

## 1. Why This Matters

Tuples are append-only governance records. Without a linking primitive,
each tuple stands alone — a reviewer can inspect a single record but
cannot easily prove that an unbroken chain of custody connects a
`CONTRACT` to its `EVIDENCE` to its `ASSESS`.

Hash chaining gives tuples a tamper-evident backbone: each tuple can
optionally record the SHA-256 hash of its predecessor, so that any
after-the-fact modification of an earlier tuple breaks the chain
visible to any downstream verifier.

This is **tamper-evidence, not tamper-resistance**. Chaining detects
modification; it does not prevent it. Prevention requires external
storage guarantees, signatures, or append-only logs.

## 2. Design Goals

1. **Optional** — not every use case needs chaining. Tuples without
   `previous_hash` are valid and first-class.
2. **Stdlib only** — SHA-256 via `hashlib`, no third-party crypto.
3. **Frozen-friendly** — chaining produces a new frozen instance; the
   original tuple is never mutated.
4. **Transitive Git-commit hashing (`0.3.0`)** — `.hash` includes `previous_hash`
   (excluding only `signature`) so every chained tuple commits transitively to its
   entire ancestry. Chain-independent content identity is exposed separately via
   `.content_hash` (excludes `previous_hash`, `args_hash`, `signature`).
5. **RFC 8785 (JCS) canonical serialization** — cross-language byte-identical JSON
   across Python, TypeScript, Go, and Rust (`hummbl_tuples.canonical`).

## 3. Schema Extension

The extension is defined in
`schemas/extensions/hash_chaining.schema.json` and adds three optional
fields to any tuple:

| Field           | Type             | Purpose                                      |
|-----------------|------------------|----------------------------------------------|
| `previous_hash` | `string \| null` | SHA-256 of the predecessor tuple (64 hex)    |
| `args_hash`     | `string \| null` | SHA-256 of tool call arguments, for replay   |
| `signature`     | `string \| null` | Cryptographic signature over tuple content   |

All fields are optional (`required: []`). A tuple with none of them is
unchained; a tuple with `previous_hash` set is linked.

The `previous_hash` pattern is `^[a-f0-9]{64}$` (lowercase SHA-256 hex).

## 4. Hash Computation (`0.3.0` Transitive Model)

Per `CANONICAL_SERIALIZATION_v1.md` §5, `TypedTuple` computes two RFC 8785 (JCS)
SHA-256 digests:

- **`tuple.hash` (transitive chain hash):** `SHA256(JCS(tuple excluding {"signature"}))`.
  Because top-level `previous_hash` IS included, splicing any earlier ancestor `A -> A'`
  in a 3+ node chain `A -> B -> C` changes `B.hash`, which immediately invalidates
  `C.verify_chain(B'.hash)` and `verify_sequence([A', B', C])`.
- **`tuple.content_hash` (chain-independent content hash):**
  `SHA256(JCS(tuple excluding {"previous_hash", "args_hash", "signature"}))`.
  Use for content deduplication across chains. For unchained tuples (`previous_hash=None`,
  no `args_hash`), `tuple.hash == tuple.content_hash`.

## 5. API

### 5.1 `with_chain(previous_hash) -> TypedTuple`

Returns a **new** frozen tuple with `previous_hash` set. The original
instance is unchanged. Passing `None` clears the chain link.

Raises `TypeError` if the tuple class does not declare a `previous_hash`
field.

### 5.2 `verify_chain(predecessor_hash) -> bool`

Returns `True` if `self.previous_hash` equals `predecessor_hash`, or if
both are `None` (unchained). Returns `False` on mismatch.

### 5.3 `verify_sequence(tuples, *, require_genesis=True) -> bool`

Verifies full transitive chain integrity across an ordered sequence: checks
that `tuples[0].previous_hash is None` (when `require_genesis=True`) and that
`tuples[i].verify_chain(tuples[i - 1].hash)` holds for every `i >= 1`.

## 6. Worked Examples

Three examples live in `examples/hash_chaining/`:

| File             | Tuple type | Role                  | `previous_hash` |
|------------------|------------|-----------------------|-----------------|
| `chain_step1.json` | `CONTRACT`  | Genesis (chain root)  | `null`          |
| `chain_step2.json` | `EVIDENCE`  | Linked to step 1      | 64-hex          |
| `chain_step3.json` | `ASSESS`    | Linked to step 2      | 64-hex          |

The genesis tuple has `previous_hash: null`. Each subsequent tuple
records the hash of its predecessor. Tampering with any earlier tuple
changes its hash, which breaks the `verify_chain` check at the next
tuple in the chain.

## 7. Non-Goals

- **No signature verification** — the `signature` field is reserved but
  signing/verification is out of scope for this extension. It will be
  addressed by a separate cryptographic-signature extension.
- **No chain storage** — this extension defines the on-tuple field and
  the pairwise verify primitive. Chain storage, indexing, and retrieval
  are system-level concerns.
- **No consensus** — there is no notion of a canonical chain. Multiple
  chains can coexist; verification is local to a given sequence.

## 8. Security Considerations

- **SHA-256** is used for hash chaining. As of 2026, SHA-256 has no
  practical collision or preimage attacks.
- **Tamper-evidence only** — an attacker who can rewrite the entire
  chain can recompute all hashes. This extension detects modification
  against a stored reference, not against an adversary who controls
  storage.
- **Deterministic JSON** — `sort_keys=True` is required. Any consumer
  that recomputes hashes must use the same serialization or verification
  will fail silently.
- **Field exclusion** — any future integrity-layer field added to
  `TypedTuple` must also be excluded from the hash payload, or chaining
  will break. The exclusion list is in `TypedTuple.hash` and must be
  kept in sync with the schema extension.
