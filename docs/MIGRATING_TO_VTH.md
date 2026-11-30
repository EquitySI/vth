# Moving to Vector Trading Harness and `vth`

The product is now **Vector Trading Harness** and its command is **`vth`**. This page lists what an
existing user changes. The full list of renamed and kept names is
[Spec 36](../specs/36_PRODUCT_NAMES.md).

## 1. The command

- Run `vth` where you ran `pbt`. Both are installed (`pyproject.toml`, `[project.scripts]`) and
  run the same program with the same options and output.
- `pbt` is an alias until release **0.3.0**, which removes it. When stderr is a terminal and the
  command has no `--json` or `--ndjson`, it prints one line on stderr first:
  `pbt is now vth; the pbt command stops working in 0.3.0.` A script that reads stdout or uses
  `--json` sees no difference.
- Edit your own scripts, shell aliases and cron lines to call `vth`.

## 2. The link in `~/.local/bin`

If you linked the command with `setup.sh --link-cli`, run it again:

```bash
bash setup.sh --link-cli
```

It links `vth` into `~/.local/bin`. It does not remove an old `~/.local/bin/pbt` link; delete that
link yourself once nothing calls `pbt`.

## 3. Bots

The next `vth bots` or `vth chat` command replaces the chief of staff's `AGENT.md` with the new text,
but only when it is byte for byte an old default (`ensure_father` in
`vector_trading/services/bots/store.py`). If you edited it, or wrote your own bots' `AGENT.md`
files or skills, replace `pbt` with `vth` in them yourself.

## 4. The terminal UI and the desktop app

- The terminal UI program is now `vth-tui` (`cargo install --path apps/tui` installs it). `vth tui`
  starts `vth-tui` and, when it is not found, `pbt-tui`.
- `vth-tui` takes `--cli PATH` and reads `VT_CLI` to name the command line. The old `--pbt PATH`
  and `VT_PBT` still work until 0.3.0. The order is `--cli`, `--pbt`, `VT_CLI`, `VT_PBT`, then a
  search of `PATH`.
- With neither, the terminal UI and the desktop app look for `vth` first, then `pbt`, in every
  place they search. The desktop app reads a saved `pbt` setting as its new `cli` setting.

## 5. Docker Compose

- The image and the container are now `vth` (`compose.yaml`). `docker compose up -d` replaces the
  old container.
- `compose.yaml` publishes the server only on `127.0.0.1:8000`. The Traefik route is in its own
  file, `compose.traefik.yaml`, which needs the host name Traefik serves:

```bash
VT_TRAEFIK_HOST=<host> docker compose -f compose.yaml -f compose.traefik.yaml up -d
```

## 6. Your clones of the repositories

The repositories were renamed. GitHub redirects the old URLs, but point your clones at the new
ones:

| Old | New |
|---|---|
| `EquitySI/vector-trading` | `EquitySI/vth` |
| `EquitySI/exec-contrib` | `EquitySI/vth-exec-contrib` |
| `EquitySI/connector-contrib` | `EquitySI/vth-connector-contrib` |

```bash
git remote set-url origin https://github.com/EquitySI/vth.git
git remote set-url origin https://github.com/EquitySI/vth-exec-contrib.git
git remote set-url origin https://github.com/EquitySI/vth-connector-contrib.git
```

Run each line in the clone it names.

## 7. What does not change

The Python distribution `vector-trading`, the import package `vector_trading`, the error classes
such as `VectorTradingError`, every `VT_*` variable except `VT_PBT`, the home and its `vt.sqlite`,
the JSON schema ids `vt.*.v1`, the plugin distributions and their entry point groups, the desktop
identifier and the skill folder `skills/vector-trading` keep their names. Your data, settings,
alphas and installed plugins keep working. [Spec 36](../specs/36_PRODUCT_NAMES.md) section 4 lists
every kept name and why.
