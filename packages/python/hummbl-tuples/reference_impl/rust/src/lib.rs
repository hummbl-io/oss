//! HUMMBL Typed Tuple Rust Reference Implementation
//!
//! Canonical serialization per RFC 8785 (JCS) and CANONICAL_SERIALIZATION_v1.md (v2).
//! Transitive Git-commit-style hash chaining with top-level envelope `previous_hash`.
//! Produces byte-identical output to Python, TypeScript, and Go implementations.
//!
//! Zero third-party dependencies beyond serde_json and sha2.

use serde_json::{Map, Value};
use sha2::{Digest, Sha256};

/// Fields excluded from transitive `hash()` (only signature).
const SIGNATURE_ONLY_EXCLUDE: &[&str] = &["signature"];

/// Fields excluded from chain-independent `content_hash()`.
const CONTENT_HASH_EXCLUDE: &[&str] = &["previous_hash", "previous_hashes", "args_hash", "signature"];

/// A HUMMBL Typed Tuple (Layer 1 envelope + optional Layer 4 integrity fields).
#[derive(Debug, Clone)]
pub struct TypedTuple {
    pub tuple_type: String,
    pub id: String,
    pub time: String,
    pub previous_hash: Option<String>,
    pub args_hash: Option<String>,
    pub signature: Option<String>,
    pub tuple_data: Map<String, Value>,
}

impl TypedTuple {
    /// Create a new tuple with the given type, id, and data.
    pub fn new(tuple_type: &str, id: &str, tuple_data: Map<String, Value>) -> Self {
        Self {
            tuple_type: tuple_type.to_string(),
            id: id.to_string(),
            time: utc_now(),
            previous_hash: None,
            args_hash: None,
            signature: None,
            tuple_data,
        }
    }

    /// Create a tuple with an explicit timestamp.
    pub fn with_time(
        tuple_type: &str,
        id: &str,
        time: &str,
        tuple_data: Map<String, Value>,
    ) -> Self {
        Self {
            tuple_type: tuple_type.to_string(),
            id: id.to_string(),
            time: time.to_string(),
            previous_hash: None,
            args_hash: None,
            signature: None,
            tuple_data,
        }
    }

    /// Convert to a JSON object (Map) with canonical envelope structure.
    pub fn to_map(&self) -> Map<String, Value> {
        let mut map = Map::new();
        map.insert("tuple_type".to_string(), Value::String(self.tuple_type.clone()));
        map.insert("id".to_string(), Value::String(self.id.clone()));
        map.insert("time".to_string(), Value::String(self.time.clone()));
        if let Some(ref prev) = self.previous_hash {
            map.insert("previous_hash".to_string(), Value::String(prev.clone()));
        }
        if let Some(ref ah) = self.args_hash {
            map.insert("args_hash".to_string(), Value::String(ah.clone()));
        }
        if let Some(ref sig) = self.signature {
            map.insert("signature".to_string(), Value::String(sig.clone()));
        }
        map.insert("tuple_data".to_string(), Value::Object(self.tuple_data.clone()));
        map
    }

    /// RFC 8785 (JCS) canonical JSON serialization.
    pub fn to_json(&self) -> String {
        canonical_json(&Value::Object(self.to_map()))
    }

    /// Transitive SHA-256 hash over RFC 8785 canonical JSON (excludes only `signature`).
    /// Includes `previous_hash` so every chained tuple commits to its full ancestry.
    pub fn hash(&self) -> String {
        canonical_hash(&self.to_map())
    }

    /// Chain-independent SHA-256 content hash (excludes `previous_hash`, `args_hash`, `signature`).
    pub fn content_hash(&self) -> String {
        canonical_content_hash(&self.to_map())
    }

    /// Add or clear top-level envelope `previous_hash` (returns new tuple).
    pub fn with_chain(&self, previous_hash: Option<&str>) -> Self {
        Self {
            tuple_type: self.tuple_type.clone(),
            id: self.id.clone(),
            time: self.time.clone(),
            previous_hash: previous_hash.map(|s| s.to_string()),
            args_hash: self.args_hash.clone(),
            signature: self.signature.clone(),
            tuple_data: self.tuple_data.clone(),
        }
    }

    /// Verify that top-level `previous_hash` matches expected predecessor hash.
    pub fn verify_chain(&self, expected: Option<&str>) -> bool {
        self.previous_hash.as_deref() == expected
    }
}

/// Verify full transitive hash-chain integrity across an ordered slice of tuples.
pub fn verify_sequence(tuples: &[TypedTuple], require_genesis: bool) -> bool {
    if tuples.is_empty() {
        return true;
    }
    if require_genesis && tuples[0].previous_hash.is_some() {
        return false;
    }
    for pair in tuples.windows(2) {
        let prev_hash = pair[0].hash();
        if !pair[1].verify_chain(Some(prev_hash.as_str())) {
            return false;
        }
    }
    true
}

/// Parse a tuple from a JSON string.
pub fn parse_tuple(json: &str) -> Result<TypedTuple, String> {
    let value: Value = serde_json::from_str(json).map_err(|e| format!("JSON parse error: {}", e))?;
    let obj = value.as_object().ok_or("Expected JSON object")?;

    let tuple_type = obj
        .get("tuple_type")
        .and_then(|v| v.as_str())
        .ok_or("Missing tuple_type")?
        .to_string();
    let id = obj
        .get("id")
        .and_then(|v| v.as_str())
        .ok_or("Missing id")?
        .to_string();
    let time = obj
        .get("time")
        .and_then(|v| v.as_str())
        .ok_or("Missing time")?
        .to_string();
    let tuple_data = obj
        .get("tuple_data")
        .and_then(|v| v.as_object())
        .ok_or("Missing tuple_data")?
        .clone();

    let mut previous_hash = None;
    let mut args_hash = None;
    let mut signature = None;
    for (field, slot) in [
        ("previous_hash", &mut previous_hash),
        ("args_hash", &mut args_hash),
        ("signature", &mut signature),
    ] {
        if let Some(value) = obj.get(field) {
            if value.is_null() {
                continue;
            }
            let Some(text) = value.as_str() else {
                return Err(format!("{field} must be a string or null"));
            };
            *slot = Some(text.to_string());
        }
    }

    Ok(TypedTuple {
        tuple_type,
        id,
        time,
        previous_hash,
        args_hash,
        signature,
        tuple_data,
    })
}

// ---------------------------------------------------------------------------
// Canonical Serialization (RFC 8785 / JCS)
// ---------------------------------------------------------------------------

/// Format a finite f64 per RFC 8785 §3.2.2.3 (ECMAScript Number::toString).
pub fn format_jcs_f64(value: f64) -> String {
    assert!(
        value.is_finite(),
        "RFC 8785 forbids non-finite JSON numbers: {}",
        value
    );
    if value == 0.0 {
        return "0".to_string();
    }
    let sign = if value < 0.0 { "-" } else { "" };
    let ax = value.abs();

    // ryu produces the shortest round-trip decimal with ECMAScript-compatible
    // tie-breaking. Normalize plain and scientific forms to (digits, n),
    // where value = 0.<digits> * 10^n.
    let raw = ryu::Buffer::new().format_finite(ax).to_string();
    let (mant, exp_str) = match raw.split_once('e') {
        Some((m, e)) => (m.to_string(), e.to_string()),
        None => (raw.clone(), "0".to_string()),
    };
    let exp: i32 = exp_str.parse().expect("valid exponent");
    let (int_part, frac_part) = match mant.split_once('.') {
        Some((i, f)) => (i.to_string(), f.to_string()),
        None => (mant.clone(), String::new()),
    };
    let raw_digits = format!("{}{}", int_part, frac_part);
    let lead_zeros = raw_digits.len() - raw_digits.trim_start_matches('0').len();
    let digits = raw_digits.trim_start_matches('0').trim_end_matches('0').to_string();
    let k = digits.len() as i32;
    let n = int_part.len() as i32 - lead_zeros as i32 + exp;
    if k <= n && n <= 21 {
        return format!("{}{}{}", sign, digits, "0".repeat((n - k) as usize));
    }
    if 0 < n && n <= 21 {
        let split = n as usize;
        return format!("{}{}.{}", sign, &digits[..split], &digits[split..]);
    }
    if -6 < n && n <= 0 {
        return format!("{}0.{}{}", sign, "0".repeat((-n) as usize), digits);
    }

    let e = n - 1;
    let exp_part = if e >= 0 {
        format!("e+{}", e)
    } else {
        format!("e{}", e)
    };
    if k == 1 {
        format!("{}{}{}", sign, digits, exp_part)
    } else {
        format!("{}{}.{}{}", sign, &digits[..1], &digits[1..], exp_part)
    }
}

fn encode_jcs_string(s: &str, out: &mut String) {
    out.push('"');
    for ch in s.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\u{0008}' => out.push_str("\\b"),
            '\u{0009}' => out.push_str("\\t"),
            '\u{000A}' => out.push_str("\\n"),
            '\u{000C}' => out.push_str("\\f"),
            '\u{000D}' => out.push_str("\\r"),
            c if (c as u32) < 0x20 => {
                out.push_str(&format!("\\u{:04x}", c as u32));
            }
            c => out.push(c),
        }
    }
    out.push('"');
}

fn encode_jcs(value: &Value, out: &mut String) {
    match value {
        Value::Null => out.push_str("null"),
        Value::Bool(b) => out.push_str(if *b { "true" } else { "false" }),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                let f = i as f64;
                if f as i64 != i {
                    panic!("RFC 8785 integer is not exactly representable as binary64: {i}");
                }
                out.push_str(&format_jcs_f64(f));
            } else if let Some(u) = n.as_u64() {
                let f = u as f64;
                if f as u64 != u {
                    panic!("RFC 8785 integer is not exactly representable as binary64: {u}");
                }
                out.push_str(&format_jcs_f64(f));
            } else if let Some(f) = n.as_f64() {
                out.push_str(&format_jcs_f64(f));
            }
        }
        Value::String(s) => encode_jcs_string(s, out),
        Value::Array(arr) => {
            out.push('[');
            for (i, item) in arr.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                encode_jcs(item, out);
            }
            out.push(']');
        }
        Value::Object(map) => {
            let mut keys: Vec<&String> = map
                .iter()
                .filter(|(_, v)| !v.is_null())
                .map(|(k, _)| k)
                .collect();
            // Sort by UTF-16 code units per RFC 8785 §3.2.3
            keys.sort_by(|a, b| a.encode_utf16().cmp(b.encode_utf16()));

            out.push('{');
            for (i, k) in keys.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                encode_jcs_string(k, out);
                out.push(':');
                encode_jcs(&map[*k], out);
            }
            out.push('}');
        }
    }
}

/// Canonical JSON per RFC 8785 (JCS) with recursive null-property omission.
pub fn canonical_json(value: &Value) -> String {
    let mut out = String::new();
    encode_jcs(value, &mut out);
    out
}

fn strip_fields(map: &Map<String, Value>, exclude: &[&str]) -> Map<String, Value> {
    let mut cleaned = Map::new();
    for (k, v) in map {
        if exclude.contains(&k.as_str()) || v.is_null() {
            continue;
        }
        if k == "tuple_data" {
            if let Value::Object(td) = v {
                let mut td_clean = Map::new();
                for (dk, dv) in td {
                    if exclude.contains(&dk.as_str()) || dv.is_null() {
                        continue;
                    }
                    td_clean.insert(dk.clone(), dv.clone());
                }
                cleaned.insert(k.clone(), Value::Object(td_clean));
                continue;
            }
        }
        cleaned.insert(k.clone(), v.clone());
    }
    cleaned
}

/// Transitive SHA-256 hash over RFC 8785 canonical JSON (excludes signature only).
pub fn canonical_hash(map: &Map<String, Value>) -> String {
    let cleaned = strip_fields(map, SIGNATURE_ONLY_EXCLUDE);
    sha256_hex(&canonical_json(&Value::Object(cleaned)))
}

/// Chain-independent SHA-256 content hash (excludes previous_hash, args_hash, signature).
pub fn canonical_content_hash(map: &Map<String, Value>) -> String {
    let cleaned = strip_fields(map, CONTENT_HASH_EXCLUDE);
    sha256_hex(&canonical_json(&Value::Object(cleaned)))
}

/// Compute SHA-256 hex digest of a string.
pub fn sha256_hex(data: &str) -> String {
    let digest = Sha256::digest(data.as_bytes());
    format!("{:x}", digest)
}

fn utc_now() -> String {
    use std::time::{SystemTime, UNIX_EPOCH};
    let secs = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_secs();
    let (year, month, day, hour, min, sec) = unix_to_utc(secs);
    format!(
        "{:04}-{:02}-{:02}T{:02}:{:02}:{:02}Z",
        year, month, day, hour, min, sec
    )
}

fn unix_to_utc(secs: u64) -> (u32, u32, u32, u32, u32, u32) {
    let days = (secs / 86400) as i64;
    let remainder = secs % 86400;
    let hour = (remainder / 3600) as u32;
    let min = ((remainder % 3600) / 60) as u32;
    let sec = (remainder % 60) as u32;

    let z = days + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = (z - era * 146097) as u64;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe as i64 + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = (doy - (153 * mp + 2) / 5 + 1) as u32;
    let m = if mp < 10 { mp + 3 } else { mp - 9 } as u32;
    let year = (y + if m <= 2 { 1 } else { 0 }) as u32;

    (year, m, d, hour, min, sec)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use std::fs;
    use std::path::PathBuf;

    #[test]
    fn test_canonical_json_basic() {
        let input = json!({
            "tuple_type": "CONTRACT",
            "id": "test-001",
            "time": "2026-01-01T00:00:00Z",
            "tuple_data": {
                "objective": "Test",
                "agent": "test-agent"
            }
        });
        let canonical = canonical_json(&input);
        assert!(canonical.contains("\"agent\":\"test-agent\""));
        assert!(!canonical.contains(" "));
    }

    #[test]
    fn test_canonical_json_sorted_keys() {
        let input = json!({"z": 1, "a": 2, "m": 3});
        assert_eq!(canonical_json(&input), r#"{"a":2,"m":3,"z":1}"#);
    }

    #[test]
    fn test_canonical_json_omits_null() {
        let input = json!({"a": null, "b": 1});
        assert_eq!(canonical_json(&input), r#"{"b":1}"#);
    }

    #[test]
    fn test_canonical_json_jcs_numbers() {
        assert_eq!(format_jcs_f64(0.0), "0");
        assert_eq!(format_jcs_f64(-0.0), "0");
        assert_eq!(format_jcs_f64(1.0), "1");
        assert_eq!(format_jcs_f64(0.75), "0.75");
        assert_eq!(format_jcs_f64(0.00001), "0.00001");
        assert_eq!(format_jcs_f64(1e-6), "0.000001");
        assert_eq!(format_jcs_f64(1e-7), "1e-7");
        assert_eq!(format_jcs_f64(1e20), "100000000000000000000");
        assert_eq!(format_jcs_f64(1e21), "1e+21");
    }

    #[test]
    fn test_transitive_chain_detects_prefix_splice() {
        let a = TypedTuple::with_time("CONTRACT", "a", "2026-01-01T00:00:00Z", Map::new());
        let b = TypedTuple::with_time("EVIDENCE", "b", "2026-01-01T00:00:01Z", Map::new())
            .with_chain(Some(&a.hash()));
        let c = TypedTuple::with_time("ATTEST", "c", "2026-01-01T00:00:02Z", Map::new())
            .with_chain(Some(&b.hash()));

        assert!(verify_sequence(&[a.clone(), b.clone(), c.clone()], true));

        // Attacker replaces A with A_evil and relinks B -> B's transitive hash MUST change!
        let mut evil_data = Map::new();
        evil_data.insert("event".to_string(), Value::String("TAMPERED".to_string()));
        let a_evil = TypedTuple::with_time("CONTRACT", "a", "2026-01-01T00:00:00Z", evil_data);
        let b_spliced = b.with_chain(Some(&a_evil.hash()));

        assert_eq!(b.content_hash(), b_spliced.content_hash());
        assert_ne!(b.hash(), b_spliced.hash());
        assert!(!c.verify_chain(Some(&b_spliced.hash())));
        assert!(!verify_sequence(&[a_evil, b_spliced, c], true));
    }

    #[test]
    fn test_cross_language_conformance_vectors() {
        let mut path = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
        path.pop(); // reference_impl/
        path.push("conformance_vectors.jsonl");

        let content = fs::read_to_string(&path).expect("read conformance_vectors.jsonl");
        let mut count = 0;
        for line in content.lines().filter(|l| !l.trim().is_empty()) {
            let v: Value = serde_json::from_str(line).expect("parse vector JSON");
            let name = v["name"].as_str().unwrap();
            let tuple_val = &v["tuple"];
            let expected_cj = v["canonical_json"].as_str().unwrap();
            let expected_hash = v["hash"].as_str().unwrap();
            let expected_content_hash = v["content_hash"].as_str().unwrap();

            let actual_cj = canonical_json(tuple_val);
            let obj = tuple_val.as_object().unwrap();
            let actual_hash = canonical_hash(obj);
            let actual_content_hash = canonical_content_hash(obj);

            assert_eq!(actual_cj, expected_cj, "canonical_json mismatch on {}", name);
            assert_eq!(actual_hash, expected_hash, "hash mismatch on {}", name);
            assert_eq!(
                actual_content_hash, expected_content_hash,
                "content_hash mismatch on {}",
                name
            );
            count += 1;
        }
        assert!(count >= 20, "expected >=20 conformance vectors, got {}", count);
    }
}

