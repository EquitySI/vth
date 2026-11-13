//! The causality guard (Spec 04, section 9).
//!
//! Two **thread-local** flags, so two threads evaluating alphas never see each other's state:
//!
//! | Flag | Default | Set by | Effect |
//! |---|---|---|---|
//! | `forward_allowed` | `false` | [`TargetGuard`] (`with target_context():`) | `shift(k<0)`, `bfill()` and forward operators work |
//! | `in_alpha_eval` | `false` | [`AlphaEvalGuard`] (the alpha host) | inspection methods raise `BannedMethodError`; `target_context()` raises |
//!
//! The guard is a convenience, not the proof of causality; the proof is the prefix test.

use std::cell::Cell;
use std::marker::PhantomData;

use vt_core::error::{VtError, VtResult};

thread_local! {
    static FORWARD_DEPTH: Cell<u32> = const { Cell::new(0) };
    static ALPHA_EVAL_DEPTH: Cell<u32> = const { Cell::new(0) };
}

/// True while a [`TargetGuard`] is alive on this thread.
pub fn forward_allowed() -> bool {
    FORWARD_DEPTH.with(|d| d.get() > 0)
}

/// True while an [`AlphaEvalGuard`] is alive on this thread.
pub fn in_alpha_eval() -> bool {
    ALPHA_EVAL_DEPTH.with(|d| d.get() > 0)
}

/// RAII guard for `target_context()`: forward-looking operations are allowed while it lives.
/// It is bound to the thread that created it (it is neither `Send` nor `Sync`).
#[derive(Debug)]
pub struct TargetGuard {
    _not_send: PhantomData<*const ()>,
}

impl TargetGuard {
    /// Enters the context. Fails with `LookaheadBiasError` while an alpha is being evaluated.
    pub fn enter() -> VtResult<TargetGuard> {
        if in_alpha_eval() {
            return Err(VtError::lookahead(
                "target_context() cannot be used while an alpha is being evaluated, because it \
                 allows future data. Build labels outside the alpha, in research code.",
            ));
        }
        FORWARD_DEPTH.with(|d| d.set(d.get() + 1));
        Ok(TargetGuard {
            _not_send: PhantomData,
        })
    }
}

impl Drop for TargetGuard {
    fn drop(&mut self) {
        FORWARD_DEPTH.with(|d| d.set(d.get().saturating_sub(1)));
    }
}

/// RAII guard set by the alpha host around each alpha call.
#[derive(Debug)]
pub struct AlphaEvalGuard {
    _not_send: PhantomData<*const ()>,
}

impl AlphaEvalGuard {
    /// Marks this thread as evaluating an alpha.
    pub fn enter() -> AlphaEvalGuard {
        ALPHA_EVAL_DEPTH.with(|d| d.set(d.get() + 1));
        AlphaEvalGuard {
            _not_send: PhantomData,
        }
    }
}

impl Drop for AlphaEvalGuard {
    fn drop(&mut self) {
        ALPHA_EVAL_DEPTH.with(|d| d.set(d.get().saturating_sub(1)));
    }
}

/// Fails with `LookaheadBiasError` unless forward-looking operations are allowed. `what` names
/// the operation, for example `"shift(-1)"`.
pub fn require_forward(what: &str) -> VtResult<()> {
    if forward_allowed() {
        Ok(())
    } else {
        Err(VtError::lookahead(format!(
            "{what} uses future bars, which would leak the future into the alpha. \
             Use it only inside `with target_context():` to build labels for research."
        )))
    }
}

/// Fails with `BannedMethodError` while an alpha is being evaluated. `what` names the method.
pub fn require_not_in_alpha(what: &str) -> VtResult<()> {
    if in_alpha_eval() {
        Err(VtError::banned_method(format!(
            "{what} is not allowed while an alpha is being evaluated, because it pulls values \
             out of the vectorized API. Compose Series methods or write an indicator with \
             @register_ta instead."
        )))
    } else {
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use vt_core::error::ErrorKind;

    #[test]
    fn flags_default_to_false() {
        assert!(!forward_allowed());
        assert!(!in_alpha_eval());
    }

    #[test]
    fn target_context_nests_and_restores() {
        assert_eq!(
            require_forward("shift(-1)").unwrap_err().kind,
            ErrorKind::Lookahead
        );
        {
            let _outer = TargetGuard::enter().unwrap();
            assert!(forward_allowed());
            {
                let _inner = TargetGuard::enter().unwrap();
                assert!(require_forward("shift(-1)").is_ok());
            }
            assert!(forward_allowed());
        }
        assert!(!forward_allowed());
    }

    #[test]
    fn target_context_raises_inside_alpha_evaluation() {
        let _eval = AlphaEvalGuard::enter();
        let err = TargetGuard::enter().unwrap_err();
        assert_eq!(err.kind, ErrorKind::Lookahead);
        assert!(!forward_allowed());
    }

    #[test]
    fn inspection_is_banned_only_inside_alpha_evaluation() {
        assert!(require_not_in_alpha("to_list()").is_ok());
        {
            let _eval = AlphaEvalGuard::enter();
            let err = require_not_in_alpha("to_list()").unwrap_err();
            assert_eq!(err.kind, ErrorKind::BannedMethod);
            assert!(err.message.contains("to_list()"));
        }
        assert!(require_not_in_alpha("to_list()").is_ok());
    }

    #[test]
    fn flags_are_isolated_per_thread() {
        let _forward = TargetGuard::enter().unwrap();
        let other = std::thread::spawn(|| {
            let before = (forward_allowed(), in_alpha_eval());
            let _eval = AlphaEvalGuard::enter();
            (before, in_alpha_eval())
        })
        .join()
        .unwrap();
        assert_eq!(other, ((false, false), true));
        assert!(forward_allowed());
        assert!(!in_alpha_eval());
    }

    #[test]
    fn two_threads_evaluating_at_once_do_not_interfere() {
        let handles: Vec<_> = (0..4)
            .map(|i| {
                std::thread::spawn(move || {
                    let mut seen = Vec::new();
                    for round in 0..200 {
                        if (i + round) % 2 == 0 {
                            let _e = AlphaEvalGuard::enter();
                            seen.push(in_alpha_eval() && !forward_allowed());
                        } else {
                            let _t = TargetGuard::enter().unwrap();
                            seen.push(forward_allowed() && !in_alpha_eval());
                        }
                    }
                    seen.iter().all(|ok| *ok)
                })
            })
            .collect();
        for handle in handles {
            assert!(handle.join().unwrap());
        }
    }
}
