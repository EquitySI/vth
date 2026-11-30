//! The one error type of the Rust core: [`VtError`] with an [`ErrorKind`] (Spec 03, section 9).
//!
//! Library code returns `VtError` for every condition a user can cause. The message has three parts:
//! what is wrong, the offending value, how to fix it. `vt-py` turns each kind into the Python
//! exception class of the same name; the CLI runner (`vector_trading/cli/runner.py`) maps those
//! classes to exit codes and JSON error codes.

use std::collections::BTreeMap;
use std::fmt;

/// Result alias used across the workspace.
pub type VtResult<T> = Result<T, VtError>;

/// The kinds of error (the tree of Spec 03, section 9, flattened).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum ErrorKind {
    /// Bad flag, bad config file, incompatible options (`ConfigError`).
    Config,
    /// A market profile failed validation; carries `problems` (`ProfileValidationError`).
    ProfileValidation,
    /// File missing, schema violation, empty panel (`DataError`).
    Data,
    /// Base class of the alpha errors (`AlphaError`).
    Alpha,
    /// No alpha with that name (`AlphaNotFoundError`).
    AlphaNotFound,
    /// Two alphas with the same name (`DuplicateAlphaError`).
    AlphaDuplicate,
    /// Strategy file failed the import check or failed to import (`AlphaImportError`).
    AlphaImport,
    /// Wrong length, wrong parent, infinite values (`AlphaOutputError`).
    AlphaOutput,
    /// A blocked DataFrame or Series method was called (`BannedMethodError`).
    BannedMethod,
    /// The guard tripped, or the prefix test failed (`LookaheadBiasError`).
    Lookahead,
    /// Database problems, unknown run id (`StoreError`).
    Store,
    /// The user cancelled a long operation (`CancelledError`).
    Cancelled,
    /// Paper trading, feed and broker problems (`PaperError`).
    Paper,
    /// A bug in the library; outside the user-facing tree (`InternalError`).
    Internal,
    /// An operation was applied to operands of the wrong type (Python's builtin `TypeError`).
    /// Raised by `Series` operators (Spec 04, sections 2.3 and 5); not part of the Spec 03 tree.
    Type,
}

impl ErrorKind {
    /// Every kind, in declaration order.
    pub const ALL: [ErrorKind; 15] = [
        ErrorKind::Config,
        ErrorKind::ProfileValidation,
        ErrorKind::Data,
        ErrorKind::Alpha,
        ErrorKind::AlphaNotFound,
        ErrorKind::AlphaDuplicate,
        ErrorKind::AlphaImport,
        ErrorKind::AlphaOutput,
        ErrorKind::BannedMethod,
        ErrorKind::Lookahead,
        ErrorKind::Store,
        ErrorKind::Cancelled,
        ErrorKind::Paper,
        ErrorKind::Internal,
        ErrorKind::Type,
    ];

    /// Name of the Python exception class (`vector_trading.errors`).
    pub fn exception_name(self) -> &'static str {
        match self {
            ErrorKind::Config => "ConfigError",
            ErrorKind::ProfileValidation => "ProfileValidationError",
            ErrorKind::Data => "DataError",
            ErrorKind::Alpha => "AlphaError",
            ErrorKind::AlphaNotFound => "AlphaNotFoundError",
            ErrorKind::AlphaDuplicate => "DuplicateAlphaError",
            ErrorKind::AlphaImport => "AlphaImportError",
            ErrorKind::AlphaOutput => "AlphaOutputError",
            ErrorKind::BannedMethod => "BannedMethodError",
            ErrorKind::Lookahead => "LookaheadBiasError",
            ErrorKind::Store => "StoreError",
            ErrorKind::Cancelled => "CancelledError",
            ErrorKind::Paper => "PaperError",
            ErrorKind::Internal => "InternalError",
            ErrorKind::Type => "TypeError",
        }
    }

    /// The parent in the exception tree, `None` for the roots.
    pub fn parent(self) -> Option<ErrorKind> {
        match self {
            ErrorKind::ProfileValidation => Some(ErrorKind::Config),
            ErrorKind::AlphaNotFound
            | ErrorKind::AlphaDuplicate
            | ErrorKind::AlphaImport
            | ErrorKind::AlphaOutput
            | ErrorKind::BannedMethod => Some(ErrorKind::Alpha),
            _ => None,
        }
    }

    /// Stable code used in JSON error documents (`error.code`, Spec 13, section 3.4).
    pub fn code(self) -> &'static str {
        match self {
            ErrorKind::Config => "CONFIG_ERROR",
            ErrorKind::ProfileValidation => "PROFILE_INVALID",
            ErrorKind::Data => "DATA_ERROR",
            ErrorKind::Alpha => "ALPHA_ERROR",
            ErrorKind::AlphaNotFound => "ALPHA_NOT_FOUND",
            ErrorKind::AlphaDuplicate => "ALPHA_DUPLICATE",
            ErrorKind::AlphaImport => "ALPHA_IMPORT",
            ErrorKind::AlphaOutput => "ALPHA_OUTPUT",
            ErrorKind::BannedMethod => "BANNED_METHOD",
            ErrorKind::Lookahead => "LOOKAHEAD",
            ErrorKind::Store => "STORE_ERROR",
            ErrorKind::Cancelled => "CANCELLED",
            ErrorKind::Paper => "PAPER_ERROR",
            ErrorKind::Internal => "INTERNAL",
            ErrorKind::Type => "TYPE_ERROR",
        }
    }

    /// Process exit code of the CLI (Spec 13, section 3.4).
    pub fn exit_code(self) -> i32 {
        match self {
            ErrorKind::Internal => 2,
            ErrorKind::Lookahead => 3,
            ErrorKind::Cancelled => 4,
            _ => 1,
        }
    }

    /// True when `self` is `other` or one of its descendants.
    pub fn is_a(self, other: ErrorKind) -> bool {
        let mut current = Some(self);
        while let Some(kind) = current {
            if kind == other {
                return true;
            }
            current = kind.parent();
        }
        false
    }
}

/// One field problem of an invalid profile: `(field, message)`.
pub type Problem = (String, String);

/// The error type of every fallible function in the core.
#[derive(Debug, Clone, PartialEq)]
pub struct VtError {
    /// What class of error this is.
    pub kind: ErrorKind,
    /// Human-readable message: what is wrong, the value, how to fix it.
    pub message: String,
    /// Extra string facts (for example `traceback`, `column`, `row`), sorted by key.
    pub details: BTreeMap<String, String>,
    /// Field problems; filled for [`ErrorKind::ProfileValidation`] and `Config` lists.
    pub problems: Vec<Problem>,
}

impl VtError {
    /// New error of `kind` with `message`.
    pub fn new(kind: ErrorKind, message: impl Into<String>) -> Self {
        VtError {
            kind,
            message: message.into(),
            details: BTreeMap::new(),
            problems: Vec::new(),
        }
    }

    /// `ConfigError`.
    pub fn config(message: impl Into<String>) -> Self {
        Self::new(ErrorKind::Config, message)
    }

    /// `DataError`.
    pub fn data(message: impl Into<String>) -> Self {
        Self::new(ErrorKind::Data, message)
    }

    /// `AlphaError`.
    pub fn alpha(message: impl Into<String>) -> Self {
        Self::new(ErrorKind::Alpha, message)
    }

    /// `AlphaOutputError`.
    pub fn alpha_output(message: impl Into<String>) -> Self {
        Self::new(ErrorKind::AlphaOutput, message)
    }

    /// `BannedMethodError`.
    pub fn banned_method(message: impl Into<String>) -> Self {
        Self::new(ErrorKind::BannedMethod, message)
    }

    /// `LookaheadBiasError`.
    pub fn lookahead(message: impl Into<String>) -> Self {
        Self::new(ErrorKind::Lookahead, message)
    }

    /// `CancelledError`.
    pub fn cancelled(message: impl Into<String>) -> Self {
        Self::new(ErrorKind::Cancelled, message)
    }

    /// `TypeError`: operands of the wrong type.
    pub fn type_error(message: impl Into<String>) -> Self {
        Self::new(ErrorKind::Type, message)
    }

    /// `InternalError` (a bug in the library).
    pub fn internal(message: impl Into<String>) -> Self {
        Self::new(ErrorKind::Internal, message)
    }

    /// `ProfileValidationError` listing every problem found; the message summarizes them.
    pub fn profile_validation(profile: &str, problems: Vec<Problem>) -> Self {
        let mut message = format!(
            "profile '{profile}' is invalid ({} problem{}):",
            problems.len(),
            if problems.len() == 1 { "" } else { "s" }
        );
        for (field, text) in &problems {
            message.push_str(&format!("\n  - {field}: {text}"));
        }
        VtError {
            kind: ErrorKind::ProfileValidation,
            message,
            details: BTreeMap::new(),
            problems,
        }
    }

    /// `ConfigError` that lists every field problem (message and `problems`).
    pub fn config_problems(what: &str, problems: Vec<Problem>) -> Self {
        let mut message = format!(
            "{what} is invalid ({} problem{}):",
            problems.len(),
            if problems.len() == 1 { "" } else { "s" }
        );
        for (field, text) in &problems {
            message.push_str(&format!("\n  - {field}: {text}"));
        }
        VtError {
            kind: ErrorKind::Config,
            message,
            details: BTreeMap::new(),
            problems,
        }
    }

    /// Adds one detail entry (builder style).
    pub fn with_detail(mut self, key: impl Into<String>, value: impl Into<String>) -> Self {
        self.details.insert(key.into(), value.into());
        self
    }
}

impl fmt::Display for VtError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}: {}", self.kind.exception_name(), self.message)
    }
}

impl std::error::Error for VtError {}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tree_matches_spec_03() {
        assert!(ErrorKind::ProfileValidation.is_a(ErrorKind::Config));
        for kind in [
            ErrorKind::AlphaNotFound,
            ErrorKind::AlphaDuplicate,
            ErrorKind::AlphaImport,
            ErrorKind::AlphaOutput,
            ErrorKind::BannedMethod,
        ] {
            assert!(kind.is_a(ErrorKind::Alpha), "{kind:?}");
        }
        assert!(!ErrorKind::Lookahead.is_a(ErrorKind::Alpha));
        assert!(!ErrorKind::Internal.is_a(ErrorKind::Config));
    }

    #[test]
    fn every_kind_has_unique_code_and_class_name() {
        let mut codes: Vec<_> = ErrorKind::ALL.iter().map(|k| k.code()).collect();
        let mut names: Vec<_> = ErrorKind::ALL.iter().map(|k| k.exception_name()).collect();
        codes.sort_unstable();
        names.sort_unstable();
        codes.dedup();
        names.dedup();
        assert_eq!(codes.len(), ErrorKind::ALL.len());
        assert_eq!(names.len(), ErrorKind::ALL.len());
    }

    #[test]
    fn exit_codes_follow_spec_13() {
        assert_eq!(ErrorKind::Config.exit_code(), 1);
        assert_eq!(ErrorKind::Store.exit_code(), 1);
        assert_eq!(ErrorKind::Internal.exit_code(), 2);
        assert_eq!(ErrorKind::Lookahead.exit_code(), 3);
        assert_eq!(ErrorKind::Cancelled.exit_code(), 4);
    }

    #[test]
    fn profile_validation_carries_problems() {
        let err = VtError::profile_validation(
            "my_exchange",
            vec![("lot_size".into(), "must be > 0, got 0".into())],
        );
        assert_eq!(err.kind, ErrorKind::ProfileValidation);
        assert_eq!(err.problems.len(), 1);
        assert!(err.message.contains("lot_size: must be > 0, got 0"));
        assert!(err.message.contains("1 problem)"));
    }

    #[test]
    fn details_are_sorted_and_displayed() {
        let err = VtError::data("bad")
            .with_detail("b", "2")
            .with_detail("a", "1");
        assert_eq!(err.details.keys().collect::<Vec<_>>(), ["a", "b"]);
        assert_eq!(err.to_string(), "DataError: bad");
    }
}
