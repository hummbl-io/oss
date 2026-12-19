// Package hummbl provides HUMMBL Typed Tuple RFC 8785 (JCS) canonical
// serialization and Git-commit-style transitive SHA-256 hash chaining.
//
// Produces byte-identical output to Python, TypeScript, and Rust implementations.
//
// Zero third-party dependencies — Go stdlib only.
package hummbl

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"math"
	"sort"
	"strconv"
	"strings"
	"time"
	"unicode/utf16"
)

// ContentHashExcludeFields are excluded from chain-independent ContentHash().
var ContentHashExcludeFields = map[string]bool{
	"previous_hash":   true,
	"previous_hashes": true,
	"args_hash":       true,
	"signature":       true,
}

// SignatureOnlyExcludeFields are excluded from transitive Hash().
var SignatureOnlyExcludeFields = map[string]bool{
	"signature": true,
}

// TupleType is a known tuple type constant.
type TupleType string

const (
	TypeContract       TupleType = "CONTRACT"
	TypeDCT            TupleType = "DCT"
	TypeDCTX           TupleType = "DCTX"
	TypeSystem         TupleType = "SYSTEM"
	TypeEvidence       TupleType = "EVIDENCE"
	TypeAttest         TupleType = "ATTEST"
	TypePromotionRcpt  TupleType = "PROMOTION_RECEIPT"
	TypeRevocation     TupleType = "REVOCATION"
	TypeModelCandidate TupleType = "MODEL_CANDIDATE"
	TypeModelSelected  TupleType = "MODEL_SELECTED"
	TypeTransCandidate TupleType = "TRANSFORMATION_CANDIDATE"
	TypeTransSelected  TupleType = "TRANSFORMATION_SELECTED"
	TypeHitlOverride   TupleType = "HITL_OVERRIDE"
	TypeReasoningPath  TupleType = "REASONING_PATH"
	TypePathComparison TupleType = "PATH_COMPARISON"
	TypeTraceEvidence  TupleType = "TRACE_EVIDENCE"
)

// TypedTuple is a HUMMBL Typed Tuple (Layer 1 envelope + optional Layer 4 fields).
type TypedTuple struct {
	TupleType    string                 `json:"tuple_type"`
	ID           string                 `json:"id"`
	Time         string                 `json:"time"`
	PreviousHash *string                `json:"previous_hash,omitempty"`
	ArgsHash     *string                `json:"args_hash,omitempty"`
	Signature    *string                `json:"signature,omitempty"`
	TupleData    map[string]interface{} `json:"tuple_data"`
}

// NewTuple creates a tuple with the current UTC time.
func NewTuple(tupleType string, id string, data map[string]interface{}) *TypedTuple {
	return &TypedTuple{
		TupleType: tupleType,
		ID:        id,
		Time:      utcNow(),
		TupleData: data,
	}
}

// NewTupleWithTime creates a tuple with an explicit timestamp.
func NewTupleWithTime(tupleType, id, tm string, data map[string]interface{}) *TypedTuple {
	return &TypedTuple{
		TupleType: tupleType,
		ID:        id,
		Time:      tm,
		TupleData: data,
	}
}

// ToJSON returns the RFC 8785 (JCS) canonical JSON serialization.
func (t *TypedTuple) ToJSON() string {
	return CanonicalJSON(t.toMap())
}

// Hash returns the transitive SHA-256 hash over RFC 8785 canonical JSON.
// Excludes only signature; includes previous_hash so chained tuples commit
// transitively to their full ancestry (Git-commit model).
func (t *TypedTuple) Hash() string {
	return CanonicalHash(t.toMap())
}

// ContentHash returns the chain-independent SHA-256 content hash.
// Excludes previous_hash, args_hash, and signature.
func (t *TypedTuple) ContentHash() string {
	return CanonicalContentHash(t.toMap())
}

// WithChain returns a new tuple with top-level envelope previous_hash set (does not mutate).
func (t *TypedTuple) WithChain(previousHash *string) *TypedTuple {
	data := make(map[string]interface{}, len(t.TupleData))
	for k, v := range t.TupleData {
		data[k] = v
	}
	var prevCopy *string
	if previousHash != nil {
		s := *previousHash
		prevCopy = &s
	}
	var argsCopy *string
	if t.ArgsHash != nil {
		s := *t.ArgsHash
		argsCopy = &s
	}
	var sigCopy *string
	if t.Signature != nil {
		s := *t.Signature
		sigCopy = &s
	}
	return &TypedTuple{
		TupleType:    t.TupleType,
		ID:           t.ID,
		Time:         t.Time,
		PreviousHash: prevCopy,
		ArgsHash:     argsCopy,
		Signature:    sigCopy,
		TupleData:    data,
	}
}

// VerifyChain checks that the tuple's top-level previous_hash matches expected.
func (t *TypedTuple) VerifyChain(expected *string) bool {
	if t.PreviousHash == nil || expected == nil {
		return t.PreviousHash == nil && expected == nil
	}
	return *t.PreviousHash == *expected
}

// VerifySequence verifies full transitive hash-chain integrity across a slice of tuples.
func VerifySequence(tuples []*TypedTuple, requireGenesis bool) bool {
	if len(tuples) == 0 {
		return true
	}
	for _, t := range tuples {
		if t == nil {
			return false
		}
	}
	if requireGenesis && tuples[0].PreviousHash != nil {
		return false
	}
	for i := 1; i < len(tuples); i++ {
		prevHash := tuples[i-1].Hash()
		if !tuples[i].VerifyChain(&prevHash) {
			return false
		}
	}
	return true
}

func (t *TypedTuple) toMap() map[string]interface{} {
	m := map[string]interface{}{
		"tuple_type": t.TupleType,
		"id":         t.ID,
		"time":       t.Time,
		"tuple_data": t.TupleData,
	}
	if t.PreviousHash != nil {
		m["previous_hash"] = *t.PreviousHash
	}
	if t.ArgsHash != nil {
		m["args_hash"] = *t.ArgsHash
	}
	if t.Signature != nil {
		m["signature"] = *t.Signature
	}
	return m
}

// ParseTuple parses a canonical JSON string into a TypedTuple.
func ParseTuple(jsonStr string) (*TypedTuple, error) {
	var raw map[string]interface{}
	if err := json.Unmarshal([]byte(jsonStr), &raw); err != nil {
		return nil, fmt.Errorf("JSON parse error: %w", err)
	}

	tt, ok := raw["tuple_type"].(string)
	if !ok {
		return nil, fmt.Errorf("missing tuple_type")
	}
	id, ok := raw["id"].(string)
	if !ok {
		return nil, fmt.Errorf("missing id")
	}
	tm, ok := raw["time"].(string)
	if !ok {
		return nil, fmt.Errorf("missing time")
	}
	data, ok := raw["tuple_data"].(map[string]interface{})
	if !ok {
		return nil, fmt.Errorf("missing tuple_data")
	}

	tup := &TypedTuple{
		TupleType: tt,
		ID:        id,
		Time:      tm,
		TupleData: data,
	}
	for _, field := range []string{"previous_hash", "args_hash", "signature"} {
		rawValue, present := raw[field]
		if !present || rawValue == nil {
			continue
		}
		value, ok := rawValue.(string)
		if !ok {
			return nil, fmt.Errorf("%s must be a string or null", field)
		}
		switch field {
		case "previous_hash":
			tup.PreviousHash = &value
		case "args_hash":
			tup.ArgsHash = &value
		case "signature":
			tup.Signature = &value
		}
	}
	return tup, nil
}

// ---------------------------------------------------------------------------
// Canonical Serialization (RFC 8785 / JCS)
// ---------------------------------------------------------------------------

// CanonicalJSON produces RFC 8785 (JCS) canonical JSON with recursive null-key omission.
// Panics on NaN or Infinity (forbidden by RFC 8259/8785).
func CanonicalJSON(v interface{}) string {
	var buf strings.Builder
	encodeValue(&buf, v)
	return buf.String()
}

// CanonicalHash computes transitive SHA-256 over RFC 8785 canonical JSON (excludes signature only).
func CanonicalHash(m map[string]interface{}) string {
	cleaned := stripFields(m, SignatureOnlyExcludeFields)
	return SHA256Hex(CanonicalJSON(cleaned))
}

// CanonicalContentHash computes chain-independent SHA-256 (excludes previous_hash, args_hash, signature).
func CanonicalContentHash(m map[string]interface{}) string {
	cleaned := stripFields(m, ContentHashExcludeFields)
	return SHA256Hex(CanonicalJSON(cleaned))
}

func compareUTF16(a, b string) bool {
	au := utf16.Encode([]rune(a))
	bu := utf16.Encode([]rune(b))
	n := len(au)
	if len(bu) < n {
		n = len(bu)
	}
	for i := 0; i < n; i++ {
		if au[i] != bu[i] {
			return au[i] < bu[i]
		}
	}
	return len(au) < len(bu)
}

func formatJCSInt(v int64) string {
	f := float64(v)
	if int64(f) != v {
		panic(fmt.Sprintf("RFC 8785 integer is not exactly representable as binary64: %d", v))
	}
	return FormatJCSNumber(f)
}

// FormatJCSNumber formats a finite float64 per RFC 8785 §3.2.2.3 (ECMAScript Number::toString).
func FormatJCSNumber(v float64) string {
	if math.IsNaN(v) || math.IsInf(v, 0) {
		panic(fmt.Sprintf("RFC 8785 forbids non-finite JSON numbers: %v", v))
	}
	if v == 0 {
		return "0"
	}
	sign := ""
	if v < 0 {
		sign = "-"
		v = -v
	}

	// Shortest round-trip scientific notation: e.g., "1.23e-05", "1e+20"
	raw := strconv.FormatFloat(v, 'e', -1, 64)
	parts := strings.SplitN(raw, "e", 2)
	mant := parts[0]
	exp, _ := strconv.Atoi(parts[1])

	digits := strings.ReplaceAll(mant, ".", "")
	digits = strings.TrimRight(digits, "0")
	k := len(digits)
	n := exp + 1 // v = 0.<digits> * 10^n

	if k <= n && n <= 21 {
		return sign + digits + strings.Repeat("0", n-k)
	}
	if 0 < n && n <= 21 {
		return sign + digits[:n] + "." + digits[n:]
	}
	if -6 < n && n <= 0 {
		return sign + "0." + strings.Repeat("0", -n) + digits
	}

	e := n - 1
	expPart := fmt.Sprintf("e%+d", e)
	if k == 1 {
		return sign + digits + expPart
	}
	return sign + digits[:1] + "." + digits[1:] + expPart
}

func encodeValue(buf *strings.Builder, v interface{}) {
	if v == nil {
		buf.WriteString("null")
		return
	}
	switch val := v.(type) {
	case bool:
		if val {
			buf.WriteString("true")
		} else {
			buf.WriteString("false")
		}

	case int:
		buf.WriteString(formatJCSInt(int64(val)))
	case int64:
		buf.WriteString(formatJCSInt(val))
	case float64:
		buf.WriteString(FormatJCSNumber(val))

	case string:
		encodeString(buf, val)

	case map[string]interface{}:
		keys := make([]string, 0, len(val))
		for k, item := range val {
			if item != nil {
				keys = append(keys, k)
			}
		}
		sort.Slice(keys, func(i, j int) bool {
			return compareUTF16(keys[i], keys[j])
		})

		buf.WriteByte('{')
		for i, k := range keys {
			if i > 0 {
				buf.WriteByte(',')
			}
			encodeString(buf, k)
			buf.WriteByte(':')
			encodeValue(buf, val[k])
		}
		buf.WriteByte('}')

	case []interface{}:
		buf.WriteByte('[')
		for i, item := range val {
			if i > 0 {
				buf.WriteByte(',')
			}
			encodeValue(buf, item)
		}
		buf.WriteByte(']')

	case []string:
		buf.WriteByte('[')
		for i, item := range val {
			if i > 0 {
				buf.WriteByte(',')
			}
			encodeString(buf, item)
		}
		buf.WriteByte(']')

	default:
		b, err := json.Marshal(val)
		if err != nil {
			panic(fmt.Sprintf("RFC 8785 unsupported value: %v", err))
		}
		buf.Write(b)
	}
}

func encodeString(buf *strings.Builder, s string) {
	buf.WriteByte('"')
	for _, r := range s {
		switch r {
		case '"':
			buf.WriteString(`\"`)
		case '\\':
			buf.WriteString(`\\`)
		case '\n':
			buf.WriteString(`\n`)
		case '\r':
			buf.WriteString(`\r`)
		case '\t':
			buf.WriteString(`\t`)
		case '\b':
			buf.WriteString(`\b`)
		case '\f':
			buf.WriteString(`\f`)
		default:
			if r < 0x20 {
				fmt.Fprintf(buf, `\u%04x`, r)
			} else {
				buf.WriteRune(r)
			}
		}
	}
	buf.WriteByte('"')
}

func stripFields(m map[string]interface{}, exclude map[string]bool) map[string]interface{} {
	cleaned := make(map[string]interface{}, len(m))
	for k, v := range m {
		if exclude[k] || v == nil {
			continue
		}
		if k == "tuple_data" {
			if td, ok := v.(map[string]interface{}); ok {
				tdClean := make(map[string]interface{}, len(td))
				for dk, dv := range td {
					if exclude[dk] || dv == nil {
						continue
					}
					tdClean[dk] = dv
				}
				cleaned[k] = tdClean
				continue
			}
		}
		cleaned[k] = v
	}
	return cleaned
}

// SHA256Hex computes the SHA-256 hash of a string and returns lowercase hex.
func SHA256Hex(data string) string {
	h := sha256.Sum256([]byte(data))
	return hex.EncodeToString(h[:])
}

func utcNow() string {
	return time.Now().UTC().Format("2006-01-02T15:04:05Z")
}
