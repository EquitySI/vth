# Plugin features with no desktop backend

The desktop app has no HTTP server. The window reaches the core only through the app's commands
(`pbt_run`, `pbt_stream`), which run `vth` commands listed in `src-tauri/allowlist.json`. The
plugin features below call the REST API of `vth serve` with `fetch` instead, so in the desktop app
they have nothing to answer them.

What such a call gets in the app today: the page's origin is the app's own bundle
(`tauri://localhost`, `http://tauri.localhost` on Windows), and the bundle answers an address that
is no file with `index.html` (see `src-tauri/src/routes.rs`). So `fetch("/api/v1/plugins/...")`
does not fail with a network error or a 404: it gets `200` and an HTML page. `call` in
`web/src/api/plugins.ts:199-204` then reads `null` from the failed JSON parse and returns it as
the answer; `readJs` (`web/src/api/plugins.ts:403-411`) does the same.

Read on main `1f54fd1`, with `src-tauri/allowlist.json` as committed there.

## The plugin commands the app may run

Only four, all read-only:

| Command | Allowed |
|---|---|
| `plugins catalog` | yes |
| `plugins js-list` | yes |
| `plugins list` | yes |
| `plugins source list` | yes |

None of the web calls below uses them: the JS plugin list itself is read over REST
(`web/src/api/plugins.ts:413`).

## Features that call REST only

| Feature | Call | Where |
|---|---|---|
| Every call of the Plugins page (one `fetch` with the `X-Requested-By` header) | any `/api/v1/plugins/...` | `web/src/api/plugins.ts:189-197` |
| Catalog list | `GET /api/v1/plugins/catalog?kind=all` | `web/src/api/plugins.ts:209` |
| What this machine offers by click | `GET /api/v1/plugins/changes` | `web/src/api/plugins.ts:212` |
| Entry text of one item (description, changelog, pictures) | `GET /api/v1/plugins/entry?id=` | `web/src/api/plugins.ts:215-216` |
| Prepare a change (the review) | `POST /api/v1/plugins/changes/prepare` | `web/src/api/plugins.ts:219-220` |
| Apply a change | `POST /api/v1/plugins/changes/apply` | `web/src/api/plugins.ts:223` |
| Follow a change job | `GET /api/v1/plugins/changes/jobs/{id}` | `web/src/api/plugins.ts:225-226` |
| Pictures of an item | `GET /api/v1/plugins/assets/...` | `web/src/api/plugins.ts:234-240` |
| Pin a version | `POST /api/v1/plugins/pin` | `web/src/api/plugins.ts:243-244` |
| Pair the page with the terminal | `POST /api/v1/plugins/session/pair` | `web/src/api/plugins.ts:248` |
| Confirm the pairing code | `POST /api/v1/plugins/session/confirm` | `web/src/api/plugins.ts:252` |
| Installed JS plugins (the tabs and the Plugins page) | `GET /api/v1/plugins-js` | `web/src/api/plugins.ts:404,413-415` |
| A JS plugin's datasets | `GET /api/v1/plugins-js/{owner}/{name}/datasets` | `web/src/api/plugins.ts:420` |
| A JS plugin's history read | `GET /api/v1/plugins-js/{owner}/{name}/history` | `web/src/api/plugins.ts:422-429` |
| A JS plugin tab's files (page, scripts, styles, images) | `GET /plugins-static/{owner}/{name}/{folder}/...` | `web/src/api/plugins.ts:436-437`, read by `web/src/plugins/JsPluginFrame.tsx:7-23` |
| A worker plugin's script | `GET /plugins-static/...` | `web/src/plugins/worker/WorkerPluginFrame.tsx:48-52,85` |
| Host reads of a plugin: system sample, usage summary | `GET /api/v1/system/sample`, `GET /api/v1/usage/summary` | `web/src/plugins/shim/local.ts:62-70,86-95` |
| Host reads of a plugin: broker accounts, snapshot, quote | `GET /api/v1/broker-read/...` | `web/src/plugins/shim/broker.ts:44-46` |

A desktop backend for any of them needs a `vth` command (registered, so it lands in
`allowlist.json` through `python scripts/export_cli_commands.py`) and a web call that goes
through the transport (`web/src/api/transport-tauri.ts`) in the app. A test of the app
(`allowlist::tests`) fails when a `plugins` command is added to the allow-list and not to the
first table here.
