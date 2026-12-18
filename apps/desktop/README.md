# Vector Trading Harness desktop app

A Tauri 2 window around the web UI in `../../web`. The window never touches the core: every
action is a `vth` command. The app starts `vth` as a child process (arguments only, no shell) and
returns its JSON. See `specs/28_CLI_CORE_AND_CLIENTS.md` section 5.3.

```
React UI (web/)  --invoke-->  Tauri commands (src-tauri/src/lib.rs)  --spawn-->  vth <argv> --json | --ndjson
```

| Tauri command | Does |
|---|---|
| `pbt_run(argv, stdin)` | Runs a command with `--json`, returns the envelope |
| `pbt_stream(argv, stdin, on_event)` | Runs a streaming command with `--ndjson`; events arrive on the channel, the final envelope is returned |
| `pbt_cancel(call_id)` | `SIGTERM` to the command (the CLI cancels and exits 4) |
| `app_status`, `app_set_config` | Where `vth` is (the field `cli`), the data directory (the Setup page) |
| `app_save_file(bytes)` | Opens the system's save dialog and writes the bytes to the path picked there (`saveFile` in `web/src/api/desktop.ts`); the page never sends a path |

`argv` must start with a command in `src-tauri/allowlist.json`, which is generated from the CLI
registry (`python scripts/export_cli_commands.py`; a test keeps it in sync). `serve`, `ui` and `tui`
are not in it, and `--home`, `--json`, `--ndjson` are set by the app only.

## The window

`tauri.conf.json` describes the main window with `"create": false`; `src/window.rs` builds it from
that description with two handlers the config cannot hold:

- a page address such as `/research/alphas/x?tab=setup` is answered with `index.html` by Tauri on a
  reload or a deep link; `src/routes.rs` keeps that answer typed `text/html` when the last part of
  the address ends like a file (`/research/datasets/prices.csv`);
- a link that leaves the app opens in the system browser when it is an https page of a host in
  `src/links.rs` (`HOSTS`: `github.com`), the same list as the capability's `opener:allow-open-url`
  scope and `EXTERNAL_HOSTS` in `web/src/api/desktop.ts`; any other is refused, and the window
  stays on the app.

Plugin features that call the REST API of `vth serve` have no backend here:
[docs/rest-only-plugin-features.md](docs/rest-only-plugin-features.md).

## How `vth` is found

1. the path saved in Setup, 2. `VT_CLI`, then the old variable, 3. a `vth` next to the app (the
bundled sidecar), 4. `PATH`, 5. a `.venv` in the working directory or its three parent folders
(development). Places 3 to 5 are searched for `vth` before the old command name, which still works
until 0.3.0. A setting saved by an older version of the app is still read. If none is found the
app opens the Setup page.

## Build prerequisites

- Rust (the toolchain pinned in the repository), Node 20+, `pip install .` in the repository
  root (or `maturin develop`) so that `vth` exists.
- Linux: `libwebkit2gtk-4.1-dev libgtk-3-dev librsvg2-dev libayatana-appindicator3-dev libssl-dev
  patchelf` (Debian, Ubuntu). macOS: Xcode command line tools. Windows: WebView2 and the MSVC build tools.

## Run and build

```bash
cd apps/desktop
npm install
npm run dev        # starts the Vite dev server and the window (needs vth on PATH or VT_CLI)
npm run build      # tauri build: web build, then deb/AppImage/dmg/msi bundles
```

`cargo build --features custom-protocol` in `src-tauri` builds a debug binary that loads the
bundled `web/dist` instead of the dev server (run `npm run build` in `web/` first).

## Checks

```bash
cd src-tauri && cargo test --lib           # allow-list, settings, process runner (a fake vth), window, links, save
python ../../scripts/desktop_screenshot.py :99 out.png   # headless check: Xvfb + the binary, then look at the window
```

## Sidecar (a bundle that needs no Python install)

```bash
python apps/desktop/scripts/build_sidecar.py      # PyInstaller build of vth into src-tauri/binaries/
cd apps/desktop && npx tauri build --config src-tauri/tauri.sidecar.conf.json
```

Run it on the platform you bundle for, with the extension installed in the active virtualenv.

## Not done yet

Signing and notarisation, auto-update, and AppImage, dmg and msi bundles are untested (the CI
workflow `.github/workflows/apps.yml` builds them on three systems; it has not run yet).
