# Plugin features in the desktop app

The desktop app has no HTTP server. The window reaches the core only through the app's commands
(`pbt_run`, `pbt_stream`), which run `vth` commands listed in `src-tauri/allowlist.json`. In a
browser the Plugins page and a JS plugin's tab call the REST API of `vth serve`; in the app,
`web/src/api/plugins.ts` sends each read to a read-only `plugins` command instead
(`web/src/api/plugins-desktop.ts`), and the command calls the same service as the REST route
(`vector_trading/services/plugin_desktop.py`).

What an address that is no file gets in the app: the page's origin is the app's own bundle
(`tauri://localhost`, `http://tauri.localhost` on Windows), and the bundle answers it with
`index.html` (see `src-tauri/src/routes.rs`). So a `fetch("/api/v1/...")` left in the app gets
`200` and an HTML page, never an answer of the core: every feature below that is not a command
is not available in the app.

## The plugin commands the app may run

All read-only. A test of the app (`allowlist::tests`) fails when a `plugins` command is added to
the allow-list and not to this table, and when one that changes a plugin is added at all.

| Command | Allowed |
|---|---|
| `plugins asset` | yes |
| `plugins catalog` | yes |
| `plugins entry` | yes |
| `plugins js-datasets` | yes |
| `plugins js-file` | yes |
| `plugins js-history` | yes |
| `plugins js-list` | yes |
| `plugins list` | yes |
| `plugins offers` | yes |
| `plugins source list` | yes |

## The features and what answers them in the app

| Feature | Browser (REST) | App (command) |
|---|---|---|
| Catalog list | `GET /api/v1/plugins/catalog?kind=all` | `plugins catalog --kind all` |
| What this machine offers by click | `GET /api/v1/plugins/changes` | `plugins offers`: every kind `terminal` |
| README text, changelog and pictures of one version of an item | `GET /api/v1/plugins/entry?id=&version=` | `plugins entry <id> [--version <version>]` |
| Pictures of an item, and of its README | `GET /api/v1/plugins/assets/<source>/<revision>/...` | `plugins asset <source> <revision> <path>`; for a picture of a README `<revision>` is the commit of the release |
| Installed JS plugins (the tabs and the Plugins page) | `GET /api/v1/plugins-js` | `plugins js-list` (the page adds each item's id from `installed[].plugin_id`, as the route does) |
| A JS plugin tab's files (page, scripts, styles, images) | `GET /plugins-static/{owner}/{name}/{folder}/...` | `plugins js-file <owner>/<name> <folder> <path>`, read by `web/src/plugins/JsPluginFrame.tsx` |
| A worker plugin's script | `GET /plugins-static/...` | `plugins js-file`, read by `web/src/plugins/worker/WorkerPluginFrame.tsx` |
| A JS plugin's datasets | `GET /api/v1/plugins-js/{owner}/{name}/datasets` | `plugins js-datasets <owner>/<name>` |
| A JS plugin's history read | `GET /api/v1/plugins-js/{owner}/{name}/history` | `plugins js-history <owner>/<name> --dataset ...` |

A plugin's tab is one document the page builds (`web/src/plugins/document.ts`): the page reads
the files and puts them, with the content security policy of the manifest, into a sandboxed frame
with an opaque origin. In the app the files come from `plugins js-file` and the policy is the same
`<meta>` policy, so a plugin reaches exactly the origins of its `connect` list there too.

## Not available in the app, and why

| Feature | Call | Why |
|---|---|---|
| Prepare a change (the review) | `POST /api/v1/plugins/changes/prepare` | A change is never made by a command a program runs (below) |
| Apply a change | `POST /api/v1/plugins/changes/apply` | as above |
| Follow a change job | `GET /api/v1/plugins/changes/jobs/{id}` | as above: there is no job |
| Pin a version | `POST /api/v1/plugins/pin` | as above |
| Pair the page with the terminal | `POST /api/v1/plugins/session/pair` | The app has no terminal to show a code on |
| Confirm the pairing code | `POST /api/v1/plugins/session/confirm` | as above |
| Host reads of a plugin: system sample, usage summary | `GET /api/v1/system/sample`, `GET /api/v1/usage/summary` | No command reads them yet (host API 2, official plugins only) |
| Host reads of a plugin: broker accounts, snapshot, quote | `GET /api/v1/broker-read/...` | No command reads them yet (host API 3, official plugins only) |

Why a change has no command: the REST change flow lets only the page on this machine change a
plugin, and a Python package, a profile or a dataset only from a page paired by a code the server
shows on its own terminal (CCR-41-11). A command cannot tell the app from a bot, an agent or any
other program that starts `vth`, and the app's `vth` runs with no terminal. So the change
commands (`plugins install`, `update`, `remove`, `pin`, `unpin` and the `js-` ones) stay
terminal-only and out of the allow-list, `plugins offers` reports every kind as `terminal` with
the reason `desktop_app`, the page shows the command to type, and `web/src/api/plugins.ts`
refuses every change call in the app before it runs anything.
