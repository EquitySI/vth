//! Progress events and cooperative cancellation (Spec 03, section 5.1).
//!
//! [`CancelToken`] is an `Arc<AtomicBool>`: Rust code reads the flag without the GIL. Long
//! functions call [`CancelToken::check`] between units of work and [`CancelToken::wait`]
//! instead of sleeping.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use std::time::Duration;

use crate::error::{VtError, VtResult};

/// One progress report of a long operation.
#[derive(Debug, Clone, PartialEq)]
pub struct ProgressEvent {
    /// Stage name, for example `"instruments"`, `"download"`, `"write"`, `"validate"`.
    pub stage: String,
    /// Units completed in this stage (for example bars).
    pub done: f64,
    /// Units expected in this stage, `None` if unknown.
    pub total: Option<f64>,
    /// Overall completion, 0.0 to 100.0, one decimal, never decreasing.
    pub percent: f64,
    /// What is being worked on, for example a symbol.
    pub label: Option<String>,
    /// Free text.
    pub message: Option<String>,
}

impl ProgressEvent {
    /// New event; `percent` is clamped to `[0, 100]` and rounded to one decimal.
    pub fn new(stage: impl Into<String>, done: f64, total: Option<f64>, percent: f64) -> Self {
        ProgressEvent {
            stage: stage.into(),
            done,
            total,
            percent: round_percent(percent),
            label: None,
            message: None,
        }
    }

    /// Sets the label (builder style).
    pub fn with_label(mut self, label: impl Into<String>) -> Self {
        self.label = Some(label.into());
        self
    }

    /// Sets the message (builder style).
    pub fn with_message(mut self, message: impl Into<String>) -> Self {
        self.message = Some(message.into());
        self
    }
}

fn round_percent(percent: f64) -> f64 {
    if percent.is_nan() {
        return 0.0;
    }
    (percent.clamp(0.0, 100.0) * 10.0).round() / 10.0
}

/// Callback that receives progress events (called from worker threads, never per bar).
pub type ProgressCallback = Arc<dyn Fn(&ProgressEvent) + Send + Sync>;

#[derive(Debug, Default)]
struct Shared {
    flag: AtomicBool,
    lock: Mutex<()>,
    wake: Condvar,
}

/// Cooperative cancellation flag shared between a controller and workers. Cloning shares it.
#[derive(Debug, Clone, Default)]
pub struct CancelToken {
    shared: Arc<Shared>,
}

impl CancelToken {
    /// A token that is not cancelled.
    pub fn new() -> Self {
        Self::default()
    }

    /// Requests cancellation; safe from any thread and from a signal-handler thread.
    pub fn cancel(&self) {
        self.shared.flag.store(true, Ordering::SeqCst);
        self.shared.wake.notify_all();
    }

    /// True once [`cancel`](Self::cancel) was called.
    pub fn cancelled(&self) -> bool {
        self.shared.flag.load(Ordering::SeqCst)
    }

    /// Returns `CancelledError` if cancelled.
    pub fn check(&self) -> VtResult<()> {
        if self.cancelled() {
            Err(VtError::cancelled(
                "the operation was cancelled by the user. Run the command again to restart it.",
            ))
        } else {
            Ok(())
        }
    }

    /// Sleeps up to `seconds`; returns `true` at once (or as soon as it happens) if cancelled.
    pub fn wait(&self, seconds: f64) -> bool {
        if self.cancelled() {
            return true;
        }
        let timeout = Duration::try_from_secs_f64(seconds.max(0.0)).unwrap_or(Duration::ZERO);
        let Ok(guard) = self.shared.lock.lock() else {
            return self.cancelled();
        };
        let _ = self
            .shared
            .wake
            .wait_timeout_while(guard, timeout, |_| !self.shared.flag.load(Ordering::SeqCst));
        self.cancelled()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::error::ErrorKind;
    use std::time::Instant;

    #[test]
    fn check_passes_until_cancelled() {
        let token = CancelToken::new();
        assert!(!token.cancelled());
        assert!(token.check().is_ok());
        token.cancel();
        assert!(token.cancelled());
        assert_eq!(token.check().unwrap_err().kind, ErrorKind::Cancelled);
    }

    #[test]
    fn clones_share_the_flag() {
        let a = CancelToken::new();
        let b = a.clone();
        b.cancel();
        assert!(a.cancelled());
    }

    #[test]
    fn wait_returns_at_once_when_cancelled() {
        let token = CancelToken::new();
        token.cancel();
        let start = Instant::now();
        assert!(token.wait(5.0));
        assert!(start.elapsed() < Duration::from_millis(500));
    }

    #[test]
    fn wait_times_out_and_wakes_on_cancel_from_another_thread() {
        let token = CancelToken::new();
        assert!(!token.wait(0.01));
        let remote = token.clone();
        let handle = std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(50));
            remote.cancel();
        });
        let start = Instant::now();
        assert!(token.wait(10.0));
        assert!(start.elapsed() < Duration::from_secs(5));
        handle.join().unwrap();
    }

    #[test]
    fn percent_is_clamped_and_rounded() {
        assert_eq!(ProgressEvent::new("x", 1.0, None, 26.44).percent, 26.4);
        assert_eq!(ProgressEvent::new("x", 1.0, None, 140.0).percent, 100.0);
        assert_eq!(ProgressEvent::new("x", 1.0, None, -3.0).percent, 0.0);
        assert_eq!(ProgressEvent::new("x", 1.0, None, f64::NAN).percent, 0.0);
    }
}
