# Spec 37: Plugin Packages (list, install, update, remove)

| | |
|---|---|
| **Status** | Ready. Contract (CCR, decision [D-101](24_DECISIONS_AND_OPEN_QUESTIONS.md)). A change needs a CCR ([Spec 21](21_TEAM_WORKFLOW.md) section 6). Built. Amended by CCR-37-1 to CCR-37-15 ([D-136](24_DECISIONS_AND_OPEN_QUESTIONS.md), [Spec 41](41_EXTENSION_INTERFACES.md) section 11): install by folder name, an open catalog, the manifest, data sources, JS plugins; CCR-37-9 to CCR-37-13 ([D-137](24_DECISIONS_AND_OPEN_QUESTIONS.md)): the default repositories as data, one-click install, update and remove from them, and versions for JS plugins and Python packages. CCR-37-16 ([Spec 41](41_EXTENSION_INTERFACES.md) section 11, PLG-36): the prebuilt-wheel install of a native package (sections 6 and 12), withdrawn by CCR-37-17. CCR-37-17 ([Spec 41](41_EXTENSION_INTERFACES.md) section 11, FINAL-02): the five plugin kinds in `list`, `pins.json` v2, the record folders and `vth plugins migrate` (section 3.1); every package is built from its source. CCR-37-18 ([Spec 41](41_EXTENSION_INTERFACES.md) section 11, FINAL-5101): a commit is on a branch or a tag of its repository, and the files of an install are read at the release commit the catalog names (sections 3.1, 4, 6, 10 and 12). CCR-37-23 ([Spec 41](41_EXTENSION_INTERFACES.md) section 11, FINAL-5102): `display_name`, and the tier by the recorded source (section 3). CCR-37-22 ([Spec 41](41_EXTENSION_INTERFACES.md) section 11, FINAL-5103): a plugin of any of the five kinds is installed, updated and rolled back from an address, whose releases are its tags, or from a local folder (sections 3, 4.1, 6, 10 and 12). CCR-37-24 ([Spec 41](41_EXTENSION_INTERFACES.md) section 11, FINAL-5505): the starter list, the plugins a home misses and the plugins that come with a program (section 16). CCR-37-25 ([Spec 41](41_EXTENSION_INTERFACES.md) section 11, FINAL-6703): the read of the manifest of a version for its page (section 12). CCR-37-26 ([Spec 41](41_EXTENSION_INTERFACES.md) section 11, FINAL-6702): the read of the times of the releases with the catalog (section 12). CCR-37-27 (FINAL-7403): `remove` names what uses the plugin and asks, the words of a cancel, a lost network said as one, and six plugins read at a time (sections 4, 6, 10 and 16.4). CCR-37-28 (FINAL-7603): the sixth kind `harness`, its starter group `chat`, and the bots, schedules, chats and the default that use one (sections 3, 3.1, 6, 13 and 16). CCR-37-29 (FINAL-7610): the seventh kind `execution-profile`, whose versions are stored side by side, and its three starter plugins (sections 3, 3.1, 4.1, 12 and 16.1). CCR-37-30 (FINAL-7607): every chat harness is a plugin; `vth examples setup` offers the group `chat`, and an update names `vth doctor` (sections 16.1, 16.5 and 16.6). The amended text is marked; it is built (PLG-02, PLG-03, PLG-13 to PLG-15, PLG-28 and FINAL-02, [Spec 41](41_EXTENSION_INTERFACES.md) section 14). |
| **Milestone** | M6 |
| **Code** | `vector_trading/services/plugin_manager.py`, `vector_trading/services/plugin_sources/` (the source rules, the releases of an address and the inspect), `vector_trading/services/plugin_address.py` (section 4.1), `vector_trading/services/plugin_check.py` (`direct_url.json` and the check child), `vector_trading/cli/commands/plugins.py`, `docs/cli/14_plugins.md`, `web/src/pages/Plugins.tsx`, `web/src/screens/plugins/`, `web/src/api/plugins.ts` |
| **Amends** | [Spec 28](28_CLI_CORE_AND_CLIENTS.md) section 4.2, [Spec 30](30_MOBILE_REMOTE.md) section 4.2, [Spec 31](31_BOT_MODE.md) section 5.3 |
| **Related** | [Spec 41](41_EXTENSION_INTERFACES.md) (the manifest, the conformance suite, the JSON fields of section 3 and 9 as amended), [Spec 33](33_LIVE_CONNECTORS.md) (connector entry points), [Spec 34](34_SANDBOX_LIVE_SPLIT.md) (live halves in an external package), [Spec 35](35_EXECUTION_MODEL.md) section 12 (external algorithms), [Spec 36](36_PRODUCT_NAMES.md) section 4 (package names), D-98 (release trust) |

A user has one place to install the plugin packages for execution and for connectors, and sees
whether an installed package loads into this core. `vth plugins` is that place, and the web and
desktop Plugins page shows it. This spec fixes every name, field, step, message and exit code of
`vth plugins` before any code is written.

---

## 1. Scope

* **In scope.** `vth plugins list` on every surface; `vth plugins install`, `update` and `remove`
  on a person's own terminal (Linux or macOS); a read-only Plugins page on the web and desktop app
  that lists the packages and builds the command to copy into a terminal.
* **Out of scope.** Writing new connectors or algorithms; a package outside the catalog that has no
  `--folder` and no manifest (section 2, CCR-37-1); a free pip requirement or `--index-url`; installs from the desktop app, the web
  page, the gateway, bots or the phone (CCR-37-10 allows installs **from the default
  repositories** from the web or desktop page on the server's own machine, section 5); hash-pinned
  or signed plugin releases (section 13).
* **Running processes are not refused.** A change touches only the Python environment; the result
  says to restart (section 11).

## 2. The catalog

The catalog lives in `services/plugin_manager.py` and has exactly two rows. The package names are
those of [Spec 36](36_PRODUCT_NAMES.md) section 4.

> Changed by CCR-37-1 ([Spec 41](41_EXTENSION_INTERFACES.md) section 11). The catalog is no longer
> exactly two rows. The two rows below stay valid and need no `--folder`. **Any other name** is
> accepted only with `--url` and `--folder` (section 4) and a valid `[tool.vth]` manifest in
> `<folder>/pyproject.toml` ([Spec 41](41_EXTENSION_INTERFACES.md) section 5); `<name>` is that
> `pyproject.toml`'s `[project].name`, PEP 503-normalized. A name that is neither a catalog row nor
> given with `--folder` is refused as an unknown name (section 10).

> Changed by CCR-37-9 ([Spec 41](41_EXTENSION_INTERFACES.md) sections 11 and 15.4). The core ships
> the **default repositories as data**: `vector_trading/data/plugin_sources.default.json`, one
> repository of JS plugins and one of Python packages, each with a catalog of versions
> ([Spec 41](41_EXTENSION_INTERFACES.md) section 15). The code names no repository: a default URL
> is a line of that file, fixed by a release. A name in the Python catalog installs from there
> without `--folder`, with the `url`, `folder` and `commit` the catalog gives. **No person,
> command or file adds a repository**; a later service becomes a source by a new line in the
> shipped file through a CCR to this spec and a release. The free `--url`, `--folder` and `--path`
> stay for a person testing their own package (section 4).

> Changed by CCR-37-14 ([Spec 41](41_EXTENSION_INTERFACES.md) sections 5.3 and 15). Every package
> has an **owner** and a **slug**, and an id `<owner>.<slug>` (`kimnt93.ppo`); a person reads it as
> `kimnt93/ppo`, and the terminal and the API accept both spellings and store the dot form. The
> rules are written once, in `vector_trading/extensions/ids.py`, and used by the core and by the
> validators of both plugin repositories:
>
> * `owner` is the author's GitHub login, lower-cased: 1 to 39 characters of `[a-z0-9-]`, no
>   leading, trailing or doubled hyphen. `slug` is `[a-z][a-z0-9]*(-[a-z0-9]+)*`, 1 to 40
>   characters, and starts with a letter because it becomes a Python identifier.
> * Reserved owners nobody may claim, and `equitysi` (`ids.MAINTAINER_OWNER`) only for the maintainers:
>   `equitysi`, `vth`, `vector-trading`,
>   `js`, `py`, `api`, `static`, `plugins`, `packages`, `catalog`, `install`, `admin`, `root`,
>   `core`, `official`, `community`, `example`.
> * For a namespaced package `[project].name` **equals the id**. Two ids whose PEP 503 forms are
>   equal (`my-user.ppo` and `my.user-ppo`) collide, and the catalog refuses both.
> * The seven packages of the table below and the next rows, **`LEGACY`** in `ids.py`
>   (`vector-trading-connectors`, `vector-trading-exec`, `vth-data-bybit`, `vth-data-dex`,
>   `vth-data-hyperliquid`, `vth-data-okx`, `vth-data-vietnam-ssi`), are owned by `equitysi` with the
>   folder name as slug (`equitysi/connectors`, `equitysi/exec`, `equitysi/bybit`, `equitysi/dex`,
>   `equitysi/hyperliquid`, `equitysi/okx`, `equitysi/vietnam-ssi`); they keep their distribution names, modules and versions.
>   A catalog entry with no `owner` is `equitysi` with the rules that held before (a release of grace).
> * The default catalog entries have `owner` and `slug` (Spec 41 section 15.2); the official core
>   sources (`binance`, `yahoo`, `dnse`, `tradingview`, `synthetic`) are not packages and have no
>   namespace.

> Changed by CCR-37-15 ([Spec 41](41_EXTENSION_INTERFACES.md) sections 7, 15, 16 and 17, built as
> the parser by PLG-27). There is **one default source**: the community repository, one line of
> `plugin_sources.default.json` with no `kind`, one catalog (`index.json`) for every entry. The
> install front is **`vth plugins install <id> [--version V]`** (also `update`, `remove`, `pin`):
> it looks the id up in the catalog and dispatches on the entry's kind, `js` to the JS store, `source`,
> `execution` and `connector` to the pip path of section 6, **`profile`** to a copy and
> **`dataset`** to the existing download job. A profile install reads one YAML at the pinned
> commit, runs the core's own profile validation, writes `<profiles dir>/<market_id>.yaml` and
> nothing else, and refuses the `market_id` of a built-in profile and an existing file of another
> origin; the built-in profile `binance_spot` is listed as an official entry with a `built_in` locator
> and has no install, and the five profiles that left the core install from their official plugins
> ([Spec 07](07_MARKET_PROFILES.md) section 5.0). A dataset install runs the requests of its recipe through the download job the
> Datasets page already has, to the hosts the recipe names and the core knows for those sources.
> Nothing here adds a repository, a host or a source to the core. These install kinds are built
> (PLG-28: `plugin_profiles.py`, `plugin_datasets.py`).

| `name` | `kind` | `group` | `package` |
|---|---|---|---|
| `vector-trading-connectors` | `connectors` | `vector_trading.connectors` | `vector_trading_connectors` |
| `vector-trading-exec` | `execution` | `vector_trading.execution` | `vector_trading_exec` |

* `group` equals `connectors.registry.ENTRY_POINT_GROUP` for the first row and
  `services.execution.plugins.ENTRY_POINT_GROUP` for the second.
* **The core names no repository, host or URL** for either package (`AGENTS.md`: specs and files
  stand alone). The person types the source every time: an `https://` git URL or a local folder.
  CCR-37-9 changes this for the two default repositories only: see the next note.
* Any other name is refused (section 10, "unknown name") unless CCR-37-1 applies. Names are
  compared PEP 503-normalized.

```python
@dataclass(frozen=True)
class PluginSpec:
    name: str
    kind: Literal["connectors", "execution"]
    group: str
    package: str

CATALOG: tuple[PluginSpec, ...]
def find(name: str) -> PluginSpec  # ConfigError for any other name
def list_plugins() -> dict[str, Any]  # vt.plugins.list.v1
def install(name: str, *, url: str | None, commit: str | None, path: str | None,
            notice: Callable[[str], None], progress: Callable[..., None]) -> dict[str, Any]
def update(name: str, *, commit: str | None, notice: Callable[[str], None],
           progress: Callable[..., None]) -> dict[str, Any]
def remove(name: str, *, notice: Callable[[str], None],
           progress: Callable[..., None]) -> dict[str, Any]
def main(argv: list[str] | None = None) -> int  # --check [--only NAME]; run under __main__
```

## 3. `vth plugins list` (`vt.plugins.list.v1`)

`vth plugins list` runs everywhere: terminal, gateway, desktop app and web page. It returns
`{install_mode, changes, cli, items}`.

| Field | Type | Meaning |
|---|---|---|
| `install_mode` | string | `services.updater.detect_install_mode()`: `frozen_sidecar`, `editable_git` or `pip_wheel` |
| `changes` | string | How a person changes plugins on this machine: `"terminal"` (POSIX, not frozen), `"by_hand"` (Windows: pip by hand as `docs/cli/14_plugins.md` shows), `"none"` (`frozen_sidecar`, which wins over `"by_hand"`) |
| `cli` | string | The absolute path of `vth` (`vth.exe` on Windows) next to `sys.executable` when that file exists, else `"vth"`. Copied commands start with it, so they change this environment |
| `items` | list | One item per catalog row, in catalog order |

> Changed by CCR-37-14 (built by PLG-19). Each item gains `owner`, `slug` and `display`
> (`kimnt93/ppo`); for a package with no namespace (the legacy seven and any other name) `owner` is
> `vth`, `slug` is the folder name or the name, and `name` is unchanged.

> Changed by CCR-37-23 ([Spec 41](41_EXTENSION_INTERFACES.md) section 8.6.1, FINAL-5102). Each item
> gains `display_name`, how a person reads the plugin: `exec` for an official one, `kimnt93/ppo` for
> any other. `tier` of an installed plugin follows its `source`: it is `official` when the owner is
> `equitysi` and the files came from EquitySI, so a package from a folder or another address is
> `community`. The legacy seven keep the owner `equitysi`; any other package whose name has no owner
> (`my-feed`) has the owner `""`, the tier `community` and its own name as `display` and
> `display_name`. The table of `list` starts with Name (`display_name`), Id, Kind and Tier. A command
> takes the names of Spec 41 section 8.6.1.

Each item is `{name, kind, group, package, installed, version, source, status, error, provides}`:

| Field | Type | Meaning |
|---|---|---|
| `name`, `kind`, `group`, `package` | string | The catalog row |
| `installed` | bool | A distribution of that name is installed in this environment |
| `version` | string or null | Its version; null when not installed |
| `source` | object or null | From its `direct_url.json`, below |
| `status` | string | `ok`, `broken` (then `error` is set) or `not_installed` |
| `error` | string or null | `"<ExceptionClass>: <message>"`, cut to 500 characters, never a traceback |
| `provides` | list of strings | Connectors: the sorted `"<id>:<ENVIRONMENT>"` keys of the connector classes the distribution registers. Execution: the sorted algorithm names whose `algo_package` is this distribution. Names are compared PEP 503-normalized |

`source` is one of (every URL holds its scheme, host with port and path only: no user, password,
query or fragment; a `file:` folder shows its path):

* `{"kind": "git", "url": ..., "commit": ..., "folder": ...}`: the record has `vcs_info`; `folder`
  is the record's `subdirectory`, or null (CCR-37-6);
* `{"kind": "folder", "path": ..., "editable": bool}`: the record has `dir_info`;
* `{"kind": "other", "url": ...}`: any other record (for example `archive_info`, such as a
  package installed from a catalog wheel before CCR-37-17; the `wheel` source of PLG-43 is
  withdrawn);
* `null`: not installed, or no `direct_url.json` (an install from a package index).

> Changed by CCR-37-6 ([Spec 41](41_EXTENSION_INTERFACES.md) sections 9.1 and 11). `items` holds
> one item per catalog row, in catalog order, **then** one item per other installed distribution
> that registers an entry point in `vector_trading.connectors`, `vector_trading.execution` or
> `vector_trading.sources`, sorted by `name` (one item per distribution and group). The item
> fields are unchanged. `kind` gains `source` and `group` gains `vector_trading.sources`; for a
> distribution outside the catalog `name` is its PEP 503-normalized name, `package` is the
> top-level import package of the entry point's value, and `installed` is true. A `git` `source`
> gains `folder` (a string, or null when the package was built from the repository root). `provides`
> for `source` is the sorted source ids.

> Changed by CCR-37-13 ([Spec 41](41_EXTENSION_INTERFACES.md) sections 11 and 15). Each item of a
> catalog package or of a package in the default Python catalog gains `latest` (the catalog's
> latest version, or null when no default catalog holds it), `update_available` (bool, false when
> pinned), `pinned` (bool) and `yanked` (bool: the installed version is yanked in the catalog).
> `pins.json` under `~/.vector-trading/plugins/` holds the pins of Python packages and JS
> plugins. `changes` keeps its three values; on `"terminal"` the Plugins page of the web or
> desktop app on the server's own machine offers a click for the default repositories (section 5),
> and on `"by_hand"` and `"none"` it offers none.

`list` reads metadata in its own process. It starts one check child (section 8) only when a
catalog distribution is installed, so neither `vth serve` nor the CLI ever imports plugin code or
clears its own registry. In `frozen_sidecar` it starts no child, because that `sys.executable`
cannot run `-m`: every item is `not_installed` and `changes` is `"none"`.

> Changed by CCR-37-24 (FINAL-5505). Each item gains `included` (bool): the bundle record names the
> plugin at the installed version and commit, so it came with the program (section 16.6). A
> `frozen_sidecar` lists those packages as installed, `ok` and `included`; every other package there is
> `not_installed` as before. The text shows `included` in the Status column. The top level gains
> `starter`: one `{plugin, kind, group, line}` for each plugin of a starter group (section 16.1).

> Changed by CCR-37-28 (FINAL-7603). A chat harness is an item of the kind `harness`; its `provides` is the
> harness name. A `starter` row of the group `chat` also has `program_found` (bool): whether the program
> of that harness is on this computer. Every other row has no such field.

> Changed by CCR-37-29 (FINAL-7610). An installed execution profile is an item of the kind `execution-profile`; its
> `provides` is its name. It is one item, at the version it is pinned at, else at the highest stored one that is no
> pre-release, also when more versions are stored; `vth exec profiles list` shows each of them.

> Changed by CCR-37-15 (built by PLG-28). `list` also shows the installed profiles and
> datasets of the catalog (`kind` `profile` and `dataset`, `owner`, `tier`); a profile read from the
> catalog shows `source: community:<id>` in `vth profiles list`, and a built-in profile shows
> `source: built-in`.

> Changed by CCR-37-22 (FINAL-5103). A profile or a dataset installed from an address or a local
> folder (section 4.1) has the `source` of a package: `git` with its `url`, `commit` and `folder`, or
> `folder` with its `path`; its install record holds `{"kind": "git", "url", "folder"}` or
> `{"kind": "folder", "path"}`, and `folder` is `""` for the root of a repository. The keys are only
> added: a record is rewritten by the next change of its plugin, not before. `update_available` and
> `yanked` compare with the catalog, so they are false for such a plugin: `list` sends nothing and
> cannot know the tags of an address. A page shows its source in `js-list` (Spec 41 section 9.3).

### 3.1 The kinds, the records and `vth plugins migrate` (CCR-37-17)

> Added by CCR-37-17 ([Spec 41](41_EXTENSION_INTERFACES.md) sections 1.1 and 11, FINAL-02).

The `kind` of an item is one of the plugin kinds of Spec 41 section 1.1: `connector` (was
`connectors`), `execution`, `dataset` (a source package; was `source`), `profile`, `harness`
(CCR-37-28) and `execution-profile` (CCR-37-29). The catalog rows are `connector` and `execution`. `group`, `name`, `package`, `provides` and every connector
id, source id and algorithm name are unchanged, so installs, journals and the settings that name
them keep working.

**Records.** An installed profile is recorded in `~/.vector-trading/plugins/profile/<file>.json`
and an installed dataset in `plugins/dataset/<file>.json`. The former folders `plugins/profiles/`
and `plugins/datasets/` are still read; a file of the same name in the new folder wins, and a
write or a remove goes to the new folder and deletes the former file. The `commit` of a record is
the commit of the installed release; for a version whose catalog line names none it is the head the
file was read at (CCR-37-18).

**Pins.** `pins.json` is `{"schema": "vt.plugins.pins.v2", "connector": {}, "dataset": {},
"execution": {}, "page": {}}`, each table `{<id>: <version>}`; an id is in one table only. A
`vt.plugins.pins.v1` file (`{"python": {}, "js": {}}`) is still read: its `js` rows are the `page`
table and its `python` rows are pins of their id until they are sorted. A pin written to a v1 file
writes the file as v2 and keeps the rows it could not sort under `python`.

A pinned harness is in a table `harness` (CCR-37-28), which is there once this vth has written the file. The
schema stays `vt.plugins.pins.v2`: a vth from before reads such a file, does not know that table, and drops it
the next time it writes a pin. Then the harness is only no longer pinned; nothing is installed or moved.

**An execution profile (CCR-37-29)** has neither a record in `plugins/` nor a row in `pins.json`. Its versions stand side
by side in `<home>/execution-profiles/<owner>/<name>/`, each with its own record, and the pin is the file
`pin.json` there ([Spec 44](44_EXECUTION_PROFILES.md) section 6). So a vth from before this kind changes none of them, and
`migrate` has nothing to move.

```text
vth plugins migrate [--json]
```

`migrate` (terminal only, `vt.plugins.migrate.v1`, under the plugin lock) moves every record of
the former folders to the new one and sorts the `python` pins into the tables of their kinds: the
kind of the installed package, else of its line in the local copy of the catalog (no request is
sent). It returns `{status, moved, kept, pins: {schema, sorted, unplaced}}`:

| Field | Meaning |
|---|---|
| `status` | `changed` when a file moved or `pins.json` was written, else `unchanged` |
| `moved` | `[{kind, file, from, to}]`: each record moved; a former file whose bytes equal the new one is deleted and listed here |
| `kept` | `[{kind, file, from, to}]`: a former record left in place because the new folder holds another file of that name; the new one is read, and the person deletes the one they do not want |
| `pins.schema` | the schema of `pins.json` after the run, or null when there is no file |
| `pins.sorted`, `pins.unplaced` | the v1 pins sorted into a table, and those whose kind is unknown (still read) |

It is idempotent: a second run moves nothing, writes nothing and is `unchanged`. Nothing runs it
by itself; an install, update, remove or pin reads both layouts, so a machine that never runs it
keeps working.

**Rollback.** An older core reads only the former folders and a v1 `pins.json`. To go back, move
`plugins/profile/*.json` to `plugins/profiles/` and `plugins/dataset/*.json` to
`plugins/datasets/`; an older core reads a v2 `pins.json` as no pins, so pin again. The catalog
cannot be rolled back in place: the core refuses a catalog whose `revision` is lower than its
copy's (section 12), so a rollback of the community catalog republishes the older index under a
higher revision (`CORE_REVISION`).

## 4. The three changes and the source rules

```text
vth plugins install <name> (--url <URL> [--commit <SHA>] [--folder <FOLDER>] [--dry-run] | --path <DIR>)
vth plugins update <name> [--commit <SHA>]
vth plugins remove <name>
```

> Changed by CCR-37-2 ([Spec 41](41_EXTENSION_INTERFACES.md) section 11). `--folder` and
> `--dry-run` work only with `--url`. `--folder` must match `^(data|execution|broker)/[a-z0-9][a-z0-9-]*$`
> (no `.` or `..` segment, no second slash) and names the folder of the repository that holds the
> package; the pip requirement is then `"<name> @ git+<url>@<commit>^0#subdirectory=<folder>"`. The
> core still names no repository: the person types the URL. `--dry-run` runs `resolve` and `inspect`
> (section 6, steps 1 to 3), prints the notice and the manifest, installs nothing, takes no stage
> and exits 0 (`status: "dry_run"`, section 9). `update` of a package built from a folder
> re-resolves the same `--folder`, read from the installed `direct_url.json`.

> Changed by CCR-37-13. From the default Python repository:
> `vth plugins install <name> [--version <X.Y.Z|latest>] [--allow-yanked]` (no `--url`, no
> `--path`), `vth plugins update <name> [--version <X.Y.Z>] [--allow-yanked]` (default: latest),
> `vth plugins pin <name> [<version>]` and `vth plugins unpin <name>`. The catalog gives the `url`,
> the `folder` and the `commit` of the version, and the rest of this section applies: the pip
> requirement is `"<name> @ git+<url>@<commit>^0#subdirectory=<folder>"`. `latest` is the highest
> version that is neither a prerelease nor yanked; a yanked version installs only with
> `--allow-yanked`. A rollback is `install --version` of an older catalog version. Update never
> runs by itself, and a pinned package is not moved by `update` without `--version`.

> Changed by CCR-37-14 (built by PLG-19; `contracts.NAMESPACED_FOLDER_PATTERN` holds the rule).
> `install` takes an id: `vth plugins install kimnt93.ppo [--version V]` (also `kimnt93/ppo`)
> installs from the default repository, and the click does the same. The developer path is `--url
> <repo> --folder execution/kimnt93.ppo` (CCR-37-17: or the version folder of a v2 catalog,
> `<kind>/<owner>/<name>/<version>` with `<kind>` `connector`, `dataset` or `execution`,
> `contracts.KIND_FOLDER_PATTERN`; CCR-37-18: or the entry folder `<kind>/<owner>/<name>` of a
> release that has its code in `src/`, Spec 41 section 15.7). For a namespaced package the
> `--folder` regex is `^(data|execution|broker)/[a-z0-9][a-z0-9.-]*$` (still no `.` or `..` segment,
> no second slash, no leading dot), the folder is `<kind folder>/<id>`, and the inspect step also
> demands that `[project].name` equals the id and that the package holds the import path
> `vth/community_<owner_>/<slug_>/` (Spec 36 section 4). The legacy seven install by their old name
> with the rule above.

Each returns `vt.plugins.change.v1` (section 9). Progress stages, in order: `resolve`, `inspect`,
`stage`, `check`, `install`, `verify`.

**`--url`**

* It must match `^https://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~-]+)+/?$` and have no `.` or
  `..` segment. A trailing `/` is dropped. This refuses SSH, `http://`, a user, a password, a query,
  a fragment and anything a shell or pip would split.
* Before git fetches anything:
  * `git --version` must be 2.43 or newer: the git settings of section 7 need
    `GIT_CONFIG_COUNT`, the environment rule (7.2) needs `GIT_ATTR_SOURCE` (git 2.41) and the
    inspect (section 6, step 3) needs `git check-attr --source`;
  * `git ls-remote --get-url <url>` must print `<url>` unchanged. It reads only local git
    settings, so a URL that the person's `url.<base>.insteadOf` rewrites is refused.

**`--commit`**

* It must match `^[0-9a-f]{40}$`, and works only with `--url`.
* Without it, `git ls-remote --exit-code <url> HEAD` (30 s) gives the default branch head. The
  commit is shown before pip runs (section 6, step 3).

**`--path`**

* It must be an existing folder whose `pyproject.toml` `[project].name` (read with `tomllib`)
  PEP 503-normalizes to `<name>`. It is used as an absolute path.

**`update`**

* A `git` source re-resolves `HEAD`, or takes `--commit`.
* A non-editable `folder` source is rebuilt from its path.
* An editable, `other` or `null` source is refused. A package that is not installed is refused.

**`unchanged`**, with no clone and no pip run:

* `install` or `update` names the git URL and commit already installed, and the item is `ok`;
* `remove` names a package that is not installed. CCR-37-27: so does `remove` of a plugin of any kind
  when the text is a full plugin id; any other text that nothing installed has stays a refusal.
* A folder is always rebuilt.

### 4.1 An address or a local folder, for every kind (CCR-37-22)

> Added by CCR-37-22 ([Spec 41](41_EXTENSION_INTERFACES.md) section 11, FINAL-5103). For `--url` and
> `--path` it replaces the `--folder` and `--dry-run` rules, the `--commit` default, the `--path` rule
> and the `update` rule above; the URL rule, the git version and rewrite checks and the pip
> requirement stay. `services/plugin_sources/releases.py` holds the choices of this section as pure
> functions, `services/plugin_address.py` the steps.

```text
vth plugins install [NAME] --url URL [--version V | --commit SHA] [--folder F] [--allow-yanked] [--dry-run]
vth plugins install [NAME] --path DIR [--dry-run]
vth plugins update NAME [--version V [--allow-yanked] | --commit SHA] [--accept-changes]
```

**A chat harness that asks for more (CCR-41-41).** Between step 3 of section 6, the manifest of the very commit that
would be installed, and step 4, the stage, `update` and `install` compare a `harness` with the installed version
as the review does ([Spec 41](41_EXTENSION_INTERFACES.md) section 16.1). When `widened` names anything, or the manifest of the
installed version cannot be read, the change ends with `CONFIG_ERROR` and exit code 1: nothing is built or
installed, and nobody is asked. The error names each new thing in `details.problems` and the command that takes it, `vth plugins update NAME
--version V --accept-changes` (`--commit SHA` for a commit, neither for a folder). An `install` from another place than the installed one came from
is taken only after `vth plugins remove NAME`. A first install, `--dry-run` and every other kind have no
such stop. The rules `WID-R1` to `WID-R4` are proved in [Spec 43](43_LOGIC_PROOF.md) section 3.23.

`js-install` and `js-update` use the same code for a page and keep their options. All of them are
terminal-only (section 5); without NAME the typed word that is looked for is the address or the
folder.

**The releases of an address** are its tags. One `git ls-remote --exit-code <url> HEAD
refs/tags/v* refs/tags/yanked/v*` reads them; with `--folder F` the patterns are `refs/tags/F/v*` and
`refs/tags/yanked/F/v*`. git matches a pattern at the end of a ref name, so whole names are compared:
only `v<version>` and `yanked/v<version>` (under `F/` with a folder) count, every other ref is
ignored. The commit of an annotated tag is the one it stands for (`^{}`). `yanked/v<version>` takes
the release `v<version>` back. An answer over 4 MB is refused.

**The commit** is `--commit`; else the tag of `--version`; else the highest release that is neither a
prerelease nor yanked; else the default branch head, with a notice that it cannot be rolled back by
version. A yanked release needs `--version` and `--allow-yanked`; neither `--commit` nor the head is a
way around that. The commit must be on a branch or a tag (section 6, step 3).

**The kind** is the one manifest at that commit, in F or at the root: `src/vth-plugin.json` (a page),
`src/profile.yaml` (a profile), `src/execution-profile.yaml` (an execution profile, CCR-37-29),
`src/dataset.json` (a dataset recipe) or `pyproject.toml` (a package,
whose `[tool.vth]` says the kind). Two of them are refused. With none, the folder `<version>/` of the
release is read, for one made before `src/`; then a page whose `vth-plugin.json` is in F itself. F is
1 to 4 plain parts, and its name decides nothing about a page. For a package the root passes the
checks of a folder: the build rule, no link, no submodule, no Git LFS.

**The version** that the manifest states must be the version of the tag.

**The id.** NAME may be left out for `https://github.com/<login>/<repository>`; any other host needs
it. It is a full id, or for a package its exact name.

| Part | From |
|---|---|
| name | the manifest (a page, a package); else the last part of F; else the name of the repository |
| owner | the login, in lower case |
| both, when F is `<kind>/<owner>/<name>` | F: in a repository of many owners the folder says whose it is, and another NAME is refused |

The owner `equitysi` is accepted only from an address of EquitySI (Spec 41 section 8.6.1), and in its
shared repository only for a folder of `equitysi`. For any other owner that is not the login vth says
that nothing at the address shows the owner. A package that shipped before the owners
(`vector-trading-exec`) may still be named exactly from any address; it is `official` only from
EquitySI's.

**A local folder** has the same manifests, or is the folder of one old version. A package says its own
name; a page, a profile and a recipe need the full id as NAME. A symbolic link is refused.

**`update`** reads the recorded source again.

| Recorded source | What it takes |
|---|---|
| an address | the highest release above the installed version, or `--version`, which may be lower: the rollback. No higher release: `unchanged` |
| an address, installed from a commit or the head | the same: it moves to the highest release when that one is higher; an address that has no release is followed at its head |
| a folder | the folder as it is now |

A tag that now names another commit than the installed one of the same version is refused, for
`install` too. An installed version that is yanked is said and stays. A pinned plugin moves only with
`--version`, and the pin moves with it.

**An execution profile (CCR-37-29)** is stored beside the versions that are here, and nothing replaces one. A stored
version with the same content is `unchanged`; with other content it is refused, whatever the commit. An update changes
no choice of an account or a strategy, a rollback stores an older version, and no restart is needed. `remove` removes
every version, names the accounts and strategies that use one and asks once; their next order is then refused
([Spec 44](44_EXECUTION_PROFILES.md) section 7).

**`--dry-run`** prints the kind, the id, the version, the commit, the hosts (`connect` of a page),
what it sends and its credentials, and installs nothing.

## 5. Who may change plugins

`install`, `update` and `remove` run only when a person types them on their own terminal (Linux or
macOS). `list` runs everywhere.

* **The CLI command checks first.** Each change command first requires
  `runner._typed_local((name,))`, and raises the terminal `ConfigError` (section 10) before it
  imports the service. `_typed_local` needs all of: no gateway call and no `VT_BOT_ID`; a form of
  the command in this process's own argv; and `runner._leads_terminal()`, which is true only when
  the process leads the foreground process group of its terminal (always false on Windows).
* **Not through the gateway.** The three changes are `gateway=False`, so `/api/v1/cli` and
  `/api/v1/cli/stream` answer `USAGE` with `'plugins <action>' is not available through the
  gateway.`, and `scripts/export_cli_commands.py` leaves them out of the desktop allowlist.
* **Not from the desktop app or the web page.** Both reach the CLI as a program (an allowlist
  child, or the gateway), which vth cannot tell from an agent. The Plugins page lists the packages
  and builds the exact command to copy into a terminal.
* **Bots.** The Father denies the three changes (`FATHER_DENY`, [Spec 31](31_BOT_MODE.md) section
  5.3) and allows `plugins list`. A worker bot is refused by `VT_BOT_ID` as well.
* **Phone.** `REFUSED` holds all four commands and `MOBILE` none
  ([Spec 30](30_MOBILE_REMOTE.md) section 4.2).
* **Windows.** Changes are refused; `list` works with `changes: "by_hand"`, and
  `docs/cli/14_plugins.md` shows the pip command:
  `python -m pip install --no-deps "vector-trading-exec @ git+https://<host>/<owner>/<repo>@<commit>^0"`,
  then `vth plugins list`.
* **Guard rail, not a wall.** An agent that drives a pty shell with job control passes
  `_typed_local`, as it does for `--unsafe-imports` ([Spec 31](31_BOT_MODE.md) section 4.2).
* **One click from the default repositories (CCR-37-10).** The rules above bind a **free**
  `--url`, `--folder` or `--path`, which stays terminal-only. An install, update, remove, use or
  pin **from the default repositories, by name and version**, is also allowed from the Plugins page
  of the web or desktop app, on the machine that runs the server, through the two-step API of
  [Spec 41](41_EXTENSION_INTERFACES.md) section 16: `prepare` shows the review (the full commit,
  the repository and the manifest, with a widened permission or host highlighted and, for a
  Python package, the banner that it runs code with the person's rights), `apply` runs only what
  was reviewed. The guard of that section is: the request's `extra["origin"]` is `local` (never
  the phone, a tablet, a remote device, a bot, a worker, the Father or a chat turn's harness), the
  credential is the UI session's, the request's `Origin`, `Sec-Fetch-Site` and `X-Requested-By`
  headers are the app's, and `apply` needs the single-use, session-bound `confirm_id` of
  `prepare`. One change runs at a time, under the lock of section 6. It is a guard rail, not a
  wall, like the terminal check. If the gateway cannot tell the UI session from a bot's or a
  worker's credential, Python one-click is not offered and only JS plugins ship it.
* **Not offered.** The desktop bundle (`frozen_sidecar`) cannot run pip, so it offers no Python
  change (`changes: "none"`); JS plugins there need `git` 2.43 or newer. Windows Python packages
  stay `by_hand`.
* **No user sources.** `vth plugins source list` is read-only. There is no `source add` and no
  `source remove`, no user sources file and no entry-point group for sources.

* **A set of plugins (CCR-37-24).** `install --starter [group]` and `install --missing` have the rights
  of `install`: a person's own terminal, and nothing else. They add no scope for a bot, the Father, the
  phone or a paired computer. `vth examples setup` may install the plugins of its accounts and the chat harnesses, only when a
  person typed it on their own terminal; from any other caller it asks nothing and installs nothing,
  with `--yes` too (section 16.5).

## 6. The steps of a change

Every process call goes through `_run` (section 7). `<tmp>` is a new temporary folder removed at
the end. `<requirement>` is `"<name> @ git+<url>@<commit>^0"` or the absolute folder path.
`<commit>^0` names the commit object itself. pip looks up a branch or tag of the name it is
given before it takes a commit, so a ref named like the commit would make it build another
commit; no ref can be named `<commit>^0` (`^` is not allowed in a ref name), so pip builds the
commit vth inspected and records it as `commit_id` in `direct_url.json`.

1. **Gate.** The CLI check of section 5. Then the service checks the catalog name and refuses
   `frozen_sidecar`. It then takes
   `FileLock(Path.home() / ".vector-trading" / "plugins" / f"{sha256(sys.prefix)[:16]}.lock").try_acquire()`
   (`services/bots/_lock.py`) without waiting: one lock per Python environment, released in
   `finally`.
2. **Resolve** (`resolve`). `[sys.executable, "-m", "pip", "--version"]` must succeed. For a URL,
   the git version and rewrite checks of section 4 run, then the commit is resolved.
   > Changed by CCR-37-13. For a catalog install the commit is the version's `commit` in the
   > default Python catalog (`--version`, default `latest`), read at the catalog's revision; the
   > `url` and `--folder` come from the shipped list and the catalog entry. A yanked version
   > resolves only with `--allow-yanked`. Everything after resolve is unchanged.
   > Changed by CCR-37-18. A JS plugin, a profile and a dataset whose version names a `commit`
   > (Spec 41 section 15.7) are read at that commit too; without one, at the default branch head.
   > Changed by CCR-37-22. For an `--url` the one `git ls-remote` of section 4.1 gives the head and
   > the release tags, and the commit is chosen from them.
3. **Inspect** (`inspect`), before pip runs.
   * For a URL:
     * `git clone --filter=blob:none --no-checkout --quiet <url> <tmp>/look` (300 s);
     * `git -C <tmp>/look cat-file -e <commit>^{commit}` must succeed. vth runs no `fetch`. The
       clone holds the branches and tags;
     * `git -C <tmp>/look for-each-ref --count=1 --contains <commit> --format=%(refname)
       refs/remotes refs/tags` must print a line (CCR-37-18). A host may serve a commit that no
       branch and no tag holds, such as one of a fork or one that was pushed over, and git then
       fetches it on demand: that is not a commit of this repository. A commit that fails either
       check is refused (section 10);
     * `git -C <tmp>/look ls-tree -r --full-tree -z <commit>` gives the file list, with each
       entry's mode and blob id;
     * `git -C <tmp>/look check-attr -z --source <commit> ident working-tree-encoding filter -- pyproject.toml`
       gives the attributes git applies to `pyproject.toml` when pip checks it out: the commit's
       `.gitattributes`, its `[attr]` macros and the person's `core.attributesFile`;
     * `git -C <tmp>/look cat-file blob <id>` reads `pyproject.toml`, then each `.gitattributes`
       file of the commit. git fetches each blob from the same host, through the same clone.
       Clause (1) of section 12 names these reads: the commit's file list, `pyproject.toml`
       and all of the commit's `.gitattributes` files.
     * Nothing is checked out, and `GIT_ATTR_SOURCE` is the empty tree (7.2), so no git filter
       runs.
   * For a folder: read `<path>/pyproject.toml` and list `<path>`; a link is a link, whatever it
     points to.
   * Refuse a submodule entry (mode `160000`) or a root `.gitmodules` in any letter case. Apply
     the build rule (7.4, with its root-name, plain-file and attribute parts) and the
     `[project].name` rule. Refuse a `filter=lfs` in any `.gitattributes` of the commit.
   * Then the notice `<name>: <url> at <commit>` (or `<name>: folder <path>`) is printed, still
     before pip runs.
   > Changed by CCR-37-3 ([Spec 41](41_EXTENSION_INTERFACES.md) section 11). With `--folder`,
   > every read above is of `<folder>/pyproject.toml` and the file list under `<folder>`, not the
   > root: the build rule (7.4), the `[project].name` rule and the `[tool.vth]` manifest
   > (Spec 41 section 5) apply to that file. The whole-commit checks stay: any `.gitmodules`,
   > any `filter=lfs` in any `.gitattributes` of the commit, any `160000` entry. The manifest is
   > read here, and the notice that precedes pip also prints its `kind`, `contract_revision`,
   > `hosts`, `sends` and `credentials`, the folder and the commit.
   >
   > Changed by CCR-37-22. The same reads and checks hold for the root of a repository and for a
   > local folder: a symbolic link anywhere in it is refused, and its `[tool.vth]` manifest is read
   > (the two catalog rows need none). A clone before this one finds the plugin (section 4.1): it
   > reads the file list, the `.gitattributes` files and the one manifest. A profile and a recipe are
   > then read as from the catalog, a page as Spec 41 section 8.2 says.
4. **Stage** (`stage`).
   `[sys.executable, "-m", "pip", "install", "--no-deps", "--no-input", "--disable-pip-version-check", "--target", <tmp>/stage, <requirement>]`,
   900 s. For a URL, `extra_env` is `{"GIT_ATTR_SOURCE": <commit>}`, here and in step 7 (7.2).
5. **Stage rule.** The stage holds exactly `<package>/` and one `<package>-<version>.dist-info/`.
   In both catalog rows the dist-info prefix equals the package name. (CCR-37-4: for a package
   outside the catalog, `<package>` is the one top-level package its entry point's value names and
   the dist-info is that distribution's; the rule is otherwise unchanged.) Anything else
   (`vector_trading/`, `bin/`, a second package) gives `check_failed` naming the extra entries,
   because a package could ship files that replace core modules.
   > Changed by CCR-37-14 (built by PLG-19). For a namespaced package the stage holds exactly
   > `vth/` and one dist-info. Below `vth/` there is only `vth/community_<owner_>/<slug_>/`, and
   > no `__init__.py` in `vth/` or in `vth/community_<owner_>/`, so many packages share the `vth`
   > namespace and none can replace another's files. Anything else (a top-level `vth/__init__.py`,
   > a second top-level folder, a path of another owner or slug) is `check_failed`, as today. The
   > legacy seven keep the stage rule above.
6. **Check** (`check`). The check child (section 8; CCR-37-5: it also imports the entry points of the
   group the manifest's `kind` names and runs the conformance function of
   [Spec 41](41_EXTENSION_INTERFACES.md) section 6 offline) runs with `<tmp>/stage` first on
   `PYTHONPATH`. It must report `ok` with the staged version and commit, else `check_failed` with
   its error. The environment has not changed.
7. **Install** (`install`). The step 4 argv with `--force-reinstall` in place of
   `--target <tmp>/stage`, 900 s.
8. **Verify** (`verify`). The check child without the stage must report `ok` with the same version
   and commit. Otherwise a `DataError` names what is installed and the child's error (section 10,
   "verify fails").
9. **Remove.** After the lock, `[sys.executable, "-m", "pip", "uninstall", "-y", "--disable-pip-version-check", <name>]`
   runs (120 s). The check child must then report `not_installed`.

> **CCR-37-27 (FINAL-7403): what a change says before and when it stops.**
>
> * **`remove` names what uses the plugin, of every kind, then asks once.** The uses are those of
>   `plugin_sources.removal.uses_of_removal`: accounts (`<connector>:<account>`), market profiles that
>   extend a profile, datasets of a data source, followed datasets, alphas, saved strategies (the newest
>   version and each version an account runs), commands of agents and schedules. The readers are those of
>   section 16.3. The package is not imported: what it serves is read from its entry points, the list of
>   section 16.1 and the names kept when an account was added. A store or a file that cannot be read is
>   named as `could not be checked`, without its path. What the core serves itself is no use. A plugin
>   without uses is removed without a question. `--yes` shows the list and goes on; without a terminal
>   and without `--yes` it is `CONFIG_ERROR` and nothing changes.
> * **A cancel says one thing.** After a no or a Ctrl-C: `Cancelled. Nothing was changed.`,
>   `CANCELLED`, exit code 4, also when the git or pip that ran died of the same Ctrl-C. Once stage
>   `install` has begun it is `Cancelled while the change was made. See what is installed now: vth
>   plugins list`. `runs delete` and `bots secrets set` use the first sentence too.
> * **`list` leaves out a catalog package** that is not installed and that no source holds (by the local
>   copy of the catalog; the list of section 16.1 while there is none).

| Call | Timeout |
|---|---|
| `git --version`, `git ls-remote --get-url` | 30 s |
| `git ls-remote --exit-code <url> HEAD <the tag patterns>` | 30 s |
| inspect clone, `cat-file`, `for-each-ref`, `ls-tree`, `check-attr` | 300 s |
| `pip --version` | 30 s |
| pip stage, pip install | 900 s (`updater.PIP_TIMEOUT_SECONDS`) |
| pip uninstall | 120 s |
| check child | 60 s |

**Rejected:** install first and roll back on a failed check. Roll-back cannot restore a folder
source, or a commit that is gone from the remote, and the environment is broken in between.
Staging changes nothing until the build has passed.

### 6.1 A prebuilt wheel (CCR-37-16, withdrawn)

> Added by CCR-37-16 (PLG-36) and withdrawn by CCR-37-17 (FINAL-02). A plugin is Python only
> ([Spec 41](41_EXTENSION_INTERFACES.md) section 17.7): every install and update takes steps 1 to
> 8 above and builds the package from its source at the catalog's commit, under the build rule of
> section 7.4. A catalog line that still lists `wheels` is read, and its wheels are ignored; no
> wheel is fetched, and `services/plugin_wheel.py` and the wheel record are removed. A package
> installed from a wheel before this shows `source.kind` `other`; `vth plugins install <id>
> --version <V>` builds it again from its source.

## 7. The environment rule, the git settings and the build rule

### 7.1 One process seam

```python
def _run(argv: list[str], *, timeout: float, cwd: Path | None = None,
         extra_env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]
```

It calls `subprocess.run(argv, capture_output=True, text=True, stdin=subprocess.DEVNULL,
timeout=timeout, cwd=cwd, env=..., check=False)`. `OSError` and `TimeoutExpired` become
`DataError`. Tests replace this one function.

### 7.2 The environment rule

The environment is `_child_env(os.environ)`, plus `extra_env`. `_child_env(base) -> dict[str, str]`:

* drops every `VT_*` variable: vth's credential overrides live there
  (`VT_CONNECTORS_KEY`, `VT_CONNECTORS_<CONNECTOR>_<FIELD>`);
* drops `GIT_ALLOW_PROTOCOL` and `GIT_CONFIG_PARAMETERS`, because either one overrides the git
  settings below;
* drops `GIT_PROTOCOL_FROM_USER`, because a `0` would refuse the main clone;
* drops any `GIT_CONFIG_COUNT`, `GIT_CONFIG_KEY_<n>` and `GIT_CONFIG_VALUE_<n>`;
* drops the variables that point git at another repository, object store, index, work tree,
  history or ref set, because a caller's value would make vth judge, or pip build, something
  other than the clone: every name `git rev-parse --local-env-vars` prints (git 2.43:
  `GIT_ALTERNATE_OBJECT_DIRECTORIES`, `GIT_CONFIG`, `GIT_OBJECT_DIRECTORY`, `GIT_DIR`,
  `GIT_WORK_TREE`, `GIT_IMPLICIT_WORK_TREE`, `GIT_GRAFT_FILE`, `GIT_INDEX_FILE`,
  `GIT_NO_REPLACE_OBJECTS`, `GIT_REPLACE_REF_BASE`, `GIT_PREFIX`, `GIT_INTERNAL_SUPER_PREFIX`,
  `GIT_SHALLOW_FILE`, `GIT_COMMON_DIR`) and `GIT_NAMESPACE`;
* drops a caller's `GIT_ATTR_SOURCE`;
* adds `GIT_TERMINAL_PROMPT=0`, `GIT_ATTR_SOURCE` set to the empty tree
  `4b825dc642cb6eb9a060e54bf8d69288fbee4904`, and the git settings of 7.3;
* sets `PIP_DISABLE_PIP_VERSION_CHECK=1`, whatever the caller's value is: pip before 25 does not
  hand `--disable-pip-version-check` to the pip it starts for the build requirement, and that one
  would ask the index for `pip` as well as `setuptools`.

Everything else passes: `HOME`, the proxy variables, pip's and git's own settings. The person's
other environment variables are not hidden from the build or the check child.

`GIT_ATTR_SOURCE` makes git read attributes from that tree instead of the `.gitattributes`
files of a work tree; the person's own attribute files still apply. vth's own git calls so read
no repository attributes. pip's stage and install of a URL source get
`GIT_ATTR_SOURCE=<commit>` through `extra_env`: pip checks out the default branch, then the
commit, and does not write again a file whose blob is the same in both, so without it the
default branch's attributes (an `ident`, a filter) would stay in the files pip builds from.
With it, both checkouts use the attributes of the commit that step 3 inspected.

### 7.3 Git settings

They are set as `GIT_CONFIG_COUNT=7` with `GIT_CONFIG_KEY_<n>` and `GIT_CONFIG_VALUE_<n>`, so every
git process that vth or pip starts reads them, and they take precedence over the person's global
and system config. `GIT_PROTOCOL = "https"` names the one allowed protocol; it is read at call
time, and the functional tests set `"file"`.

| Setting | Value | Effect |
|---|---|---|
| `protocol.allow` | `never` | every protocol not named below is refused |
| `protocol.https.allow` | `user` | https works for the fetches vth and pip ask for. Git marks submodule fetches as not from the user, so every submodule is refused before it connects, whatever its URL: another host, a relative path, ssh or file |
| `http.followRedirects` | `false` | a redirect fails instead of moving git to another host |
| `filter.lfs.process`, `filter.lfs.smudge` | empty | git never starts git-lfs |
| `filter.lfs.required` | `true` | checking out a file marked `filter=lfs` fails instead of installing a pointer file |
| `transfer.bundleURI` | `false` | git downloads no bundle a server offers (a bundle URI can name another host), even when the person has turned bundle URIs on |

The person's proxy, credential helpers, hooks and git filters other than Git LFS still apply. A
repository can name such a filter in the commit's `.gitattributes` for its other files; pip's
checkouts read the commit's attributes (7.2), and a filter on `pyproject.toml` is refused (7.4).

### 7.4 The build rule

It is checked in step 3 for both sources, so that pip downloads `setuptools` and nothing else for
the build. `--no-deps` does not limit the build: build requirements, a direct-URL requirement,
`setup_requires` and an in-tree backend each make pip fetch or run more.

* `[build-system].requires` is exactly one requirement, `setuptools>=N` with N at least 77,
  optionally followed by `,<M` (spaces and tabs ignored; a line end is refused, as pip's parser
  refuses it). No other name, extra, marker or URL.
* `[build-system].build-backend` is `setuptools.build_meta`, and there is no `backend-path`.
* The source root has no entry whose name reads as `setup.py` or `setup.cfg` on a disk that
  ignores letter case (macOS by default): root names are compared after removing the code
  points HFS+ ignores, NFKC normalization and case folding, so `SETUP.PY`, `Setup.cfg`,
  `ſetup.py` and fullwidth letters count.
* Exactly one root entry folds to `pyproject.toml`, and it is spelled `pyproject.toml`.
* `pyproject.toml` is a regular file: mode `100644` or `100755` in git, a file that is not a link
  in a folder. Not a symbolic link, a folder or a submodule.
* No git attribute changes `pyproject.toml` on checkout: no `ident`, `working-tree-encoding` or
  `filter`, whether it comes from the commit's `.gitattributes`, an `[attr]` macro or the
  person's attribute files. Line-end conversion (`eol`, `text`, `core.autocrlf`) is allowed:
  TOML reads CRLF as LF, and no accepted value holds a line end.
* A missing `[build-system]` is refused.

The `found` part of the build-rule message (section 10) names the first difference: the setup
file as spelled (`found SETUP.PY`), a second spelling (`found PyProject.toml as well as
pyproject.toml`, or `found PyProject.toml` when it is the only one), the kind of entry
(`found pyproject.toml as a symbolic link`, `as a folder`, `as a submodule`, `as a special
file`) or the attribute (`found pyproject.toml with the git attribute ident`, `filter=<driver>`,
`working-tree-encoding=<encoding>`).

> **No compiled code** (CCR-37-20, FINAL-43). The rule is `PY-ONLY` of the checker
> ([Spec 41](41_EXTENSION_INTERFACES.md) section 17.7, `scan.compiled_findings`), applied in two
> places; `plugin_sources/compiled.py` holds both.
>
> * **Before the build**, in step 3 and so also for an update and a `--dry-run`, for `--path`,
>   `--url` and the catalog: the names of all files of the package folder and the text of its
>   `pyproject.toml`. A source of a compiled language, a native library, a build file such as
>   `CMakeLists.txt` and an `ext-modules` table are refused, and pip never builds the source. The
>   package folder is `<folder>`, or the root of the source without `--folder`; of a folder on disk,
>   `.git` is left out and a symbolic link counts by its own name.
> * **After the build**, on the stage of step 5 and in `check_stage`: a `WHEEL` file whose tags are
>   not exactly `py3-none-any`, or a staged file whose name the rule refuses, gives `check_failed`,
>   before the check child runs and before anything reaches the environment.

The build can still run the package's own code (setuptools may import it for a dynamic version),
and the check and every later load do. vth does not limit what that code sends (section 12).

## 8. The check child

* argv: `[sys.executable, "-P", "-m", "vector_trading.services.plugin_manager", "--check"]`, plus
  `--only <name>` for a change; 60 s.
* Its working folder is a new empty temp folder. With `-P`, neither a checkout nor a stray module
  can shadow the installed copy.
* It loads plugin code with stdout sent to stderr (`contextlib.redirect_stdout`). Its last stdout
  line is one JSON list of items (the item shape of section 3).
* If it prints no report, each item it was asked about is `broken` with
  `the check printed no report`. A timeout gives `the check took longer than 60 s`.
* **Connectors:** `registry.clear()`, then `registry.register_all(entry.load())` for each entry
  point the distribution declares in the group, which gives `provides`; then `registry.clear()` and
  `registry.describe_all()`. This loads the built-ins and every package, and fails on a colliding
  half, naming its package. A `contract_revision` outside the core's range is `broken`.
* **Execution:** `services.execution.plugins.discover_algos()`. An `ExecutionPluginError` makes the
  item `broken` with its message. `provides` comes from `algo_package`.
* **Sources** (CCR-37-5): the entry points of `vector_trading.sources` are loaded; `provides` is the
  sorted source ids. Each class goes through `check_source`, each execution algorithm through
  `check_algo` and each connector class through `check_connector`
  ([Spec 41](41_EXTENSION_INTERFACES.md) section 6); a finding is the item's `error`. A
  `contract_revision` outside the range of Spec 41 section 3 is `broken`.
* A distribution installed without an entry point in its group is `broken`:
  `<name> declares no entry point in <group>`.
* An error is `"<ExceptionClass>: <message>"`, cut to 500 characters, never a traceback.

## 9. `vt.plugins.change.v1` and exit codes

Each change returns `{action, name, before, after, status, error, restart_required}`. CCR-37-6
adds `manifest` (the reviewed `[tool.vth]` as `{kind, contract_revision, hosts, sends, credentials}`,
or null) and the status `dry_run` ([Spec 41](41_EXTENSION_INTERFACES.md) section 9.2).

| Field | Type | Meaning |
|---|---|---|
| `action` | string | `install`, `update` or `remove` |
| `name` | string | The catalog name |
| `before`, `after` | object or null | `{"version", "commit"}` (`commit` is null for a folder), or null when not installed |
| `status` | string | `changed`, `unchanged`, `check_failed` or `dry_run` (CCR-37-6; exit 0, `after` is what an install would give, `restart_required` is false) |
| `error` | string or null | The check child's error when `check_failed` |
| `restart_required` | bool | True only for `changed` |

| Outcome | Exit code |
|---|---|
| `changed`, `unchanged`, `dry_run` | 0 |
| `check_failed` (the environment is as it was; `Result.exit_code = 1`) | 1 |
| a refusal of section 10 (`ConfigError` or `DataError`) | 1 |

Text output: `list` prints a table of name, kind, status, version, source and provides, then each
error; a change prints a `key  value` block. `--json` and `--ndjson` follow
[Spec 28](28_CLI_CORE_AND_CLIENTS.md) section 2; the changes stream progress (`stream=True`) and
the notice of step 3 is a `notice` event with `--ndjson`.

## 10. Refusals

Every row is a `ConfigError` (exit 1) except the last seven, which are `DataError` (exit 1).
`<source>` is the folder, or `<url> at <commit>`:

| When | Message |
|---|---|
| a free `--url` or `--path` not typed on the person's own terminal (CCR-37-10) | `vth plugins <action> runs only when a person types it on their own terminal (Linux or macOS); the gateway, the desktop app, bots, the phone and programs that start vth cannot change plugins. On Windows, install with pip as docs/cli/14_plugins.md shows, then run: vth plugins list` |
| unknown name | `unknown plugin package '<name>'; known: vector-trading-connectors, vector-trading-exec; any other package needs --folder and a [tool.vth] manifest` (CCR-37-1) |
| bad `--folder` (CCR-37-22) | `--folder must be a folder of the repository, such as page/owner/name: 1 to 4 parts of letters, digits, '.', '_' and '-'` |
| `--folder` or `--commit` with a local folder (CCR-37-22) | `--folder and --commit work only with a git URL` |
| no plugin there (CCR-37-22) | `no plugin in <F or the root> of <url> at <commit>: looked for <the four manifests>; name its folder with --folder` |
| two plugins there (CCR-37-22) | `<where> holds more than one plugin: <their manifests>` |
| no release of `--version` (CCR-37-22) | `<url> has no release <V> (a tag such as v1.0.0); the newest are <at most five>` |
| a yanked release (CCR-37-22) | `<V> of <url> is yanked; to install it anyway, name it with --version <V> and add --allow-yanked` |
| the tag was moved (CCR-37-22) | `v<V> of <url> was moved; remove the plugin and install it again if you trust the change` |
| a name of EquitySI from another address (CCR-37-22) | `equitysi/<name> is a name of EquitySI; this address is not theirs` |
| another name than the folder's (CCR-37-22) | `<kind>/<owner>/<name> is a plugin of <owner>, not <NAME>` |
| another name than the manifest's (CCR-37-22) | `the plugin at this address is called <name>, not <NAME>` |
| no NAME, and the host does not say the owner (CCR-37-22) | `give the name of the plugin too, in full (<owner>/<name>, or the exact name of its package): only an address at https://github.com says whose it is` |
| no manifest or a bad one (CCR-37-3) | `<source> has no valid [tool.vth] manifest: <the manifest rule that failed>` |
| the manifest's kind and the folder differ (CCR-37-3) | `<source> is in <folder>, which holds <kind> packages, but its manifest says <manifest kind>` |
| frozen build | `this vth is the desktop app's bundled build, which cannot install plugin packages; install vth with Python to use them` |
| lock held | `another plugin change is running in this Python environment; wait for it to finish and run the command again` |
| no pip | `this Python environment has no pip (<sys.executable>); add pip to it first` |
| not exactly one of `--url`, `--path` | `give exactly one of --url and --path` |
| bad URL | `--url must look like https://host/owner/repo: no user, password, query, fragment or spaces` |
| bad commit | `--commit must be a full 40-character lowercase commit hash` |
| git too old | `vth plugins needs git 2.43 or newer; found <version>` |
| URL rewritten by git settings | `your git settings rewrite <url> to <rewritten>; vth plugins fetches only the URL you type, so type that URL or remove the rewrite` |
| bad folder or source | `<path> is not a folder`, `<source> has no pyproject.toml`, or `<source> holds the package '<found>', not <name>` |
| submodules (a `160000` entry, or a root `.gitmodules` in any letter case) | `<source> uses git submodules; vth plugins installs only repositories without them, because a submodule can fetch from other hosts` |
| build rule | `<source> must build with setuptools alone: requires = ["setuptools>=77"] (an upper bound may follow), build-backend = "setuptools.build_meta", no backend-path, no setup.py or setup.cfg; found <the first difference>` (7.4) |
| compiled code in the source (CCR-37-20) | `<source> holds compiled code, and vth installs only Python: <file> <what the rule says>`, for at most three files, then `(and <n> more)` (7.4) |
| the manifest of a release states another version than the catalog, or than its tag (CCR-37-18, CCR-37-22) | `<id, or the address> <version>: the release at <commit> states <other>; nothing was changed` |
| `filter=lfs` in a `.gitattributes` of the commit | `<source> uses Git LFS; vth plugins does not download Git LFS files` |
| update, not installed | `<name> is not installed; run: vth plugins install <name> with --url or --path` |
| update, editable | `<name> is installed in editable mode from <path>; its changes apply after a restart, so there is nothing to update` |
| update, `other` or `null` source | `<name> was installed by hand or from a package index; install it again with --url or --path` |
| git, pip or a read of the catalog cannot reach its host (CCR-37-27, checked before the rows below) | `no network connection to <host>. Check the network of this computer, then run the command again.` |
| git cannot read the URL | `git could not read <url>: <git's last stderr line>. Check the URL and your git sign-in for that host.` |
| git's error names an HTTP 3xx (checked before the row above) | `<url> redirects; vth plugins does not follow redirects, so type the URL it redirects to` |
| commit on no branch and no tag of the repository, also when the host serves it (CCR-37-18) | `<url> has no commit <commit> on a branch or tag` |
| pip fails | `pip failed (<stage, install or remove>): <pip's last 5 lines>` |
| pip's output holds `smudge filter lfs failed` (checked before the row above) | `<url> uses Git LFS at <commit> or on its default branch, which pip checks out first; vth plugins does not download Git LFS files` |
| verify fails | `<name> <version> is installed, but a new Python process does not load it: <error>. Check pip's target, prefix and user settings (python -m pip config list), or run: vth plugins remove <name>` |

A stage that is not Python alone (CCR-37-20) is no refusal but a result, `check_failed` with exit
code 1, as every stage problem: `the staged wheel is built for <tags>, not py3-none-any: vth installs
only Python`, or `the staged build holds compiled code: <file> <what the rule says>`.

`git ls-remote` exit codes 2 (no such ref) and 128 (no such repository, or no access) map to "git
cannot read the URL", with git's last stderr line. git output with `returned error: 3xx` (for
example `returned error: 301`) maps to the redirect row.

## 11. Restart

A change touches only the Python environment. `vth serve`, the desktop app, and paper, live and
exec runs keep what they loaded: the connector registry loads entry points once per process, and
`discover_algos` follows [Spec 35](35_EXECUTION_MODEL.md) section 12. Running processes are not
refused. A `changed` result says:

`Restart vth serve, the desktop app and any paper, live or exec run to load the change.`

The Plugins page shows the same text after a person runs a copied command and presses Refresh.

## 12. Outbound data

The owner allowed this outbound data (2026-11-30), in these words:

> Outbound data (asked for by this issue): `vth plugins install` and `vth plugins update`, typed by a person on their own terminal, run that person's git and pip with the person's own settings, so their proxy, credentials and git programs (such as a credential helper, a hook, or a git filter other than Git LFS) work as in any git or pip command. (1) For an `--url` source, git contacts only the host of the `https://` URL the person typed: `git ls-remote`, a clone by vth that reads the commit's file list, `pyproject.toml` and all of the commit's `.gitattributes` files, and a clone by pip that checks out the default branch, then the commit, and builds it, with git's User-Agent and the person's git credentials for that host; vth makes git refuse redirects, submodules, Git LFS files, every protocol but https, and URLs that the person's git settings rewrite. (2) pip contacts the package indexes the person configured (by default `https://pypi.org/simple/`, with files from `https://files.pythonhosted.org`) and the file hosts they link to, only to download `setuptools`, the one build requirement vth accepts, with pip's standard User-Agent: the versions of pip, Python, the operating system (with its distribution, kernel and libc) and OpenSSL, of setuptools and the Rust compiler when installed, the CPU type, whether it looks like a CI run, and `PIP_USER_AGENT_USER_DATA` if the person set it; `--no-deps` stops runtime dependency downloads. (3) Building and checking the package run the package's own code, as every later load of it does, and vth does not limit what that code sends. `vth plugins remove` sends nothing; `vth plugins list` sends nothing itself and loads the installed packages, whose code (3) covers.

For the installs of section 4.1 the owner allowed this too (2026-12-23), in these words (CCR-37-22):

> For a repository address that a person typed, git also reads from that same host the names of the release tags and the plugin's own files at the chosen commit: the files of a page, `profile.yaml`, `dataset.json` or `pyproject.toml`. No other host is contacted, and nothing about the machine or the installed plugins is sent.

Nothing else leaves the machine. Widening any part (another build requirement, another protocol,
following redirects, submodules, Git LFS) needs a new outbound sentence from the owner.

> **The catalog read (CCR-37-11 as built by PLG-03).** A catalog read (`vth plugins js-versions`,
> `js-outdated`, `update`, `install` by id, each typed by a person, and the Plugins page of the web
> or desktop app on the person's own machine, on its own request or on a click) is one HTTPS `GET`
> of the default repository's root `index.json` from `raw.githubusercontent.com`, with
> `If-None-Match` and the ETag of the copy kept in the plugins cache folder
> (`~/.vector-trading/plugins/cache`): a `304` costs no body. The host is pinned (no other host is
> read, and no proxy setting moves it) and a redirect is refused, never followed. Each read is
> capped: 1 MB for
> the catalog, 400 KB for an image, 20 KB for a text, and 10 s per request. A
> copy checked less than 10 minutes ago is used without a request, at most one request a minute is
> sent after a failure, and when the host cannot be read the last copy is served marked offline; a
> catalog whose `revision` is lower than the copy's is refused. The request carries vth's fixed
> User-Agent, the path and the machine's IP address, and nothing about the machine, the installed
> plugins, the usage or the datasets. Nothing reads the catalog with git, and `vth plugins list`
> reads only the local copy. Nothing runs in the background or at start-up.
>
> Git over https to `github.com` runs only to **stage the files of an install**, anonymously
> (no credential is asked for or sent) and with the settings of section 7.3: the version folder of
> a JS plugin, the `profile.yaml` of a profile or the `dataset.json` of a dataset, read at the
> release commit the catalog names (CCR-37-18; a version without a commit is read at the head of the
> default repository). An install of a Python package from a default repository then sends
> what (1) to (3) above allow for a `--url` source.

> **CCR-37-16: the prebuilt wheel read, withdrawn by CCR-37-17.** No wheel is fetched: the
> `GET` of `wheels/<id>/<version>/<file>.whl` is removed, and an install sends only what the
> catalog read and the git build above send. `vth plugins migrate` sends nothing.

> **CCR-37-15: no new outbound path.** One default source, its catalog read as above. A **dataset
> install** is a download job the person already starts from the Datasets page, to the source hosts
> the core already knows (`https://api.dnse.com.vn`, `https://data-api.binance.vision`,
> `https://fapi.binance.com`, `https://query1.finance.yahoo.com`); the recipe names them, the core
> refuses a recipe whose hosts differ, and the review lists the requests and the hosts before the
> click. A profile install sends nothing after the catalog read and the staging read of its
> `profile.yaml`. Images and texts of an entry are read from `raw.githubusercontent.com` as above
> (an image against the SHA-256 the catalog lists) and never fetched from another host.

> **CCR-37-21: the README of a plugin and its pictures (FINAL-5111).** The owner confirmed this
> outbound data on 2026-12-24, in these words:
>
> > when a person opens a plugin's detail page or runs `vth plugins entry`, the core sends HTTPS GETs to `raw.githubusercontent.com` (the host the catalog uses) for that plugin's `README.md` and the pictures it names, at the release commit or on `main`. Each carries the path, vth's fixed User-Agent and the machine's IP address, and on `main` the ETag of the copy. Nothing about the machine, the installed plugins, the usage or the datasets is sent. No other host is read; a redirect is refused.
>
> A README is read up to 128 000 bytes and a picture up to 400 000 bytes, 10 s per request, at most
> 12 pictures of a README. What is read at a release commit is kept and not asked for again; a file
> the host does not have is not asked for again for 10 minutes ([Spec 41](41_EXTENSION_INTERFACES.md)
> sections 15.4 and 15.6).

> **CCR-37-25: the manifest of a version, named by issue #1314 (FINAL-6703).** When a person opens the
> page of a version that this machine has no copy of, or runs `vth plugins entry` for it, one more
> HTTPS GET to `raw.githubusercontent.com` reads the manifest of that version: `vth-plugin.json`,
> `dataset.json` or `pyproject.toml`, at most 128 000 bytes, 10 s; a profile has none. It is read at
> the commit of its release, or on `main` when the version names no commit, with the same headers as
> the README: the request carries the path, vth's fixed User-Agent and the machine's IP address, and
> on `main` the ETag of the copy. Nothing about the machine, the person or the installed plugins is
> sent. No other host is read; a redirect is refused. An installed version that was kept with its
> manifest is read from that copy, with no request. What is read at a release commit is kept and not
> asked for again; a manifest the host does not have is not asked for again for 10 minutes
> ([Spec 41](41_EXTENSION_INTERFACES.md) sections 15.5 and 15.6, CCR-41-29).

> **CCR-37-26: when each version was released, named by issue #1316 (FINAL-6702).** Each read of the
> catalog that the host answers is followed by one more HTTPS GET to `raw.githubusercontent.com`, for
> the `releases.json` of the default branch of the same repository, at most 1 000 000 bytes, 10 s. It
> happens at the moments the catalog is read and at no other: never at start-up or in the background,
> and not while a copy younger than 10 minutes is used. The request carries the path, vth's fixed
> User-Agent, the machine's IP address and the ETag of the copy. Nothing about the machine, the
> person, the installed plugins or what the person looks at is sent. No other host is read; a redirect
> is refused. Without the file the versions have no date, and nothing else changes
> ([Spec 41](41_EXTENSION_INTERFACES.md) sections 15.4 and 15.5, CCR-41-32).

> **CCR-37-29: the file of an execution profile, named by issue #1405 (FINAL-7610).** No new host. An install reads one
> file, `src/execution-profile.yaml`, from the repository of the catalog, or from the address the person typed, at the
> commit of the release, as an install of a market profile and of a dataset recipe does. When a person opens the page of
> a version that this machine has not stored, or runs `vth plugins entry` for it, one HTTPS GET to
> `raw.githubusercontent.com` reads that file under the limits, the headers and the ten minutes of CCR-37-25. An installed
> version is read from this machine, with no request. `vth exec profiles` sends nothing.

## 13. Trust and the money path

The live halves of the connectors (`connectors/venues/__init__.py` `KNOWN_HALVES`) and the external
execution algorithms come from these two packages, so installing one changes the code that places
orders and chooses child orders.

* **The manifest is a declaration** (CCR-37-3). `hosts`, `sends` and `credentials` are printed before
  pip runs so the person can review them; core's host check stops honest mistakes, not a package
  that opens a socket itself ([Spec 41](41_EXTENSION_INTERFACES.md) section 5.2). Install only from a
  repository you trust: `vth plugins install` prints this sentence.
* **Installing runs code.** The build can run the package's own code; the check and every later
  load run it too, with the person's rights, as `pip install` by hand does. That code can contact
  any host. vth does not limit it.
* **Trust is a commit-pinned source, with no signature.** It rests on the source the person typed,
  the commit shown before pip runs, and the two catalog names. Neither package publishes a release,
  so the signed path of D-98 is not open to them; when they publish signed releases, a release
  source is added through `services/release_trust.py`.
* **The staged check stops a package that does not load.** It does not stop one that loads and
  misbehaves. `lint_algo` ([Spec 35](35_EXECUTION_MODEL.md) section 12) is a review gate, not
  isolation.
* **A chat harness starts a program** (CCR-37-28). It names the program, and the core starts it with the
  person's rights, so the review says which program that is, which of its settings are read, which variables
  are set for it, and what it sends to whom ([Spec 41](41_EXTENSION_INTERFACES.md) section 5.4). The install of such
  a plugin installs no program and signs in nowhere. `lint_harness` is a review gate too, not isolation. No bot,
  no phone and no agent installs one, as with every package.
* **Secrets.** `VT_*` variables are kept from git, pip, the build and the check child (section
  7.2). The person's other environment variables are not.
* **Unpinned build backend.** `setuptools>=77` is resolved from the person's package index at build
  time, until the packages publish hash-pinned releases.
* **Strict rules.** A package built any other way, a repository with submodules, a commit with
  `filter=lfs` in any `.gitattributes`, a file that the person's own git attribute files mark
  `filter=lfs` (at the commit or on the default branch, which pip checks out first), a URL that
  redirects (including a renamed repository) and a URL that git settings rewrite are refused; the
  person types the final URL or fixes the repository. Git LFS only on the default branch, with a
  chosen commit that has none, is not refused: pip's checkouts read the commit's attributes
  (section 7.2), git-lfs is never started and no Git LFS file is downloaded.
* **The person's own git programs** (a credential helper, a hook, a filter other than Git LFS) run
  as in any git command, and a repository can name such a filter.
* **Outside vth.** A pip run outside vth takes no lock. `vth plugins list` reports what a new
  process sees.
* **Folder sources.** A folder edited between the stage and the install can build different code
  with the same version. Do not edit the folder during an install.
* **Ctrl-C** during the install step leaves what pip leaves. `vth plugins list` shows the state;
  run the change again.
* **Cost of `list`.** It starts one Python process when a catalog package is installed. The page
  fetches on load and on Refresh only, with no polling.

## 14. Tests

The code package that builds `vth plugins` adds these tests. Nothing in them reaches the network.

**Unit tests** (`tests/python/test_plugin_manager.py`, with `_run` and `_distribution` patched and
`HOME` in `tmp_path`):

* The catalog has two rows; `group` equals both `ENTRY_POINT_GROUP` constants; `find` refuses any
  other name.
* The URL, commit and folder rules, accepted and refused: `http://`, `ssh://`, `git@host:o/r`,
  `https://u:p@h/o/r`, `?x`, `#x`, a space, `;`, `/../`, no path, a wrong or normalized
  `[project].name`.
* The exact argv, timeouts and environment of every git, pip and child call: `-P` on the child;
  `cwd` a new empty folder; the stage first on `PYTHONPATH` only for the staged check; no `VT_*`
  variable and `GIT_TERMINAL_PROMPT=0`.
* `ls-remote` output is parsed; exit codes 2 and 128 give a `DataError` with git's line. The notice
  comes before the first pip call.
* The stage rule: an extra `vector_trading/`, `bin/`, two dist-infos or no dist-info gives
  `check_failed`, and install is never called. A staged check that is `broken` gives
  `check_failed`; a version or commit mismatch at verify gives a `DataError`.
* Every `unchanged` case and every update rule of section 4.
* `direct_url.json`: `vcs_info`, `dir_info` (editable or not), `archive_info` and a missing file;
  user and password removed.
* The lock: held by a `FileLock` in the test, a change is refused; it is released after a success
  and after an error.
* Frozen: changes are refused; `list` gives `changes: "none"`, every item `not_installed`, and no
  `_run` call. `_changes` for POSIX and `nt`; `cli` with and without `vth` next to
  `sys.executable`.
* The child report: the last line is JSON; garbage, no report or `TimeoutExpired` gives `broken`;
  `list` starts no child when nothing is installed.
* `_child_env` drops `VT_*`, `GIT_ALLOW_PROTOCOL`, `GIT_PROTOCOL_FROM_USER`,
  `GIT_CONFIG_PARAMETERS`, `GIT_CONFIG_COUNT`, `GIT_CONFIG_KEY_0`, `GIT_CONFIG_VALUE_0`, a
  caller's `GIT_ATTR_SOURCE` and every repository-location variable this host's
  `git rev-parse --local-env-vars` prints; sets the seven settings, `GIT_ATTR_SOURCE` and
  `GIT_TERMINAL_PROMPT=0`; keeps `HOME`, `HTTPS_PROXY`, `PIP_INDEX_URL`, `GIT_CONFIG_GLOBAL` and
  `GIT_SSL_CAINFO`. Every git and pip call gets it; pip's stage and install of a URL get
  `GIT_ATTR_SOURCE=<commit>`, every other call the empty tree. The requirement ends in `^0`.
* Git version: `2.42.9` and `2.39.3 (Apple Git-145)` are refused; `2.43.0`,
  `2.50.1 (Apple Git-155)` and `3.0.0` pass. A
  `--get-url` answer that differs from the URL is refused before any other git call.
* Inspect: a `160000` entry or a root `.gitmodules` (in any letter case) is refused, and pip is
  never called. A commit `cat-file -e` does not find is refused, with no `fetch` call.
  `pyproject.toml` as a link, a folder or a submodule, a second spelling, `SETUP.PY`, `Setup.cfg`
  and Unicode look-alikes are refused, for a URL and a folder; an executable `pyproject.toml`
  passes. An `ident`, `working-tree-encoding` or `filter` attribute on `pyproject.toml` and a
  `filter=lfs` in a `.gitattributes` are refused before `pyproject.toml` is read or pip is called.
* Build rule: `setuptools>=77` and `setuptools >= 80, < 90` pass; a second requirement,
  `setuptools` with no bound, `setuptools>=61`, `setuptools[core]>=77`, a marker,
  `x @ https://...`, `hatchling.build`, `backend-path`, `setup.py`, `setup.cfg` and a missing
  `[build-system]` are refused, with pip never called.
* Message mapping: `returned error: 301` gives the redirect message; `smudge filter lfs failed`
  gives the LFS message.

**Functional tests, real child** (same file): installed-looking trees in `tmp_path`, laid out as
`pip --target` does, and the real `python -P -m vector_trading.services.plugin_manager --check`
with the tree on `PYTHONPATH`: connectors `ok` with `provides == ["pkgfixture:LIVE"]`; contract
revision 99 (`declares contract_revision 99, but this core implements 2`); a second binance SANDBOX
half (the error names the package and the class); an import error; no entry point; execution `ok`
and `broken` (an `ExecutionPluginError`).

**Functional tests, real git** (same file, no network): `file://` repositories in `tmp_path`,
`GIT_PROTOCOL` set to `"file"`, `HOME` in `tmp_path`.

* Submodules: the temp global config sets `protocol.file.allow=always`. Without `_child_env` (the
  control) `git submodule update --init --recursive` fills the submodule folder; under
  `_child_env` the clone works, the submodule update fails with `transport 'file' not allowed` and
  the folder stays empty; the same holds with `GIT_ALLOW_PROTOCOL=file` and
  `GIT_CONFIG_PARAMETERS` in the caller's environment.
* LFS: a file marked `filter=lfs` and a fake `filter.lfs.smudge` in the temp global config that
  writes a marker file (committed before the filter is configured). Under `_child_env` the clone
  fails with `smudge filter lfs failed` and no marker exists; without it the marker exists.
* `_inspect` refuses the submodule repository and accepts a contrib-shaped one.
* Attributes: `ident`, a `filter`, an `[attr]` macro and the person's `core.attributesFile` on
  `pyproject.toml` are refused; `*.txt ident` with `pyproject.toml text eol=crlf` passes.
* A caller's `GIT_DIR` is not used (the control, which keeps it, reads the other repository), and
  a server's bundle URI is not fetched (the control fetches it).

**Functional tests, real pip** (same file, no network): a dumb git server over https on
127.0.0.1 with a throwaway certificate (`GIT_SSL_CAINFO`), a local package index serving the
setuptools wheel that the dev dependency `virtualenv` ships (the tests fail, never skip, when it
is missing), and a throwaway venv and `HOME`. Each attack has a control that shows it without
the rule.

* Install, list, update, `unchanged` and remove of a commit on a side branch; `direct_url.json`
  records that commit.
* A symlinked `pyproject.toml` is refused before pip; a branch or a tag named like the commit
  does not change what pip builds; the default branch's attributes do not reach the build.
* CRLF line ends on checkout install the values vth judged; the person's own filter for another
  file runs.

**CLI functional tests** (`tests/cli/test_plugins.py`): in-process CLI with
`runner._leads_terminal` patched true and `sys.argv` set to the typed argv, and a fake `_run` that
answers the git and pip calls from a fixture tree and passes child calls to the real
`subprocess.run`.

* Install from `--url` gives `changed`, `after.commit`, `restart_required: true` and the notice
  before pip; `plugins list --json` then shows `ok` and `provides`.
* Update with the same commit gives `unchanged`, with no clone and no pip call.
* Remove gives `changed` with `after: null`; `list` then shows `not_installed`.
* A broken staged build exits 1 with `check_failed`; the site folder is untouched and install is
  never called.
* Refusals with `_run` never called: a program (`_leads_terminal` false), `VT_BOT_ID` set, the name
  not in `sys.argv`, frozen mode, a held lock.
* A real terminal (a pty shell with job control): `vth plugins install vector-trading-nope --path
  /nonexistent` gives `unknown plugin package`; the same argv started by a program gives the
  terminal message.
* Bots: `guard.enforce` refuses `plugins install` for the Father and for a worker bot, and allows
  `plugins list` for the Father. Phone: `REFUSED` holds all four commands and `MOBILE` none.
  Desktop: `allowlist.json` has `plugins list` and none of the three changes.
* Startup: importing `vector_trading.cli.main` in a new process leaves
  `vector_trading.services.plugin_manager` out of `sys.modules`.

**Gateway tests** (`tests/api/test_plugins_gateway.py`): each change argv sent to
`POST /api/v1/cli` gives `ok: false`, `USAGE` and `'plugins install' is not available through the
gateway.` (or that change's name), with `_run` never called; `/api/v1/cli/stream` ends with an
`error` event carrying the same message; `plugins list` returns `vt.plugins.list.v1`.

**`COMMANDS` rows** (`tests/cli/test_json_contract.py`): `"plugins list": ((), None)`,
`"plugins install": (("vector-trading-exec", "--path", "nope"), None)`,
`"plugins update": (("vector-trading-exec",), None)`,
`"plugins remove": (("vector-trading-exec",), None)`. The changes refuse before any process
starts; `list` starts none while nothing is installed.

**Migrate** (CCR-37-17, `tests/python/test_plugin_migrate.py`, and the row `"plugins migrate":
((), None)`): the profile and dataset records and a v1 `pins.json` are moved; a second run is
`unchanged` and changes no byte; a new machine has nothing to move; a former record whose name the
new folder holds with other bytes is `kept`; a v1 pin is read before and after; `vth plugins list`
shows the same ids under the new kinds; the text output; the command is terminal only.

**Checklist**

- [ ] `vth plugins list` returns `vt.plugins.list.v1` on the terminal, the gateway and the desktop
      app, and starts no process while nothing is installed.
- [ ] The three changes run only on a person's own terminal; the gateway, the desktop app, bots and
      the phone are refused with the messages of sections 5 and 10.
- [ ] Every git and pip process gets `_child_env`; submodules, Git LFS files, redirects, other
      protocols and rewritten URLs are refused before they connect.
- [ ] The build rule and the submodule rule are checked before pip runs.
- [ ] A build is staged and checked in a new process before the environment changes; a failed
      check leaves the environment as it was.
- [ ] A `changed` result says to restart.

## 15. JS plugins (CCR-37-8)

> Added by CCR-37-8 ([Spec 41](41_EXTENSION_INTERFACES.md) sections 8 and 11). Built (COM-04, PLG-02,
> PLG-03).
> CCR-37-12 changes the store layout and adds the commands marked below: the version folder is the
> manifest's version, `current.json` names the active one, and `js-install` can take a plugin from
> a source by name and version ([Spec 41](41_EXTENSION_INTERFACES.md) sections 8.2 and 15).

A JS plugin is a folder of static files, installed beside the Python packages and shown as a tab in
the app. [Spec 41](41_EXTENSION_INTERFACES.md) section 8 fixes its manifest, the sandbox and the
host API; this section fixes the commands and how they differ from the Python install. The sandbox
is built: an opaque-origin frame whose scripts run only by hash, each after a guard that removes
WebRTC, on an app page that lets the frame navigate nowhere (section 8.6 of that spec, PLG-38),
with DNS prefetch off in the frame's document (PLG-44). The frame can still make the browser
resolve a host name it chooses (a preconnect hint in Chromium and Firefox, a refused navigation in
Chromium), which no page policy stops, so local and account data go to iframe plugins of the
official owner only. CCR-41-12 adds the **worker runtime**: a plugin whose manifest says
`runtime` `worker` (host API 4, one `.js` entry of at most 1 MB) runs in a Web Worker of the host
page with no document, so it has none of those paths, and sends the host a view to draw
([Spec 41](41_EXTENSION_INTERFACES.md) section 8.8). A worker plugin of any owner may hold
`system.read` and `usage.read`; `broker.read` stays with the official owner, for workers too,
until one release after the worker runtime ships (owner decision of 2026-12-16). The gate reads the
manifest of the installed version that `current.json` names, never the request.

```text
vth plugins js-install <name> (--url <URL> --folder <name> [--commit <SHA>] [--dry-run] | --path <DIR>)
vth plugins js-remove <name>
vth plugins js-list
vth plugins js-install <name> [--version <X.Y.Z|latest>] [--allow-yanked]        # CCR-37-12, from the default repository
vth plugins js-update <name> [--to <X.Y.Z>] [--accept-changes] | --all            # CCR-37-12
vth plugins js-pin <name> [<version>] | js-unpin <name> | js-use <name> <version> | js-prune <name>
vth plugins js-versions <name> | js-outdated                                      # read-only
vth plugins source list                                                           # read-only
```

* **Same guard.** `js-install` with `--url` or `--path`, and `js-remove`, run only when a person
  types them on their own terminal (section 5): `gateway=False`, denied to the Father and to
  worker bots, refused on the phone, refused on Windows, and not started by the desktop app or
  the web page. CCR-37-10 adds the one-click route for the default repository: a plugin installed,
  updated, used, pinned or removed by name and version through
  [Spec 41](41_EXTENSION_INTERFACES.md) section 16, with its guard. `js-list`, `js-versions`,
  `js-outdated` and `source list` run everywhere and are read-only. Section 10's terminal
  message names `js-install` or `js-remove`.
* **Same source rules.** `--url`, `--commit` and `--path` follow section 4; `--folder` is the
  plugin's folder at the repository root (`^[a-z0-9][a-z0-9-]*$`; CCR-37-14: `plugins/<owner>/<name>`
  for a plugin of the default repository, the manifest's `name` is still the last segment), not `data/`, `execution/` or
  `broker/`. The git settings of section 7.3 and the environment rule of 7.2 apply to every git
  call, and a repository with a submodule or a `filter=lfs` is refused as in section 6 step 3.
* **No pip, no build, no stage.** The inspect step reads the file list under the folder: it refuses a
  symbolic link, a submodule, a file whose extension is not one of `.html .js .css .json .svg .png
  .woff2 .txt`, more than 5 MB in total, and a missing or invalid `vth-plugin.json`
  (Spec 41 section 8.1) whose `name` is not the folder name. The manifest's `runtime`, `host_api`
  and entry must agree (CCR-41-12: `iframe` with an `.html` entry and host API 1 to 3, `worker`
  with a `.js` entry and host API 4), at install and whenever the folder is read; a catalog line's
  `runtime` must equal the manifest's (Spec 41 section 15.2). Then the notice
  `<name>: <url> at <commit>` and the manifest (`title`, `version`, `permissions`, `connect`,
  `sends`) is printed, still before anything is copied.
* **Install.** The files are written to `~/.vector-trading/plugins-js/<name>/<commit>/`
  (`folder` in place of the commit for `--path`) in a temporary sibling folder that is renamed into
  place, under the lock of section 6 step 1, and the previous version's folder is removed after the
  rename. No plugin code runs on the host at any step. **CCR-37-12:** the folder is
  `<name>/<version>/` with the manifest's version, the previous version's folder is **kept** (so
  `js-use` can roll back; `js-prune` removes the old ones), `current.json` names the active
  version, and `js-update` never runs by itself and needs `--accept-changes` when a version adds
  a permission or a `connect` origin ([Spec 41](41_EXTENSION_INTERFACES.md) section 8.2).
* **Outbound data.** An install from a typed URL contacts only the host of that URL, as section
  12 (1) describes for `--url`; one from a default repository contacts the host of that
  repository (the proposed sentence of section 12). It runs no pip, so (2) does not apply, and a
  JS plugin's code runs only inside the browser sandbox, not on the host, so (3) does not apply to
  the install.
* **Result.** `vt.plugins.js.change.v1` and `vt.plugins.js.list.v1` of
  [Spec 41](41_EXTENSION_INTERFACES.md) section 9.3 and 9.4, and the documents of its sections 9.5
  to 9.7. A JS change needs no restart. Exit code 2 is `js-update` that needs `--accept-changes`.

## 16. The starter plugins, the ones a home misses, and the ones a program includes (CCR-37-24)

Connectors, data sources, market profiles and algorithms are plugins. A person who misses one is told
its name and the one command that installs it. **Nothing is installed without a person's yes**: not at
the start of a program, not in the background, not on an upgrade, not by a bot or a schedule.

### 16.1 The list

`vector_trading/services/plugin_starter.json` (`vt.plugins.starter.v1`) is the one list of the core.
Each row of `items` has:

| Field | Meaning |
|---|---|
| `plugin` | the catalog id, `<owner>/<name>` |
| `kind` | `connector`, `dataset`, `profile`, `execution`, `harness` or `execution-profile` |
| `provides` | the ids it serves; no two rows of a kind serve the same id |
| `group` | `crypto`, `vietnam`, `global`, `execution`, `chat`, or null for a plugin of no group |
| `programs` | a `harness` only: the names its program has on a computer |
| `line` | one sentence for a person |

The list names **no host and no address**: those are read from the plugin's own manifest and shown
before the yes. The connector rows name the packages of the ordering table of
[Spec 33](33_LIVE_CONNECTORS.md) section 14.11, and the dataset rows those of the sources that left the
core ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 3); a test compares both. A plugin the
catalog does not list yet is shown as "not in the catalog yet" and skipped; it is not an error.

**The group `execution`** has the algorithms and, since CCR-37-29, three execution profiles: `equitysi/futures-even`,
`equitysi/thin-market` and `equitysi/crypto-around-the-clock`. An execution profile here is offered, never chosen: no
account and no strategy follows one because it is installed.

**The group `chat` (CCR-37-28)** has the nine chat harnesses: `equitysi/claude-code`, `equitysi/codex` and
`equitysi/antigravity`, and `kimnt93/devin`, `grok`, `oh-my-pi`, `opencode`, `pi` and `qwen-code`. It offers those
**whose program is found on this computer**, and the three of `equitysi` when none is found. A program is
looked for by its name in the folders of [Spec 29](29_CHAT_HARNESSES.md) section 4; none is started for this. The
rows also say whose name a harness is (Spec 29 section 10.5), and their order is the order in which vth looks for
the harness of a turn that names none (Spec 29 section 3.2). The core has no harness of its own (CCR-37-30), so
without one of these a chat answers `No chat harness is installed. Run: vth plugins install --starter chat`, and a
bot, a schedule or an old chat that names one of the nine fails with the message of section 16.2 until its
plugin is installed.

### 16.2 The one message

Where an id is refused because nothing here serves it, and a row of the list does, the text is one
sentence, on the command line, in the API and for a bot:

```text
The connector 'dnse-sandbox' is in the plugin 'equitysi/dnse-sandbox'. Run: vth plugins install equitysi/dnse-sandbox
```

The word is `connector`, `data source`, `market profile`, `algorithm`, `execution profile` or, for a chat harness, `harness`. The error keeps its code and its
exit code and gains `details.plugin`. A plugin the catalog copy on this machine does not list ends the
sentence with "which is not in the catalog yet." and names no command. An id no row serves keeps the
message it had. A missing plugin is refused, never replaced by another connector, source, profile or
algorithm. A bot or a schedule that needs one fails with this message and sends nothing.

### 16.3 What a home misses

`plugin_needs.needs` reads one home and nothing else:

| Read | Gives |
|---|---|
| the accounts | their connectors, each with its environment; never a credential |
| the datasets, the follow list, the download commands of the schedules | their data sources |
| the alphas, the strategies, `extends` of a person's own profiles | their market profiles |
| the commands of the schedules | their algorithms, profiles, connectors and sources |
| the bots, the schedules, the chats and the saved chat default (CCR-37-28) | their chat harnesses. The settings of a harness alone do not count: they stay when its plugin goes, and nothing runs because of them. Chats have no archive, so every chat counts |

An id counts as missing only when nothing here serves it. It is printed with the places that use it. An
id no row of the list serves is printed too, under `unknown`, and a place that could not be read under
`unread`.

### 16.4 `vth plugins install --starter [group]` and `--missing`

`--starter` takes one group, or all five, `chat` by the rule of section 16.1; `--missing` takes what section 16.3 finds. Both show every
plugin with its version, its hosts, what it sends and the credentials it asks for, ask **once**, then
install one after the other through the install of one plugin (section 6), at the version and the catalog
line that were shown. The manifests are read at most six plugins at a time (CCR-37-27); the rows keep the
order of the list, and the reads, their time limits and their tries are those of one plugin. `--yes` skips the question, `--dry-run` shows the list and installs nothing. An
installed plugin is left as it is. For a chat harness the sentences of [Spec 41](41_EXTENSION_INTERFACES.md) section
5.4 stand before the question, and in a dry run. Each plugin has its own result: one failure stops no other, and the
command then exits with 1. After a no, nothing is installed and nothing more is sent.

`vt.plugins.install.set.v1` is `{set, group, dry_run, items, unknown, unread, restart_required}` with
`set` `starter` or `missing`. An item is `{plugin, kind, group, line, provides, used_by, status, version,
commit, hosts, sends, credentials, error, restart_required}`. `status` is `ready` (a dry run), `changed`,
`unchanged`, `installed` (it was there), `built_in`, `not_in_catalog` or `failed`.

### 16.5 Where it is offered

* `vth examples setup` names the plugins its accounts need and, since CCR-37-30, those of the group `chat`
  (section 16.1), as far as this machine lacks them, asks **once** for all and installs them. After a no, after a failure and for a caller that is no person's terminal it goes on: the step of
  that account is `skipped` with the reason, and a setup with such a step is not complete.
* `vth doctor` has the check `plugins`: the missing plugins, each with one place that uses it, and
  `vth plugins install --missing`. It is a warning, so the exit code does not change.
* The Connectors page has an Install button on a connector whose plugin is missing (`missing` of
  `vt.connectors.venues.v1`) and shows "Read only" for one without the right to order (`reads_only`). The
  Plugins page has one button for a starter group, whose plugins open one after the other. Both use the
  review of [Spec 41](41_EXTENSION_INTERFACES.md) section 16: one yes for each plugin.

* `vth update install` ends, when it installed something, with the line `After the restart, vth doctor names the
  plugins that this home misses.` (CCR-37-30).

An existing home keeps its accounts, credentials, caps, bots, schedules and chats. An upgrade installs nothing.

**The first run of a new home** is three commands: `vth plugins install --starter chat`, `vth examples setup` and
`vth serve`. A home without the first one works, and its chat says what to run (section 16.1).

### 16.6 The plugins that come with a program

The Docker image and the desktop app include plugins at fixed commits.

* **The rows.** `scripts/bundled_plugins.json` is a list of `{id, version, commit}`: Python packages, a chat
  harness too, and market profiles. The list may be empty; then no catalog is read. It has every plugin that an id of the
  core moved to, the nine harnesses of the group `chat` included, because the desktop app cannot install a package.
  No program of a harness is in the image or the app.
* **The build.** `scripts/bundle_plugins.py OUT` runs on the build machine. Every row is looked up before
  the first is installed: a commit the catalog does not list for that version stops the build, and `OUT` is
  not written. A package is installed through section 6, with all its checks, and its files are copied; a
  profile is read at its commit and checked by the core's loader. A bundle with
  `equitysi/dnse-sandbox` must also be able to order: a BUY of 100 shares reaches the stand-in of DNSE that
  the package carries, and one of 150 is refused; else the build stops. The build contacts the hosts of
  section 12 and no other. The running program sends nothing for a bundled plugin.
* **The bundle record** `vector_trading/bundled_plugins.json` is the list of
  [Spec 33](33_LIVE_CONNECTORS.md) section 14.11: `package`, `version`, `commit` and `files` (`name`,
  `sha256`). A package is named by its distribution name and lists every file its `RECORD` hashes; a
  profile is named by its id and lists its one file under `vector_trading/bundled_profiles/`. The core as
  a wheel ships an empty record.
* **The desktop program is one signed file.** There is no single file on the disk to compare before it
  runs, so the record, which is part of the same signed file, is the proof of where a bundled package came
  from. The build puts the files of a bundled package into the program as plain files, not into its archive
  of byte code: when the program unpacks itself they are compared with their hashes, by the same checks as
  every other install. A bundled connector orders only by the rules of Spec 33 section 14.11.
* **A market profile is a file of the home.** At the first start (`docker/entrypoint.sh`, and the start of
  the desktop program) a bundled profile is copied into the home the run names. A home that has its
  database was used before and gets nothing. An id that a profile of the home has is left as it is.
* **`included`** in `vth plugins list` comes from the bundle record, not from the starter list. Installing
  another Python package in the desktop app stays refused (section 10).

### 16.7 Outbound data

Nothing new. Reading six plugins at a time (CCR-37-27) makes the same reads of the same hosts as reading
one after the other. `--starter`, `--missing` and `vth examples setup` read the catalog, and the manifest and the
files of each plugin at its release, as section 12 says for the install of one plugin. Nothing about the
home, its accounts or what it misses is sent. The message of section 16.2, `vth doctor` and
`vth plugins list` read the catalog copy on this machine only.
