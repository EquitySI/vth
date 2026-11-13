//! Reading configuration dictionaries (JSON objects) with all problems collected at once.
//!
//! Every configuration object (`MarketProfile`, `RiskConfig`, `BacktestConfig`) is built from a
//! `serde_json` object by `from_dict`. [`DictReader`] reads typed fields, records one problem per
//! bad field, rejects unknown keys with a "did you mean" hint, and lets the caller keep validating
//! so the user sees every problem in one error (Spec 07, section 3).

use serde_json::{Map, Value};

use crate::error::Problem;

/// Edit distance between two short strings (Levenshtein, iterative).
pub fn edit_distance(a: &str, b: &str) -> usize {
    let b_chars: Vec<char> = b.chars().collect();
    let mut previous: Vec<usize> = (0..=b_chars.len()).collect();
    for (i, ca) in a.chars().enumerate() {
        let mut current = vec![i + 1];
        for (j, cb) in b_chars.iter().enumerate() {
            let substitution = previous.get(j).copied().unwrap_or(0) + usize::from(ca != *cb);
            let insertion = current.get(j).copied().unwrap_or(0) + 1;
            let deletion = previous.get(j + 1).copied().unwrap_or(0) + 1;
            current.push(substitution.min(insertion).min(deletion));
        }
        previous = current;
    }
    previous.last().copied().unwrap_or(0)
}

/// The known key closest to `key`, if it is close enough to be a plausible typo.
pub fn closest_key<'a>(key: &str, known: &[&'a str]) -> Option<&'a str> {
    let limit = (key.chars().count() / 3).max(2);
    known
        .iter()
        .map(|candidate| (edit_distance(key, candidate), *candidate))
        .filter(|(distance, _)| *distance <= limit)
        .min_by(|a, b| a.0.cmp(&b.0).then(a.1.cmp(b.1)))
        .map(|(_, candidate)| candidate)
}

/// Typed, problem-collecting reader over a JSON object.
pub struct DictReader<'a> {
    map: &'a Map<String, Value>,
    /// Problems found so far, in discovery order.
    pub problems: Vec<Problem>,
}

impl<'a> DictReader<'a> {
    /// Wraps `value`; a non-object is recorded as one problem and reads as empty.
    pub fn new(value: &'a Value, empty: &'a Map<String, Value>, what: &str) -> Self {
        let mut problems = Vec::new();
        let map = match value.as_object() {
            Some(map) => map,
            None => {
                problems.push((
                    what.to_owned(),
                    format!(
                        "must be a mapping of field names to values, got {}",
                        type_name(value)
                    ),
                ));
                empty
            }
        };
        DictReader { map, problems }
    }

    /// Records a problem.
    pub fn problem(&mut self, field: &str, message: impl Into<String>) {
        self.problems.push((field.to_owned(), message.into()));
    }

    /// Rejects keys that are not in `known`. `removed` keys get the "not supported" pointer and
    /// `renamed` pairs `(old, new)` suggest the new name.
    pub fn reject_unknown(
        &mut self,
        known: &[&str],
        removed: &[&str],
        renamed: &[(&str, &str)],
        spec_hint: &str,
    ) {
        let keys: Vec<String> = self.map.keys().cloned().collect();
        for key in keys {
            if known.contains(&key.as_str()) {
                continue;
            }
            if removed.contains(&key.as_str()) {
                self.problem(
                    &key,
                    format!("Field '{key}' is not supported in this version (see {spec_hint})."),
                );
            } else if let Some((_, new_name)) = renamed.iter().find(|(old, _)| *old == key) {
                self.problem(&key, format!("unknown field; did you mean '{new_name}'?"));
            } else if let Some(near) = closest_key(&key, known) {
                self.problem(&key, format!("unknown field; did you mean '{near}'?"));
            } else {
                self.problem(&key, "unknown field; remove it");
            }
        }
    }

    /// True when the key is present (even if `null`).
    pub fn has(&self, key: &str) -> bool {
        self.map.contains_key(key)
    }

    fn get(&self, key: &str) -> Option<&Value> {
        self.map.get(key).filter(|v| !v.is_null())
    }

    /// Optional number.
    pub fn opt_f64(&mut self, key: &str) -> Option<f64> {
        match self.get(key) {
            None => None,
            Some(v) => match v.as_f64() {
                Some(x) if x.is_finite() => Some(x),
                _ => {
                    self.problem(key, format!("must be a number, got {}", describe(v)));
                    None
                }
            },
        }
    }

    /// Required number.
    pub fn req_f64(&mut self, key: &str) -> Option<f64> {
        if self.get(key).is_none() {
            self.problem(key, "is required");
            return None;
        }
        self.opt_f64(key)
    }

    /// Optional non-negative integer.
    pub fn opt_u64(&mut self, key: &str) -> Option<u64> {
        match self.get(key) {
            None => None,
            Some(v) => match v.as_u64() {
                Some(x) => Some(x),
                None => {
                    self.problem(
                        key,
                        format!("must be a whole number >= 0, got {}", describe(v)),
                    );
                    None
                }
            },
        }
    }

    /// Optional boolean.
    pub fn opt_bool(&mut self, key: &str) -> Option<bool> {
        match self.get(key) {
            None => None,
            Some(v) => match v.as_bool() {
                Some(x) => Some(x),
                None => {
                    self.problem(key, format!("must be true or false, got {}", describe(v)));
                    None
                }
            },
        }
    }

    /// Optional string.
    pub fn opt_str(&mut self, key: &str) -> Option<String> {
        match self.get(key) {
            None => None,
            Some(v) => match v.as_str() {
                Some(x) => Some(x.to_owned()),
                None => {
                    self.problem(key, format!("must be text, got {}", describe(v)));
                    None
                }
            },
        }
    }

    /// Required string.
    pub fn req_str(&mut self, key: &str) -> Option<String> {
        if self.get(key).is_none() {
            self.problem(key, "is required");
            return None;
        }
        self.opt_str(key)
    }

    /// Optional list of strings.
    pub fn opt_str_list(&mut self, key: &str) -> Option<Vec<String>> {
        let items = match self.get(key) {
            None => return None,
            Some(Value::Array(items)) => items.clone(),
            Some(other) => {
                let text = format!("must be a list of text, got {}", describe(other));
                self.problem(key, text);
                return None;
            }
        };
        let mut out = Vec::with_capacity(items.len());
        for (i, item) in items.iter().enumerate() {
            match item.as_str() {
                Some(text) => out.push(text.to_owned()),
                None => self.problem(
                    &format!("{key}[{i}]"),
                    format!("must be text, got {}", describe(item)),
                ),
            }
        }
        Some(out)
    }
}

fn type_name(value: &Value) -> &'static str {
    match value {
        Value::Null => "null",
        Value::Bool(_) => "a boolean",
        Value::Number(_) => "a number",
        Value::String(_) => "text",
        Value::Array(_) => "a list",
        Value::Object(_) => "a mapping",
    }
}

fn describe(value: &Value) -> String {
    format!("{} ({value})", type_name(value))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn edit_distance_basics() {
        assert_eq!(edit_distance("", ""), 0);
        assert_eq!(edit_distance("lot_size", "lot_size"), 0);
        assert_eq!(edit_distance("kitten", "sitting"), 3);
        assert_eq!(edit_distance("lot_sise", "lot_size"), 1);
        assert_eq!(edit_distance("abc", ""), 3);
    }

    #[test]
    fn closest_key_suggests_only_plausible_typos() {
        let known = ["lot_size", "min_qty", "min_notional"];
        assert_eq!(closest_key("lot_sise", &known), Some("lot_size"));
        assert_eq!(closest_key("min_notinal", &known), Some("min_notional"));
        assert_eq!(closest_key("zzzzzzzz", &known), None);
    }

    #[test]
    fn reader_collects_every_problem() {
        let empty = Map::new();
        let value = json!({"a": "x", "b": 1.5, "c": [1], "zzz": 1, "lot_sise": 3});
        let mut r = DictReader::new(&value, &empty, "config");
        assert_eq!(r.opt_f64("a"), None);
        assert_eq!(r.opt_f64("b"), Some(1.5));
        assert_eq!(r.opt_str_list("c"), Some(vec![]));
        r.reject_unknown(&["a", "b", "c", "lot_size"], &[], &[], "Spec X");
        let fields: Vec<&str> = r.problems.iter().map(|(f, _)| f.as_str()).collect();
        assert!(fields.contains(&"a") && fields.contains(&"c[0]") && fields.contains(&"zzz"));
        assert!(r
            .problems
            .iter()
            .any(|(f, m)| f == "lot_sise" && m.contains("'lot_size'")));
    }

    #[test]
    fn removed_keys_point_to_the_spec() {
        let empty = Map::new();
        let value = json!({"account_model": "cash"});
        let mut r = DictReader::new(&value, &empty, "profile");
        r.reject_unknown(&["lot_size"], &["account_model"], &[], "Spec 07, section 1");
        assert_eq!(
            r.problems[0].1,
            "Field 'account_model' is not supported in this version (see Spec 07, section 1)."
        );
    }

    #[test]
    fn non_object_is_one_problem() {
        let empty = Map::new();
        let value = json!([1, 2]);
        let r = DictReader::new(&value, &empty, "profile");
        assert_eq!(r.problems.len(), 1);
    }

    #[test]
    fn required_fields_and_null_handling() {
        let empty = Map::new();
        let value = json!({"x": null});
        let mut r = DictReader::new(&value, &empty, "c");
        assert_eq!(r.req_f64("x"), None);
        assert_eq!(r.req_str("y"), None);
        assert_eq!(r.opt_bool("x"), None);
        assert_eq!(r.problems.len(), 2);
    }
}
