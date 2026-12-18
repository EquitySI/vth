//! The main window. `tauri.conf.json` describes it with `"create": false`, and the app builds it
//! here from that description, because the config cannot attach handlers: the type of a page
//! address (`routes.rs`) and the links that leave the app (`links.rs`).

use tauri::webview::NewWindowResponse;
use tauri::{AppHandle, Runtime, WebviewWindow, WebviewWindowBuilder};

use crate::{links, routes};

/// The label of the main window: the capability, the tray and the single-instance handler use it.
pub const MAIN: &str = "main";

/// Builds the main window as `tauri.conf.json` describes it, with the app's handlers.
pub fn create_main<R: Runtime>(app: &AppHandle<R>) -> Result<WebviewWindow<R>, String> {
    let config = app
        .config()
        .app
        .windows
        .iter()
        .find(|window| window.label == MAIN)
        .cloned()
        .ok_or_else(|| format!("tauri.conf.json describes no window '{MAIN}'"))?;
    let navigating = app.clone();
    let opening = app.clone();
    WebviewWindowBuilder::from_config(app, &config)
        .map_err(|e| e.to_string())?
        .on_web_resource_request(routes::serve_pages_as_html)
        .on_navigation(move |url| links::on_navigation(&navigating, url))
        .on_new_window(move |url, _features| {
            links::on_new_window(&opening, &url);
            NewWindowResponse::Deny
        })
        .build()
        .map_err(|e| e.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::{json, Value};
    use tauri::ipc::{CallbackFn, InvokeBody};
    use tauri::test::{get_ipc_response, mock_builder, MockRuntime, INVOKE_KEY};
    use tauri::webview::InvokeRequest;
    use tauri::{App, Manager};

    /// The app as it is built, on the mock runtime: the real config, capability and plugins.
    fn app() -> Option<App<MockRuntime>> {
        mock_builder()
            .plugin(tauri_plugin_opener::init())
            .build(tauri::generate_context!(test = true))
            .ok()
    }

    fn open_url(window: &WebviewWindow<MockRuntime>, url: &str) -> Result<Value, Value> {
        let origin = if cfg!(windows) {
            "http://tauri.localhost"
        } else {
            "tauri://localhost"
        };
        let request = InvokeRequest {
            cmd: "plugin:opener|open_url".into(),
            callback: CallbackFn(0),
            error: CallbackFn(1),
            url: origin.parse().map_err(|_| Value::Null)?,
            body: InvokeBody::Json(json!({ "url": url })),
            headers: Default::default(),
            invoke_key: INVOKE_KEY.to_owned(),
        };
        get_ipc_response(window, request)
            .map(|body| body.deserialize::<Value>().unwrap_or_default())
    }

    #[test]
    fn window_the_config_leaves_the_main_window_to_the_app() {
        let config: Value =
            serde_json::from_str(include_str!("../tauri.conf.json")).unwrap_or_default();
        let windows = config["app"]["windows"]
            .as_array()
            .cloned()
            .unwrap_or_default();
        assert_eq!(windows.len(), 1);
        assert_eq!(windows[0]["label"], MAIN);
        assert_eq!(windows[0]["create"], false, "created by create_main");
    }

    #[test]
    fn window_the_main_window_is_built_from_the_config() {
        let app = app();
        let window = app.as_ref().map(|app| create_main(app.handle()));
        assert!(
            matches!(window, Some(Ok(_))),
            "{:?}",
            window.map(|w| w.err())
        );
        // The mock runtime keeps no title or size; the label and the page it loads are kept.
        let main = app.as_ref().and_then(|app| app.get_webview_window(MAIN));
        assert_eq!(
            main.as_ref().map(|w| w.label().to_owned()),
            Some(MAIN.to_owned())
        );
        let url = main.and_then(|w| w.url().ok()).map(|u| u.to_string());
        assert!(url.is_some_and(
            |u| u.starts_with("http://127.0.0.1:5173") || u.starts_with("tauri://localhost")
        ));
    }

    #[test]
    fn window_the_capability_refuses_a_link_to_a_host_that_is_not_allowed() {
        let app = app();
        let window = app.as_ref().and_then(|app| create_main(app.handle()).ok());
        assert!(window.is_some(), "the main window was not built");
        let Some(window) = window else {
            return;
        };
        for url in [
            "https://example.com/",
            "http://github.com/EquitySI/vth",
            "https://github.com.evil.example/x",
            "https://raw.githubusercontent.com/x",
            "file:///etc/passwd",
            "mailto:someone@example.com",
        ] {
            let answer = open_url(&window, url);
            let text = answer.err().map(|e| e.to_string()).unwrap_or_default();
            assert!(text.contains("Not allowed to open url"), "{url}: {text}");
        }
    }
}
