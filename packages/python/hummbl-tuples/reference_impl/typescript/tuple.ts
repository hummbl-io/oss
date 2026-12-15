/**
 * HUMMBL Tuple TypeScript Reference Implementation
 *
 * Canonical serialization per RFC 8785 (JCS) and CANONICAL_SERIALIZATION_v1.md (v2).
 * Transitive Git-commit-style hash chaining with top-level envelope ``previous_hash``.
 * Produces byte-identical output to Python, Go, and Rust implementations.
 *
 * Zero third-party dependencies — Node.js stdlib only.
 */

import { createHash } from 'node:crypto';

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export type TupleType =
  | 'CONTRACT'
  | 'DCT'
  | 'DCTX'
  | 'SYSTEM'
  | 'EVIDENCE'
  | 'ATTEST'
  | 'PROMOTION_RECEIPT'
  | 'REVOCATION'
  | 'MODEL_CANDIDATE'
  | 'MODEL_SELECTED'
  | 'TRANSFORMATION_CANDIDATE'
  | 'TRANSFORMATION_SELECTED'
  | 'HITL_OVERRIDE'
  | 'REASONING_PATH'
  | 'PATH_COMPARISON'
  | 'TRACE_EVIDENCE'
  | 'BASE_PROFILE_ISSUED'
  | 'CONTROL_MODE_SET'
  | 'EXPERIMENT_RUN_ASSIGNED'
  | 'REGISTRY_VERSION_PINNED'
  | 'PRETRAINING_TRACE'
  | 'POSTTRAINING_TRACE'
  | 'READINESS_INFERRED'
  | 'STRAIN_FLAGGED'
  | 'WORKLOAD_INFERRED'
  | 'BIO_SIGNAL_CAPTURED'
  | 'BIO_HARM_SIGNAL'
  | 'BIO_ACTION_AUTHORIZED'
  | 'BIO_ACTION_BLOCKED'
  | 'BIO_ADAPTATION_PROPOSED'
  | 'BIO_ADAPTATION_EXECUTED'
  | 'BIO_OUTCOME_OBSERVED'
  | 'BIO_OVERRIDE';

export interface TupleData {
  [key: string]: unknown;
}

export interface TypedTuple {
  tuple_type: TupleType;
  id: string;
  time: string; // ISO 8601 UTC
  tuple_data: TupleData;
  previous_hash?: string | null;
  args_hash?: string | null;
  signature?: string | null;
  [key: string]: unknown;
}

// ---------------------------------------------------------------------------
// Canonical Serialization (RFC 8785 / JCS)
// ---------------------------------------------------------------------------

/**
 * Sort keys by UTF-16 code-unit order per RFC 8785 §3.2.3.
 * JavaScript's relational comparison (< / >) compares strings by UTF-16 code unit.
 */
function assertNoLoneSurrogate(value: string): void {
  for (let i = 0; i < value.length; i++) {
    const code = value.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff) {
      const next = value.charCodeAt(i + 1);
      if (!(next >= 0xdc00 && next <= 0xdfff)) {
        throw new RangeError(`RFC 8785 forbids lone UTF-16 surrogate U+${code.toString(16).toUpperCase()}`);
      }
      i++;
    } else if (code >= 0xdc00 && code <= 0xdfff) {
      throw new RangeError(`RFC 8785 forbids lone UTF-16 surrogate U+${code.toString(16).toUpperCase()}`);
    }
  }
}

function compareKeysUtf16(a: string, b: string): number {
  assertNoLoneSurrogate(a);
  assertNoLoneSurrogate(b);
  if (a < b) return -1;
  if (a > b) return 1;
  return 0;
}

/**
 * Recursively encode a value to RFC 8785 (JCS) canonical JSON.
 *
 * Rules:
 * - Compact separators (no whitespace)
 * - Keys sorted by UTF-16 code-unit order (RFC 8785 §3.2.3)
 * - ES6 shortest round-trip numbers via JSON.stringify; rejects NaN/Infinity
 * - Non-ASCII emitted as raw UTF-8
 * - Null/undefined object properties omitted recursively (HUMMBL convention)
 * - Arrays preserve insertion order
 */
export function canonicalJson(value: unknown): string {
  if (value === null || value === undefined) {
    return 'null';
  }
  if (typeof value === 'boolean') {
    return value ? 'true' : 'false';
  }
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) {
      throw new RangeError(`RFC 8785 forbids non-finite JSON numbers: ${String(value)}`);
    }
    return JSON.stringify(Object.is(value, -0) ? 0 : value);
  }
  if (typeof value === 'string') {
    assertNoLoneSurrogate(value);
    return JSON.stringify(value);
  }
  if (Array.isArray(value)) {
    const parts: string[] = [];
    for (let i = 0; i < value.length; i++) {
      parts.push(canonicalJson(i in value ? value[i] : null));
    }
    return '[' + parts.join(',') + ']';
  }
  if (typeof value === 'object') {
    const obj = value as Record<string, unknown>;
    const keys = Object.keys(obj).sort(compareKeysUtf16);
    const parts: string[] = [];
    for (const key of keys) {
      const v = obj[key];
      if (v === null || v === undefined) continue;
      assertNoLoneSurrogate(key);
      parts.push(`${JSON.stringify(key)}:${canonicalJson(v)}`);
    }
    return '{' + parts.join(',') + '}';
  }
  throw new TypeError(`Unsupported type for JCS canonicalization: ${typeof value}`);
}

// ---------------------------------------------------------------------------
// Hash Computation (Git-commit transitive model + chain-independent contentHash)
// ---------------------------------------------------------------------------

const SIGNATURE_ONLY_EXCLUDE = new Set(['signature']);
const CONTENT_HASH_EXCLUDE = new Set([
  'previous_hash',
  'previous_hashes',
  'args_hash',
  'signature',
]);

function stripFields(
  obj: Record<string, unknown>,
  exclude: Set<string>,
): Record<string, unknown> {
  const cleaned: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(obj)) {
    if (exclude.has(k) || v === null || v === undefined) continue;
    if (k === 'tuple_data' && typeof v === 'object' && !Array.isArray(v)) {
      const td: Record<string, unknown> = {};
      for (const [dk, dv] of Object.entries(v as Record<string, unknown>)) {
        if (exclude.has(dk) || dv === null || dv === undefined) continue;
        td[dk] = dv;
      }
      cleaned[k] = td;
    } else {
      cleaned[k] = v;
    }
  }
  return cleaned;
}

/**
 * Compute SHA-256 hex digest of a UTF-8 string.
 */
export function sha256Hex(data: string): string {
  return createHash('sha256').update(data, 'utf-8').digest('hex');
}

/**
 * Compute transitive SHA-256 hash over RFC 8785 canonical JSON.
 *
 * Excludes only ``signature``; includes ``previous_hash`` so every chained
 * tuple commits transitively to its entire ancestry.
 */
export function tupleHash(tuple: TypedTuple | Record<string, unknown>): string {
  const cleaned = stripFields(tuple as Record<string, unknown>, SIGNATURE_ONLY_EXCLUDE);
  return sha256Hex(canonicalJson(cleaned));
}

/**
 * Compute chain-independent SHA-256 content hash over RFC 8785 canonical JSON.
 *
 * Excludes ``previous_hash``, ``args_hash``, and ``signature``.
 */
export function contentHash(tuple: TypedTuple | Record<string, unknown>): string {
  const cleaned = stripFields(tuple as Record<string, unknown>, CONTENT_HASH_EXCLUDE);
  return sha256Hex(canonicalJson(cleaned));
}

// ---------------------------------------------------------------------------
// Tuple Construction & Hash Chaining (Top-level envelope previous_hash)
// ---------------------------------------------------------------------------

export function createTuple(
  tupleType: TupleType,
  id: string,
  tupleData: TupleData,
  time?: string,
): TypedTuple {
  return {
    tuple_type: tupleType,
    id,
    time: time ?? new Date().toISOString().replace(/\.\d+Z$/, 'Z'),
    tuple_data: tupleData,
  };
}

export function tupleToJson(tuple: TypedTuple): string {
  return canonicalJson(tuple);
}

/**
 * Add or clear top-level envelope ``previous_hash`` (returns new tuple).
 */
export function withChain(tuple: TypedTuple, previousHash: string | null): TypedTuple {
  const copy: TypedTuple = { ...tuple, tuple_data: { ...tuple.tuple_data } };
  if (previousHash === null) {
    delete copy.previous_hash;
  } else {
    copy.previous_hash = previousHash;
  }
  return copy;
}

/**
 * Verify that ``tuple.previous_hash`` matches ``expectedHash``.
 */
export function verifyChain(
  tuple: TypedTuple,
  expectedHash: string | null,
): boolean {
  const actualHash = (tuple.previous_hash as string | undefined) ?? null;
  if (expectedHash === null && actualHash === null) return true;
  if (expectedHash === null || actualHash === null) return false;
  return actualHash === expectedHash;
}

/**
 * Verify full transitive hash-chain integrity across an ordered sequence.
 */
export function verifySequence(
  tuples: readonly TypedTuple[],
  requireGenesis = true,
): boolean {
  if (tuples.length === 0) return true;
  if (requireGenesis && (tuples[0].previous_hash ?? null) !== null) {
    return false;
  }
  for (let i = 1; i < tuples.length; i++) {
    if (!verifyChain(tuples[i], tupleHash(tuples[i - 1]))) {
      return false;
    }
  }
  return true;
}

// ---------------------------------------------------------------------------
// Parsing
// ---------------------------------------------------------------------------

export function parseTuple(json: string): TypedTuple {
  const parsed = JSON.parse(json) as Record<string, unknown>;
  if (typeof parsed.tuple_type !== 'string') {
    throw new Error('Missing or invalid tuple_type field');
  }
  if (typeof parsed.id !== 'string') {
    throw new Error('Missing or invalid id field');
  }
  if (typeof parsed.time !== 'string') {
    throw new Error('Missing or invalid time field');
  }
  if (typeof parsed.tuple_data !== 'object' || parsed.tuple_data === null || Array.isArray(parsed.tuple_data)) {
    throw new Error('Missing or invalid tuple_data field');
  }
  return parsed as unknown as TypedTuple;
}
