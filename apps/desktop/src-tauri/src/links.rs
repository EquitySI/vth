//! Links that leave the app open in the system browser, and only to the hosts the app links to.
//!
//! Without this, the webview handles them itself: a new-window request (`<a target="_blank">`,
//! `window.open`) is dropped when the app sets no handler (wry 0.57 `src/webview2/mod.rs:887-889`
//! on Windows, no `create` handler is connected in `src/webkitgtk/mod.rs:501` on Linux, and the
//! UI delegate of `src/wkwebview/class/wry_web_view_ui_delegate.rs:188` makes no web view on
//! macOS), so nothing opens; a plain link replaces the app in its own window, since Tauri's
//! navigation handler allows any address (`tauri` 2.12 `src/manager/webview.rs:604-628`).
//!
//! The page opens a link through the opener plugin (`plugin:opener|open_url`), which the
//! capability `opener:allow-open-url` limits to `https://<host>/*` of [`HOSTS`]. The window's
//! own handlers (`window.rs`) send a new-window request or a navigation away from the app here:
//! a link to one of [`HOSTS`] opens in the system browser, any other is refused. Either way the
//! app window stays on the app. Nothing is fetched by the app itself.

use tauri::{Runtime, Url};
use tauri_plugin_opener::OpenerExt;

/// The hosts the app links to: the release page of an update (`web/src/components/UpdateDialog.tsx`,
/// `safeReleaseUrl`) and a plugin's support page (`web/src/screens/plugins/parts/Words.tsx`,
/// `ExtLink`; the community catalog's pages are on GitHub). The capability's opener scope lists the
/// same hosts, and a test keeps both in step.
pub const HOSTS: &[&str] = &["github.com"];

/// Hosts of the app itself: its bundle (`tauri.localhost` on Windows), its calls (`ipc.localhost`)
/// and the development server on this machine.
const APP_HOSTS: &[&str] = &[
    "tauri.localhost",
    "ipc.localhost",
    "localhost",
    "127.0.0.1",
    "[::1]",
];

/// What becomes of an address the window is about to load.
#[derive(Debug, PartialEq, Eq)]
pub enum Leave {
    /// A page of the app (`tauri:`, `about:`, `blob:`, `data:`, or http(s) on [`APP_HOSTS`]).
    Stay,
    /// An https page of one of [`HOSTS`]: the system browser opens it.
    Browser,
    /// Anything else on http(s): not opened at all.
    Refuse,
}

/// Whether `url` is an https address on one of [`HOSTS`], with no user name or password and the
/// default port.
pub fn is_allowed(url: &Url) -> bool {
    url.scheme() == "https"
        && url.username().is_empty()
        && url.password().is_none()
        && url.port().is_none()
        && url.host_str().is_some_and(|host| HOSTS.contains(&host))
}

/// Where `url` goes when the window navigates to it.
pub fn leave(url: &Url) -> Leave {
    if !matches!(url.scheme(), "http" | "https") {
        return Leave::Stay;
    }
    if url.host_str().is_some_and(|host| APP_HOSTS.contains(&host)) {
        return Leave::Stay;
    }
    if is_allowed(url) {
        Leave::Browser
    } else {
        Leave::Refuse
    }
}

/// Where a link to `url` is opened, in the tests a recorder.
pub trait Browser {
    fn open(&self, url: &str) -> Result<(), String>;
}

impl<R: Runtime> Browser for tauri::AppHandle<R> {
    fn open(&self, url: &str) -> Result<(), String> {
        self.opener()
            .open_url(url, None::<&str>)
            .map_err(|error| error.to_string())
    }
}

/// The navigation handler: `true` keeps the load in the window. A link that leaves the app is
/// opened in the system browser when its host is allowed, and never loaded in the window.
pub fn on_navigation(browser: &impl Browser, url: &Url) -> bool {
    match leave(url) {
        Leave::Stay => true,
        Leave::Browser => {
            let _ = browser.open(url.as_str());
            false
        }
        Leave::Refuse => false,
    }
}

/// The new-window handler: the app never opens a second web view. A link to an allowed host goes
/// to the system browser; the answer is always "no window".
pub fn on_new_window(browser: &impl Browser, url: &Url) {
    if is_allowed(url) {
        let _ = browser.open(url.as_str());
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::Value;
    use std::cell::RefCell;

    #[derive(Default)]
    struct Recorder(RefCell<Vec<String>>);

    impl Browser for Recorder {
        fn open(&self, url: &str) -> Result<(), String> {
            self.0.borrow_mut().push(url.to_owned());
            Ok(())
        }
    }

    fn url(text: &str) -> Url {
        Url::parse(text)
            .unwrap_or_else(|_| Url::parse("about:invalid").unwrap_or_else(|_| unreachable!()))
    }

    #[test]
    fn links_an_https_page_of_an_allowed_host_opens_in_the_browser() {
        let browser = Recorder::default();
        let release = url("https://github.com/EquitySI/vth-oss/releases/tag/v0.2.0");
        assert!(
            !on_navigation(&browser, &release),
            "the window stays on the app"
        );
        on_new_window(
            &browser,
            &url("https://github.com/EquitySI/vth-community/issues"),
        );
        assert_eq!(
            *browser.0.borrow(),
            vec![
                "https://github.com/EquitySI/vth-oss/releases/tag/v0.2.0".to_owned(),
                "https://github.com/EquitySI/vth-community/issues".to_owned()
            ]
        );
    }

    #[test]
    fn links_a_host_that_is_not_allowed_is_refused_and_opens_nothing() {
        let browser = Recorder::default();
        for text in [
            "https://example.com/",
            "http://github.com/EquitySI/vth",
            "https://github.com.evil.example/x",
            "https://github.com@evil.example/x",
            "https://user:pw@github.com/x",
            "https://github.com:8443/x",
            "https://api.github.com/repos",
            "https://raw.githubusercontent.com/EquitySI/vth-community/main/catalog.json",
        ] {
            let address = url(text);
            assert!(!is_allowed(&address), "{text}");
            assert!(!on_navigation(&browser, &address), "{text}");
            on_new_window(&browser, &address);
        }
        assert!(browser.0.borrow().is_empty());
    }

    #[test]
    fn links_pages_of_the_app_stay_in_the_window() {
        let browser = Recorder::default();
        for text in [
            "tauri://localhost/research/alphas/x?tab=setup",
            "http://tauri.localhost/research/alphas/x?tab=setup",
            "https://tauri.localhost/",
            "http://127.0.0.1:5173/research",
            "http://localhost:5173/",
            "about:blank",
            "blob:tauri://localhost/5b1f",
            "data:text/plain,hi",
        ] {
            assert_eq!(leave(&url(text)), Leave::Stay, "{text}");
            assert!(on_navigation(&browser, &url(text)), "{text}");
        }
        assert!(browser.0.borrow().is_empty());
    }

    #[test]
    fn links_the_capability_scope_lists_the_same_hosts() {
        let text = include_str!("../capabilities/default.json");
        let capability: Value = serde_json::from_str(text).unwrap_or_default();
        let permissions = capability["permissions"]
            .as_array()
            .cloned()
            .unwrap_or_default();
        let opener: Vec<&Value> = permissions
            .iter()
            .filter(|p| {
                p.as_str().is_some_and(|s| s.starts_with("opener:"))
                    || p["identifier"]
                        .as_str()
                        .is_some_and(|s| s.starts_with("opener:"))
            })
            .collect();
        assert_eq!(opener.len(), 1, "one opener permission, with a scope");
        assert_eq!(opener[0]["identifier"], "opener:allow-open-url");
        let scoped: Vec<String> = opener[0]["allow"]
            .as_array()
            .cloned()
            .unwrap_or_default()
            .iter()
            .filter_map(|entry| entry["url"].as_str().map(str::to_owned))
            .collect();
        let expected: Vec<String> = HOSTS
            .iter()
            .map(|host| format!("https://{host}/*"))
            .collect();
        assert_eq!(scoped, expected);
        assert!(opener[0].get("deny").is_none());
    }
}
