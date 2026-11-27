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

`argv` must start with a command in `src-tauri/allowlist.json`, which is generated from the CLI
registry (`python scripts/export_cli_commands.py`; a test keeps it in sync). `serve`, `ui` and `tui`
are not in it, and `--home`, `--json`, `--ndjson` are set by the app only.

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
cd src-tauri && cargo test --lib           # allow-list, settings, process runner (a fake vth)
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
