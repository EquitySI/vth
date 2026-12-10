//! A system notification for a new alert (Spec 16 sections 12.4 and 18.34).
//!
//! The window calls `app_notify` with the subject and the message of an alert, as the PC wrote them.
//! The app hands them to the operating system's notification service on the same machine and sends
//! nothing anywhere else. The text is clipped here, so the window cannot flood the desktop with one
//! long message.

use tauri::{AppHandle, Runtime};
use tauri_plugin_notification::NotificationExt;

/// The most characters of a title the system shows.
pub const TITLE_MAX: usize = 120;
/// The most characters of a body the system shows.
pub const BODY_MAX: usize = 400;

/// `text` cut to at most `max` characters, never through the middle of one.
pub fn clip(text: &str, max: usize) -> String {
    match text.char_indices().nth(max) {
        Some((end, _)) => text[..end].to_owned(),
        None => text.to_owned(),
    }
}

/// Where a notification is shown: the system's service, or a recorder in the tests.
pub trait Sink {
    fn show(&self, title: &str, body: &str) -> Result<(), String>;
}

impl<R: Runtime> Sink for AppHandle<R> {
    fn show(&self, title: &str, body: &str) -> Result<(), String> {
        self.notification()
            .builder()
            .title(title)
            .body(body)
            .show()
            .map_err(|error| error.to_string())
    }
}

/// Shows one notification with the title and the body clipped.
pub fn notify_with(sink: &impl Sink, title: &str, body: &str) -> Result<(), String> {
    sink.show(&clip(title, TITLE_MAX), &clip(body, BODY_MAX))
}

/// Shows one system notification. A refusal of the system comes back as its text.
#[tauri::command]
pub fn app_notify(app: AppHandle, title: String, body: String) -> Result<(), String> {
    notify_with(&app, &title, &body)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;

    #[derive(Default)]
    struct Recorder {
        shown: RefCell<Vec<(String, String)>>,
        refuse: bool,
    }

    impl Sink for Recorder {
        fn show(&self, title: &str, body: &str) -> Result<(), String> {
            if self.refuse {
                return Err("the notification service is not running".to_owned());
            }
            self.shown
                .borrow_mut()
                .push((title.to_owned(), body.to_owned()));
            Ok(())
        }
    }

    #[test]
    fn a_short_text_is_kept_whole() {
        assert_eq!(
            clip("binance:main halted", TITLE_MAX),
            "binance:main halted"
        );
        assert_eq!(clip("", TITLE_MAX), "");
    }

    #[test]
    fn a_text_of_exactly_the_limit_is_kept() {
        let text = "a".repeat(TITLE_MAX);
        assert_eq!(clip(&text, TITLE_MAX), text);
    }

    #[test]
    fn a_long_text_is_cut_to_the_limit() {
        let clipped = clip(&"a".repeat(TITLE_MAX + 50), TITLE_MAX);
        assert_eq!(clipped.chars().count(), TITLE_MAX);
    }

    #[test]
    fn the_cut_never_splits_a_character() {
        // 3 bytes each, so a cut by bytes at 120 would land inside the 41st character.
        let text = "é".repeat(500) + &"€".repeat(500);
        let clipped = clip(&text, BODY_MAX);
        assert_eq!(clipped.chars().count(), BODY_MAX);
        assert!(clipped.chars().all(|c| c == 'é'));
        let euros = "€".repeat(200);
        assert_eq!(clip(&euros, 7), "€".repeat(7));
        let emoji = "🛑".repeat(10);
        assert_eq!(clip(&emoji, 3), "🛑🛑🛑");
    }

    #[test]
    fn a_limit_of_zero_gives_nothing() {
        assert_eq!(clip("anything", 0), "");
    }

    #[test]
    fn one_notification_is_shown_with_both_texts_clipped() {
        let recorder = Recorder::default();
        let title = "t".repeat(TITLE_MAX + 1);
        let body = "b".repeat(BODY_MAX + 1);
        assert!(notify_with(&recorder, &title, &body).is_ok());
        let shown = recorder.shown.borrow();
        assert_eq!(shown.len(), 1);
        assert_eq!(shown[0].0.chars().count(), TITLE_MAX);
        assert_eq!(shown[0].1.chars().count(), BODY_MAX);
    }

    #[test]
    fn the_text_of_an_alert_is_shown_as_it_is() {
        let recorder = Recorder::default();
        let body = "New orders are refused until someone resumes the account on the PC. Reason: halted from work phone.";
        assert!(notify_with(&recorder, "binance:main halted", body).is_ok());
        let shown = recorder.shown.borrow();
        assert_eq!(
            shown[0],
            ("binance:main halted".to_owned(), body.to_owned())
        );
    }

    #[test]
    fn a_refusal_of_the_system_comes_back_as_its_text() {
        let recorder = Recorder {
            refuse: true,
            ..Recorder::default()
        };
        assert_eq!(
            notify_with(&recorder, "a", "b"),
            Err("the notification service is not running".to_owned())
        );
    }
}
