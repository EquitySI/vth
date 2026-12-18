//! The address of a page of the app (`/research/alphas/x?tab=setup`) when the window reloads it or
//! opens it from a link.
//!
//! Tauri serves `web/dist` under `tauri://localhost` (`http://tauri.localhost` on Windows, which
//! wry turns back into `tauri://localhost` before Tauri sees it). For an address that is no file it
//! already serves `index.html`, so the web router draws the page: the query string is cut first
//! (`tauri` 2.12 `src/protocol/tauri.rs:149-164`), then `x`, `x.html`, `x/index.html` and last
//! `index.html` are tried (`src/manager/mod.rs:375-418`).
//!
//! One case is wrong: the type of that answer is read from the address, not from the file served
//! (`src/manager/mod.rs:446`, `tauri-utils` `MimeType::parse`). A page whose last part ends like a
//! text file, such as the dataset `/research/datasets/prices.csv` (a dataset id may hold a dot),
//! comes back as `text/csv`, and the window shows the source of `index.html` instead of the page.
//! [`serve_pages_as_html`] gives such an answer the type `text/html` again.

use std::borrow::Cow;

use tauri::http::header::CONTENT_TYPE;
use tauri::http::{HeaderValue, Request, Response};

const HTML: &str = "text/html";

/// Whether `body` is an HTML document: it starts, after a byte order mark and blank space, with
/// `<!doctype html`, as `index.html` does.
pub fn is_html_document(body: &[u8]) -> bool {
    let body = body.strip_prefix(b"\xEF\xBB\xBF").unwrap_or(body);
    let start = body
        .iter()
        .position(|byte| !byte.is_ascii_whitespace())
        .unwrap_or(body.len());
    let head = b"<!doctype html";
    body.len() >= start + head.len() && body[start..start + head.len()].eq_ignore_ascii_case(head)
}

/// Gives an HTML document the type `text/html`, whatever its address ends with. Any other answer
/// (a script, a style sheet, a picture of the bundle) is left as Tauri made it.
pub fn serve_pages_as_html(
    _request: Request<Vec<u8>>,
    response: &mut Response<Cow<'static, [u8]>>,
) {
    let typed = response
        .headers()
        .get(CONTENT_TYPE)
        .and_then(|value| value.to_str().ok())
        .is_some_and(|value| value.starts_with(HTML));
    if !typed && is_html_document(response.body()) {
        response
            .headers_mut()
            .insert(CONTENT_TYPE, HeaderValue::from_static(HTML));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;
    use tauri::test::{mock_builder, mock_context, MockRuntime};
    use tauri::utils::assets::{AssetKey, AssetsIter, CspHash};
    use tauri::{App, Assets};

    const INDEX: &str =
        "<!doctype html><html><head><script type=\"module\" src=\"/assets/index-abc.js\"></script></head><body><div id=\"root\"></div></body></html>";
    const SCRIPT: &str = "console.log(1)";

    /// A `web/dist` of one page and its script, served by Tauri's own asset resolver.
    struct Dist(HashMap<String, Vec<u8>>);

    impl Assets<MockRuntime> for Dist {
        fn get(&self, key: &AssetKey) -> Option<Cow<'_, [u8]>> {
            self.0
                .get(key.as_ref())
                .map(|bytes| Cow::Borrowed(bytes.as_slice()))
        }

        fn iter(&self) -> Box<AssetsIter<'_>> {
            Box::new(
                self.0
                    .iter()
                    .map(|(k, v)| (Cow::Borrowed(k.as_str()), Cow::Borrowed(v.as_slice()))),
            )
        }

        fn csp_hashes(&self, _html_path: &AssetKey) -> Box<dyn Iterator<Item = CspHash<'_>> + '_> {
            Box::new(std::iter::empty())
        }
    }

    fn app() -> Option<App<MockRuntime>> {
        let files = HashMap::from([
            ("/index.html".to_owned(), INDEX.as_bytes().to_vec()),
            (
                "/assets/index-abc.js".to_owned(),
                SCRIPT.as_bytes().to_vec(),
            ),
        ]);
        mock_builder().build(mock_context(Dist(files))).ok()
    }

    /// What the window gets for `path`: the body, and its type after [`serve_pages_as_html`].
    fn served(app: &App<MockRuntime>, path: &str) -> Option<(String, String, String)> {
        let asset = app.asset_resolver().get(path.to_owned())?;
        let tauri_type = asset.mime_type().to_owned();
        let mut response = Response::builder()
            .header(CONTENT_TYPE, tauri_type.as_str())
            .body(Cow::Owned(asset.bytes().to_vec()))
            .ok()?;
        let request = Request::builder()
            .uri(format!("tauri://localhost{path}"))
            .body(Vec::new())
            .ok()?;
        serve_pages_as_html(request, &mut response);
        let final_type = response
            .headers()
            .get(CONTENT_TYPE)?
            .to_str()
            .ok()?
            .to_owned();
        let body = String::from_utf8(response.body().to_vec()).ok()?;
        Some((body, tauri_type, final_type))
    }

    #[test]
    fn routes_a_nested_page_address_is_answered_with_index_html() {
        let app = app();
        let app = app.as_ref();
        for path in [
            "/",
            "",
            "/research/alphas/x",
            "/research/alphas/x/",
            "/research/runs/r_1",
            "/plugins/equitysi/yahoo-chart",
        ] {
            let got = app.and_then(|app| served(app, path));
            assert_eq!(
                got,
                Some((INDEX.to_owned(), HTML.to_owned(), HTML.to_owned())),
                "{path}"
            );
        }
    }

    #[test]
    fn routes_the_query_string_never_reaches_a_file() {
        // The protocol cuts `?tab=setup` before the resolver; even uncut it finds no file.
        let app = app();
        let got = app
            .as_ref()
            .and_then(|app| served(app, "/research/alphas/x?tab=setup"));
        assert_eq!(
            got.map(|(body, _, kind)| (body, kind)),
            Some((INDEX.to_owned(), HTML.to_owned()))
        );
    }

    #[test]
    fn routes_a_file_of_the_bundle_is_served_as_itself() {
        let app = app();
        let got = app
            .as_ref()
            .and_then(|app| served(app, "/assets/index-abc.js"));
        assert_eq!(
            got,
            Some((
                SCRIPT.to_owned(),
                "text/javascript".to_owned(),
                "text/javascript".to_owned()
            ))
        );
    }

    #[test]
    fn routes_a_page_whose_name_ends_like_a_file_is_html_again() {
        let app = app();
        for (path, tauri_type) in [
            ("/research/datasets/prices.csv", "text/csv"),
            ("/research/datasets/rows.json", "application/json"),
            ("/research/datasets/notes.txt", "text/plain"),
            ("/research/alphas/x.js", "text/javascript"),
        ] {
            let got = app.as_ref().and_then(|app| served(app, path));
            assert_eq!(
                got,
                Some((INDEX.to_owned(), tauri_type.to_owned(), HTML.to_owned())),
                "Tauri types {path} by its name; the handler serves the page as HTML"
            );
        }
    }

    #[test]
    fn routes_an_html_document_is_known_by_its_start() {
        assert!(is_html_document(b"<!doctype html><p>"));
        assert!(is_html_document(b"\xEF\xBB\xBF\n  <!DOCTYPE HTML>"));
        assert!(!is_html_document(b"date,close\n"));
        assert!(!is_html_document(b"{\"html\": 1}"));
        assert!(!is_html_document(b"<!doctype"));
        assert!(!is_html_document(b""));
    }

    #[test]
    fn routes_an_answer_typed_html_already_is_left_alone() {
        let mut response = Response::new(Cow::Borrowed(INDEX.as_bytes()));
        response.headers_mut().insert(
            CONTENT_TYPE,
            HeaderValue::from_static("text/html; charset=utf-8"),
        );
        serve_pages_as_html(Request::new(Vec::new()), &mut response);
        assert_eq!(
            response
                .headers()
                .get(CONTENT_TYPE)
                .and_then(|v| v.to_str().ok()),
            Some("text/html; charset=utf-8")
        );
    }
}
