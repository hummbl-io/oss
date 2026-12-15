// Conformance test runner for HUMMBL Tuple Go implementation.
//
// Verifies RFC 8785 (JCS) canonical serialization, Git-commit-style transitive
// hash chaining, and byte-identical parity against Python-generated
// reference_impl/conformance_vectors.jsonl.
package hummbl

import (
	"bufio"
	"encoding/json"
	"os"
	"testing"
)

func TestCanonicalJSONBasic(t *testing.T) {
	input := map[string]interface{}{
		"tuple_type": "CONTRACT",
		"id":         "test-001",
		"time":       "2026-01-01T00:00:00Z",
		"tuple_data": map[string]interface{}{
			"objective": "Test",
			"agent":     "test-agent",
		},
	}
	canonical := CanonicalJSON(input)
	if !contains(canonical, `"agent":"test-agent"`) {
		t.Errorf("expected sorted keys, got: %s", canonical)
	}
	if contains(canonical, " ") {
		t.Errorf("expected no whitespace, got: %s", canonical)
	}
}

func TestCanonicalJSONSortedKeys(t *testing.T) {
	input := map[string]interface{}{
		"z": float64(1),
		"a": float64(2),
		"m": float64(3),
	}
	canonical := CanonicalJSON(input)
	expected := `{"a":2,"m":3,"z":1}`
	if canonical != expected {
		t.Errorf("expected %s, got %s", expected, canonical)
	}
}

func TestCanonicalJSONOmitsNull(t *testing.T) {
	input := map[string]interface{}{
		"a": nil,
		"b": float64(1),
	}
	canonical := CanonicalJSON(input)
	expected := `{"b":1}`
	if canonical != expected {
		t.Errorf("expected %s, got %s", expected, canonical)
	}
}

func TestFormatJCSNumber(t *testing.T) {
	cases := []struct {
		in   float64
		want string
	}{
		{0.0, "0"},
		{1.0, "1"},
		{0.75, "0.75"},
		{0.00001, "0.00001"},
		{1e-6, "0.000001"},
		{1e-7, "1e-7"},
		{1e20, "100000000000000000000"},
		{1e21, "1e+21"},
	}
	for _, tc := range cases {
		got := FormatJCSNumber(tc.in)
		if got != tc.want {
			t.Errorf("FormatJCSNumber(%v) = %s, want %s", tc.in, got, tc.want)
		}
	}
}

func TestTransitiveChainDetectsPrefixSplice(t *testing.T) {
	a := NewTupleWithTime("CONTRACT", "a", "2026-01-01T00:00:00Z", map[string]interface{}{"event": "legit"})
	ah := a.Hash()
	b := NewTupleWithTime("EVIDENCE", "b", "2026-01-01T00:00:01Z", map[string]interface{}{"event": "mid"}).WithChain(&ah)
	bh := b.Hash()
	c := NewTupleWithTime("ATTEST", "c", "2026-01-01T00:00:02Z", map[string]interface{}{"event": "tip"}).WithChain(&bh)

	if !VerifySequence([]*TypedTuple{a, b, c}, true) {
		t.Fatal("expected valid 3-node sequence to verify")
	}

	aEvil := NewTupleWithTime("CONTRACT", "a", "2026-01-01T00:00:00Z", map[string]interface{}{"event": "TAMPERED"})
	aEvilH := aEvil.Hash()
	bSpliced := b.WithChain(&aEvilH)
	bSplicedH := bSpliced.Hash()

	if b.ContentHash() != bSpliced.ContentHash() {
		t.Errorf("expected content_hash to stay equal across relink")
	}
	if bh == bSplicedH {
		t.Errorf("expected transitive Hash() to change when previous_hash changes")
	}
	if c.VerifyChain(&bSplicedH) {
		t.Errorf("expected C.VerifyChain to reject spliced B")
	}
	if VerifySequence([]*TypedTuple{aEvil, bSpliced, c}, true) {
		t.Errorf("expected VerifySequence to reject spliced 3-node chain")
	}
}

func TestParseTuple(t *testing.T) {
	jsonStr := `{"tuple_type":"CONTRACT","id":"c1","time":"2026-01-01T00:00:00Z","tuple_data":{"objective":"test"}}`
	tuple, err := ParseTuple(jsonStr)
	if err != nil {
		t.Fatalf("parse error: %v", err)
	}
	if tuple.TupleType != "CONTRACT" || tuple.ID != "c1" {
		t.Errorf("unexpected tuple: %+v", tuple)
	}
}

func TestSHA256(t *testing.T) {
	hash := SHA256Hex("hello")
	expected := "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"
	if hash != expected {
		t.Errorf("expected %s, got %s", expected, hash)
	}
}

func TestCrossLanguageConformanceVectors(t *testing.T) {
	path := "../conformance_vectors.jsonl"
	file, err := os.Open(path)
	if err != nil {
		t.Fatalf("cannot open %s: %v", path, err)
	}
	defer file.Close()

	scanner := bufio.NewScanner(file)
	buf := make([]byte, 0, 64*1024)
	scanner.Buffer(buf, 1024*1024)

	count := 0
	for scanner.Scan() {
		line := scanner.Text()
		if line == "" {
			continue
		}
		var vec struct {
			Name          string                 `json:"name"`
			Tuple         map[string]interface{} `json:"tuple"`
			CanonicalJSON string                 `json:"canonical_json"`
			Hash          string                 `json:"hash"`
			ContentHash   string                 `json:"content_hash"`
		}
		if err := json.Unmarshal([]byte(line), &vec); err != nil {
			t.Fatalf("JSON parse error: %v", err)
		}

		gotCJ := CanonicalJSON(vec.Tuple)
		gotHash := CanonicalHash(vec.Tuple)
		gotCH := CanonicalContentHash(vec.Tuple)

		if gotCJ != vec.CanonicalJSON {
			t.Errorf("[%s] canonical_json mismatch:\n  got:  %s\n  want: %s", vec.Name, gotCJ, vec.CanonicalJSON)
		}
		if gotHash != vec.Hash {
			t.Errorf("[%s] hash mismatch: got %s, want %s", vec.Name, gotHash, vec.Hash)
		}
		if gotCH != vec.ContentHash {
			t.Errorf("[%s] content_hash mismatch: got %s, want %s", vec.Name, gotCH, vec.ContentHash)
		}
		count++
	}
	if err := scanner.Err(); err != nil {
		t.Fatalf("scanner error: %v", err)
	}
	if count < 20 {
		t.Fatalf("expected >=20 conformance vectors, got %d", count)
	}
	t.Logf("Go cross-language conformance: %d/%d vectors byte-identical", count, count)
}

func contains(s, substr string) bool {
	return len(s) >= len(substr) && (s == substr || len(s) > 0 && containsStr(s, substr))
}

func containsStr(s, substr string) bool {
	for i := 0; i <= len(s)-len(substr); i++ {
		if s[i:i+len(substr)] == substr {
			return true
		}
	}
	return false
}
