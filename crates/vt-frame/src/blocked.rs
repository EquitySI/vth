//! Blocked operations and their advice (Spec 04, section 8).
//!
//! Every call in the table raises `BannedMethodError`. The Python classes route each blocked
//! method name through [`blocked_call`], so the advice lives in one place.

use vt_core::error::VtError;

const LOOPS: &str = "Python-level loops are disabled. Use vectorized operators or write an \
                     indicator with `@register_ta`.";
const FILTER: &str = "Row filtering breaks panel alignment. Multiply by the condition or use \
                      `s.where(cond)`.";
const STATS: &str = "Whole-column statistics use future bars. Use `.rolling(n)` or `ta.cs_*`.";

/// The advice for a blocked call name, or `None` when the name is not blocked.
pub fn advice(call: &str) -> Option<&'static str> {
    Some(match call {
        "apply" | "map" | "iterrows" | "itertuples" | "__iter__" | "__array__" | "to_numpy" => {
            LOOPS
        }
        "filter" | "query" | "__getitem__(bool)" => FILTER,
        "groupby" => {
            "Time-axis methods already run per symbol. Cross-sectional operators are \
                      `ta.cs_*`."
        }
        "sort_values" | "sort" | "sort_index" => {
            "The panel is always sorted by symbol and datetime."
        }
        "merge" | "join" | "concat" => "Alphas work on one panel.",
        "sum" | "mean" | "std" | "var" | "min" | "max" | "median" | "quantile" | "skew"
        | "kurt" | "mode" | "count" | "nunique" | "unique" => STATS,
        "iloc" | "loc" | "at" | "iat" => "Positional access is disabled.",
        _ => return None,
    })
}

/// Every blocked call name, for the editor and the linter.
pub const NAMES: &[&str] = &[
    "apply",
    "map",
    "iterrows",
    "itertuples",
    "to_numpy",
    "filter",
    "query",
    "groupby",
    "sort_values",
    "sort",
    "sort_index",
    "merge",
    "join",
    "concat",
    "sum",
    "mean",
    "std",
    "var",
    "min",
    "max",
    "median",
    "quantile",
    "skew",
    "kurt",
    "mode",
    "count",
    "nunique",
    "unique",
    "iloc",
    "loc",
    "at",
    "iat",
];

/// The `BannedMethodError` for `call` (for example `"s.sum()"`), using the advice of `name`
/// (for example `"sum"`). Unknown names fall back to a generic message.
pub fn blocked_call(display: &str, name: &str) -> VtError {
    let text = advice(name).unwrap_or("This operation is not part of the alpha API.");
    VtError::banned_method(format!("{display} is blocked. {text}"))
}

#[cfg(test)]
mod tests {
    use super::*;
    use vt_core::error::ErrorKind;

    #[test]
    fn every_row_of_the_spec_table_has_advice() {
        for name in [
            "apply",
            "map",
            "iterrows",
            "itertuples",
            "__iter__",
            "filter",
            "query",
            "groupby",
            "sort_values",
            "sort",
            "merge",
            "join",
            "sum",
            "mean",
            "std",
            "min",
            "max",
            "median",
            "quantile",
            "iloc",
            "loc",
            "__array__",
            "__getitem__(bool)",
        ] {
            assert!(advice(name).is_some(), "{name}");
        }
        assert_eq!(advice("shift"), None);
    }

    #[test]
    fn message_has_the_documented_advice() {
        let err = blocked_call("df.apply", "apply");
        assert_eq!(err.kind, ErrorKind::BannedMethod);
        assert!(err.message.contains("Python-level loops are disabled"));
        assert!(blocked_call("s.sum()", "sum")
            .message
            .contains("Whole-column statistics"));
        assert!(blocked_call("df.groupby", "groupby")
            .message
            .contains("ta.cs_*"));
        assert!(blocked_call("df.iloc", "iloc")
            .message
            .contains("Positional access is disabled"));
    }
}
