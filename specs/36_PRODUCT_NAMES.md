# Spec 36: Product Names

| | |
|---|---|
| **Status** | Ready |
| **Owner lane** | FND |
| **Code** | `vector_trading/product.py` (the names in code), `scripts/check_names.py` (the names check), `scripts/names_allowlist.tsv` (its allowlist) |
| **Decision** | [D-88](24_DECISIONS_AND_OPEN_QUESTIONS.md), [D-93](24_DECISIONS_AND_OPEN_QUESTIONS.md) (the public repositories), [D-100](24_DECISIONS_AND_OPEN_QUESTIONS.md) (their constants) |
| **Related** | [13 CLI](13_CLI.md), [25 Rust implementation and Python alpha host](25_RUST_CORE_AND_PYTHON_BINDING.md), [28 The CLI as the core interface](28_CLI_CORE_AND_CLIENTS.md) |

---

## 1. Purpose

The product is **Vector Trading Harness** and its command is **`vth`**. This spec lists every
product, command and repository name that changes, every name that stays and why, and the rules of
the check that finds an old name. A change that renames something follows this list; a name that is
in neither table is a contract change request ([Spec 21](21_TEAM_WORKFLOW.md) section 6).

This spec is the contract of the rename, and the code does not carry it out yet: `pyproject.toml`
installs only `pbt`, and the code and its hints still use the old names. Where the text below says
what a renamed program or the updater does, it says what each rename change is to build. Section 6
tracks what is done.

The old command `pbt` keeps working as an alias until release **0.3.0**. Release 0.3.0 removes the
alias, the other old names marked "until 0.3.0" in section 3, and the old release prefix. The old
release prefix is the download path of the old repository's releases,
`/EquitySI/vector-trading/releases/download/`, which an updater that checks the development
repository trusts until then. A published build never trusts it (section 3.2).

## 2. The names in code

`vector_trading/product.py` holds the names as constants. It imports nothing but `typing`, so
reading it adds nothing to what importing `vector_trading` already loads, `_core` among it.

| Constant | Value | Meaning |
|---|---|---|
| `PRODUCT` | `"Vector Trading Harness"` | The product name people read |
| `PROG` | `"vth"` | The command |
| `LEGACY_PROG` | `"pbt"` | The old command, an alias until `ALIAS_UNTIL` |
| `TUI_PROG` | `"vth-tui"` | The terminal UI program |
| `LEGACY_TUI_PROG` | `"pbt-tui"` | The old terminal UI program name |
| `ALIAS_UNTIL` | `"0.3.0"` | The release that removes the old names |
| `REPOSITORY` | `"EquitySI/vth"` | The development repository |
| `LEGACY_REPOSITORIES` | `("EquitySI/vector-trading",)` | Old names of the development repository |
| `PUBLIC_REPOSITORY` | `"EquitySI/vth-oss"` | The public copy of the core: update checks and the user agent name it (section 3.2) |
| `PUBLIC_EXEC_CONTRIB_REPOSITORY` | `"EquitySI/vth-exec-contrib-oss"` | The public copy of `EquitySI/vth-exec-contrib` |
| `PUBLIC_CONNECTOR_CONTRIB_REPOSITORY` | `"EquitySI/vth-connector-contrib-oss"` | The public copy of `EquitySI/vth-connector-contrib` |

The constants do not change without a contract change request. Help texts and hints write `vth`
as a literal: they are plain text that tests compare, and a literal is easier to read and to grep.

## 3. Names that change

### 3.1 The list

| Old | New | Compatibility | Until |
|---|---|---|---|
| VectorTrading, Polars Trading | Vector Trading Harness | none needed | - |
| command `pbt` | `vth` | `pbt` stays installed and prints one notice line on stderr, only when stderr is a terminal and the command has no `--json` or `--ndjson` | 0.3.0 |
| `pbt-tui` | `vth-tui` | the terminal UI looks for `vth` first, then `pbt` | 0.3.0 |
| terminal UI flag `--pbt`, variable `VT_PBT` | `--cli`, `VT_CLI` | `--pbt` and `VT_PBT` are still read | 0.3.0 |
| desktop sidecar `binaries/pbt`, setting and IPC field `pbt` | `binaries/vth`, field `cli` | the desktop looks for `vth`, then `pbt`; a saved `pbt` setting is read as `cli` | 0.3.0 |
| repository `EquitySI/vector-trading` | `EquitySI/vth` | GitHub redirects the old URL; the updater accepts release assets under both names (section 3.2) | 0.3.0 for the assets |
| repository `EquitySI/exec-contrib` | `EquitySI/vth-exec-contrib` | GitHub redirects the old URL | - |
| repository `EquitySI/connector-contrib` | `EquitySI/vth-connector-contrib` | GitHub redirects the old URL | - |
| public copy of `EquitySI/vth` | `EquitySI/vth-oss` | none: a new repository; the update checks and the user agent of a published build name it (section 3.2) | - |
| public copy of `EquitySI/vth-exec-contrib` | `EquitySI/vth-exec-contrib-oss` | none: a new repository | - |
| public copy of `EquitySI/vth-connector-contrib` | `EquitySI/vth-connector-contrib-oss` | none: a new repository | - |
| API title `VectorTrading API` | `Vector Trading Harness API` | none | - |
| data-source user agent `vector-trading/0.1 (...)` | `vth/<version> (research; +https://github.com/EquitySI/vth-oss)` (section 3.2) | none | - |
| compose image and container `vector-trading` | `vth` | `docker compose up -d` replaces the container | - |
| release files `pbt-tui-*`, release notes `VectorTrading <tag>` | `vth-tui-*`, `Vector Trading Harness <tag>` | none: no release exists yet (`gh release list` is empty) | - |

Never create a repository under an old name: that ends GitHub's redirect.

### 3.2 Public copies

Each development repository has a public copy, listed in the table above beside it:
`EquitySI/vth-oss` for the core, `EquitySI/vth-exec-contrib-oss` and
`EquitySI/vth-connector-contrib-oss` for the contrib repositories. A published build is one
installed from a release of the public core.

| Item | Rule |
|---|---|
| Update checks | Every update check of a published build asks `EquitySI/vth-oss`: the CLI and server updater (`https://api.github.com/repos/EquitySI/vth-oss/releases`), the desktop updater (`https://github.com/EquitySI/vth-oss/releases/latest/download/latest.json`) and the mobile app's update check. A download must start at `https://github.com/EquitySI/vth-oss/releases/download/`, or be a redirect from it to GitHub's release CDN. |
| Old release assets | The repository row's rule, release assets under both names until 0.3.0, reaches only an updater that checks the development repository. A published build accepts no asset under `EquitySI/vector-trading` or `EquitySI/vth`: no release exists under any name yet (`gh release list` is empty), so no published build holds an asset URL under an old name. |
| User agent | Every request to a data source sends `vth/<version> (research; +https://github.com/EquitySI/vth-oss)`. |
| Names in code | Section 2 lists the public names ([D-100](24_DECISIONS_AND_OPEN_QUESTIONS.md)). `vector_trading/services/updater.py` and `vector_trading/services/sources/base.py` import `PUBLIC_REPOSITORY`; the user agent takes its version from `vector_trading.version`. The desktop (`apps/desktop/src-tauri/tauri.conf.json`) and the mobile app (`apps/mobile/src/features/settings/updateControl.ts`) write the name as a literal, and `tests/python/test_product.py` checks that both equal `PUBLIC_REPOSITORY`. |

The pattern for the old core name ends with `(?![\w-])`, so a longer repository name that starts
with `EquitySI/vector-trading` does not match it (section 5.1). None of the public names matches a
pattern of section 5.1.

## 4. Names that stay

| Name | Reason |
|---|---|
| Python distribution `vector-trading`, import package `vector_trading`, extension `vector_trading._core` | Renaming them breaks every install, every import and both contrib packages; it needs a shim package and a migration of both contrib repositories first |
| Rust crates `vt-core`, `vt-frame`, `vt-io`, `vt-py` | Internal; no user types them |
| Error classes such as `VectorTradingError` | Public API ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 9); a rename breaks user code |
| Every `VT_*` variable except `VT_PBT`, `VT_CORE_PATH` included | Scripts, services and settings already set them |
| `vt.sqlite`, the `.vt/` folders, `~/.vector-trading/` | Existing homes and their data stay readable |
| JSON schema ids `vt.*.v1` | Clients parse them; a change needs `v2` ([Spec 13](13_CLI.md) section 5) |
| Entry point groups `vector_trading.connectors`, `vector_trading.execution` and, from CCR-36-1, `vector_trading.sources` | Installed plugins register under them |
| Contrib distributions `vector-trading-connectors`, `vector-trading-exec`; packages `vector_trading_connectors`, `vector_trading_exec` | Installed plugins and their imports |
| Community packages (CCR-36-1, [Spec 41](41_EXTENSION_INTERFACES.md) section 5.3): distributions `vth-data-<name>`, `vth-exec-<name>`, `vth-broker-<name>`; packages `vth_data_<name>`, `vth_exec_<name>`, `vth_broker_<name>` | One prefix per kind. The two contrib packages above keep their own names |
| The import namespace `vth` (CCR-36-2, [Spec 41](41_EXTENSION_INTERFACES.md) section 5.3) | `vth` is reserved as an **implicit namespace package** that community packages share: a package named `<owner>.<slug>` ships `vth/community_<owner_>/<slug_>/__init__.py` and **no** `__init__.py` in `vth/` or `vth/community_<owner_>/`, with each `-` of the id turned into `_` (`kimnt93.ppo` is imported as `vth.community_kimnt93.ppo`). The `community_` prefix keeps a login that starts with a digit importable. **Core never ships a top-level `vth`**: its one import package is `vector_trading`, and a test fails if a `vth` folder or a `vth/__init__.py` appears in core. The seven packages above CCR-36-2 (`vector-trading-connectors`, `vector-trading-exec` and the five `vth-data-<name>`) keep their distribution names, modules and versions (CCR-36-1 stays for them) and are owned by `vth` |
| The community repository and its catalog kinds (CCR-36-3, [Spec 41](41_EXTENSION_INTERFACES.md) sections 7 and 15) | There is **one community repository**, with one catalog, `index.json`, for every kind of entry. Its folders are the kinds: `plugins/` (JS), `profiles/`, `datasets/`, `data/`, `execution/` and `broker/` (packages). The catalog kinds are `js`, `source`, `execution`, `connector`, `profile` and `dataset`; `bot-template` is reserved. A second repository for JS plugins is not part of the design, and a repository name is data (`plugin_sources.default.json`), not a name in code. The package prefixes above are unchanged |
| Desktop identifier `com.vectortrading.desktop` | A new identifier is a new app: the installed app's settings and updates would be lost |
| The mobile name, slug, scheme `vtpair` and ids; the Android release asset name | Installed phone apps and their update check use them; they stay until the mobile ids are decided |
| The TLS certificate name `VectorTrading Remote` | Paired phones already trust the certificate |
| Tauri commands `pbt_run`, `pbt_stream`, `pbt_cancel` | Internal calls between the desktop shell and its UI; no person sees them |
| i18n keys | Keys are not shown; their texts change |
| The skill folder `skills/vector-trading` | Agents and setups install the skill from this path |
| The Traefik host name of the compose override | Routes already point at it; it changes only with the operator |
| The `LICENSE` holder `VectorTrading contributors` | The copyright line changes only with the owner |
| Specs 22, 23 and 24, `specs/acceptance/`, `docs/release-notes/` | History: they keep the names they were written with |

## 5. The names check

`scripts/check_names.py` finds old names in files. Each rename change proves its own files with
`--paths`; once every file is renamed, `make check` runs it on the whole repository.

### 5.1 Patterns

Case-sensitive regular expressions, searched in every line:

| Pattern | Finds |
|---|---|
| `\bpbt\b` | the old command |
| `\bVectorTrading\b` | the old product name |
| `Polars Trading` | the oldest product name |
| `\bvectortrading\b` | the old name in identifiers and asset names |
| `\bVT_PBT\b` | the old terminal UI variable |
| `EquitySI/vector-trading(?![\w-])` | the old core repository |
| `EquitySI/exec-contrib\b` | the old execution contrib repository |
| `EquitySI/connector-contrib\b` | the old connector contrib repository |

By design, `VectorTradingError`, `pbt_run`, the distribution `vector-trading` and the new
repository names do not match.

### 5.2 Allowed lines

A finding is allowed, and not reported, when one of these holds:

1. **Line marker.** The line contains `legacy name until 0.3.0` (an old name kept for the alias) or
   `kept name (Spec 36)` (a name of section 4), written as a comment on that line: `# ...` in
   Python, shell, YAML and TOML, `// ...` in Rust and TypeScript, `<!-- ... -->` in Markdown.
2. **Markdown block marker.** In a `.md` file, a line that is exactly `<!-- names: legacy -->`
   allows the fenced code block that follows it (blank lines may come between). The block runs to
   its closing fence, or to the end of the file. If the next line that is not blank does not open a
   fence, the marker allows nothing.
3. **Allowlist row.** A row of `scripts/names_allowlist.tsv` matches: `fnmatch` (case-sensitive)
   matches the file's path relative to the repository root and `re.search` matches the line. The
   rows are `path glob<TAB>line regex<TAB>reason`; a line that starts with `#` is a comment and a
   blank line is skipped. In a glob, `*` also matches `/`. The regex `.` allows every line of the
   matched files. Rows for files that do not exist yet are expected: later changes create those
   files. Without the allowlist file, no row allows anything.

The allowlist holds the history files of section 4, the check and its allowlist, this spec, the
migration guide, test files and fixtures, the alias constants of `vector_trading/product.py`, the
old bot texts kept byte for byte for the upgrade, and the kept names of `LICENSE`, the desktop
configuration and the mobile app configuration.

### 5.3 Command line

```text
python3 scripts/check_names.py [--paths PATH [PATH ...]]
```

| Item | Rule |
|---|---|
| Files | Without `--paths`: every file of `git ls-files --cached --others --exclude-standard`. With `--paths`: each file given, and each directory given listed the same way. Paths are relative to the current directory and must be inside the repository. |
| Skipped | A binary file (a NUL byte in its first 8 KiB), a symbolic link, `*.lock` and `package-lock.json` |
| Output | stdout: one line per finding, `path:line: pattern: text`, sorted by path, line number and the pattern's order in section 5.1. `text` is the line without surrounding white space. |
| Stale rows | Without `--paths`, each allowlist row that allowed no finding is printed on stderr as `stale allowlist row N`, where `N` is its line number in the file. It does not change the exit code. |
| Exit | 0 with no finding, 1 with any finding, 2 on a usage error (a bad option, `--paths` given twice, a missing path, a path outside the repository, no git repository) or a malformed allowlist row (not three non-empty tab-separated fields, or a regex that does not compile) |

The command line and the exit codes do not change without a contract change request.

## 6. Acceptance checklist

- [x] `vector_trading/product.py` holds the constants of section 2 and imports nothing but `typing`.
- [x] `scripts/check_names.py` finds each pattern of section 5.1, honours both line markers, the
  Markdown block marker and the allowlist, and exits as section 5.3 says.
- [x] Specs 00, 03, 13 and 25 pass `scripts/check_names.py --paths`.
- [ ] `vth` is installed and `pbt` is an alias with the notice of section 3.1.
- [ ] Every file of the repository passes the check, and `make check` runs it.
- [x] The update checks and the user agent of a published build name `EquitySI/vth-oss`
  (section 3.2).

## 7. Tasks

`VTH-01` (this spec, the names module and the check) to `VTH-14` (`make check` runs the check).
