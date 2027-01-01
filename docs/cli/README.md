# `vth` CLI Documentation

`vth` is the one command-line surface of Vector Trading Harness. A person at a terminal, a shell script, an AI
agent and the web UI all use the same commands. These documents contain everything needed to
**implement** the CLI from scratch, or to **drive** it from another program, without reading the
whole spec set.

Authority: [Spec 13](../../specs/13_CLI.md) (CLI) and [Spec 03](../../specs/03_DATA_MODEL_AND_CONTRACTS.md)
(names, types, errors, JSON conventions). If this directory disagrees with them, the specs win.

**Status.** The CLI is Python, in `vector_trading/cli/`, and
[Spec 28](../../specs/28_CLI_CORE_AND_CLIENTS.md) describes it: `main.py` installs the `Ctrl-C` and
`SIGTERM` handlers; `runner.py` registers the commands and prints their output, maps errors to codes
and exit codes, and handles cancellation; `render.py` formats the text output; `commands/` holds one
module per command group, with the shared options in `commands/common.py` and `ui`, `tui` and
`serve` in `commands/serve.py`; `schemas/` holds the JSON Schema files ([07](07_json_schemas.md)).
These documents were first written as the design of a Rust CLI. The CLI prints plain text by
default, not the Markdown that the command documents show (Spec 28 §2 replaces the Markdown default
of Spec 13); the JSON documents are the contract. `vth <command> --help` lists the options a command
has today.

## 1. How to read this directory

| If you want to... | Read |
|---|---|
| Understand what every command must do in common (flags, streams, envelope, exit codes, NDJSON, output rules) | [01_conventions.md](01_conventions.md) |
| Run, check or sweep an alpha | [02_run_commands.md](02_run_commands.md) (`backtest`, `check`, `optimize`) |
| Browse, export or delete stored runs | [03_runs.md](03_runs.md) |
| List, create or lint alphas; inspect or write market profiles | [04_alphas_profiles.md](04_alphas_profiles.md) |
| Inspect, validate, import, download and refresh data | [05_data.md](05_data.md) |
| `ta list`, `metrics list`, `version`, and the later `ui`, `signal`, `paper` | [06_misc_and_later.md](06_misc_and_later.md) |
| Slice one parent order and send it through the connector service | [13_exec.md](13_exec.md) |
| List, install, update or remove the plugin packages for connectors and execution | [14_plugins.md](14_plugins.md) |
| Read, check, save or remove an execution profile, the rules of how an order is worked | [16_exec_profiles.md](16_exec_profiles.md) |
| Let an alpha trade a demo account on every new bar: start, watch and stop a live session | [15_live_session.md](15_live_session.md) |
| Know the exact JSON fields and types of every document | [07_json_schemas.md](07_json_schemas.md) |
| Build the CLI: modules, function shapes, build order, tests, definition of done | [08_implementation_guide.md](08_implementation_guide.md) |
| Use the CLI as an agent: recipes, parsing, error handling | [09_agent_cookbook.md](09_agent_cookbook.md) |
| See where the specs contradict each other or leave a gap, and what these docs assumed | [10_open_points.md](10_open_points.md) |

**Implementing agents** read, in this order: `01`, the command document of your task, `07`, `08`,
then `10`. Before touching code also follow the reading order in the repository's `AGENTS.md`
(Specs 03, 19, 20, 21, then your task's spec). Edit only the files your task card owns.

## 2. Legend

Every rule in these documents carries one of two origins:

| Tag | Meaning |
|---|---|
| **[spec]** (or no tag) | Stated in a spec. Section references point to it. |
| **[proposed]** | The specs leave this open. The document states the simplest behaviour that fits the rest of the design so that an implementer is not blocked. Each one is listed in [10_open_points.md](10_open_points.md) and should be ratified in the specs before the CLI contract is frozen. |

All example **numbers** (metrics, run ids, timings, fingerprints) are illustrative. They show the
shape of an output, not expected performance.

## 3. Command tree

Milestones: M1 `backtest alphas profiles data(basic)`, M2 `check`, `data download/list/show/preview/refresh`,
`backtest --compare`, M3 `optimize runs`, M4 `ui`, M5 `signal paper`.

```
vth
├── backtest   (alias: simulate)    Run one backtest                              M1   -> 02
├── check                           Prefix test and lookback measurement          M2   -> 02
├── optimize                        Parameter sweep with train/test split         M3   -> 02
├── runs
│   ├── list                        List stored runs                              M3   -> 03
│   ├── show <id>                   One run and its ranked steps                  M3   -> 03
│   ├── export <id>                 Write an artifact to a file or stdout         M3   -> 03
│   └── delete <id>                 Remove a run                                  M3   -> 03
├── alphas
│   ├── list                        Registered alphas with parameters             M1   -> 04
│   ├── show <name>                 One alpha in detail                           M1   -> 04
│   ├── new <name>                  Create a strategy file from a template        M1   -> 04
│   └── lint <file>                 Import check without importing                M1   -> 04
├── profiles
│   ├── list                                                                      M1   -> 04
│   ├── show <id|file>                                                            M1   -> 04
│   ├── validate <file>                                                           M1   -> 04
│   ├── init                        Write a starter YAML                          M1   -> 04
│   └── calendar <id>               List trading days in a range                  M1   -> 04
├── data
│   ├── inspect <file>              Schema, rows, symbols, range, interval        M1   -> 05
│   ├── validate <file>             Full panel validation with a problem report   M1   -> 05
│   ├── import <file>               Add a CSV or Parquet file to the datasets     M1   -> 05
│   ├── sample                      Generate the synthetic sample panel           M1   -> 05
│   ├── download                    Download history from a data source           M2   -> 05
│   ├── list                        Datasets in data/ with metadata               M2   -> 05
│   ├── show <name>                 One dataset                                   M2   -> 05
│   ├── preview <name>              First rows of a dataset                       M2   -> 05
│   └── refresh <id>                Bring a downloaded dataset up to date         M2   -> 05
├── ta list                         Operator catalog with metadata                M2   -> 06
├── metrics list                    Metric names and descriptions                 M2   -> 06
├── version                                                                       M1   -> 06
├── ui                              Start the web UI                              M4   -> 06
├── signal                          Target weights and order intents, one shot    M5   -> 06
├── paper                           Paper trading: start, status, pause, resume, stop   M5 -> 06
├── live start, status, stop        A live session on a demo account              M6   -> 15
├── exec
│   ├── run                         Slice one parent order through the service   M6   -> 13
│   └── profiles
│       ├── list                    The execution profiles on this computer       M6   -> 16
│       ├── show <id>[@<version>]   Every rule of one, hard or aim                M6   -> 16
│       ├── check <file>            The same for a file; stores nothing           M6   -> 16
│       ├── save <file>             Store your own (terminal)                     M6   -> 16
│       ├── remove <id>[@<version>] Remove one version, or all (terminal)         M6   -> 16
│       └── use <account> [<id>|none] What an account follows; a pick (terminal) M6   -> 16
└── plugins
    ├── list                        Plugin packages, their source and status      M6   -> 14
    ├── install <name>              From an https git URL or a folder (terminal)  M6   -> 14
    ├── update <name>               From the same source (terminal)               M6   -> 14
    └── remove <name>               Uninstall (terminal)                          M6   -> 14
```

## 4. The four promises of the CLI

These hold for every command and are tested ([Spec 13](../../specs/13_CLI.md) §8):

1. **Nothing but the result on stdout.** Markdown by default, one JSON document with `--json`, JSON
   lines with `--ndjson`. Never colour codes. Progress, notices, warnings and errors go to stderr.
2. **Every command works without a background process.** It starts, does its work in-process and exits.
3. **The CLI adds no business logic.** A command parses arguments, calls one library function and
   renders the result. Missing logic is added to the library first.
4. **A stable contract.** Every JSON document carries a `schema` name such as `vt.backtest.v1`. Fields
   may be added within `v1`; removing, renaming or re-meaning a field needs `v2` and a contract change
   request.

## 5. Glossary (CLI-relevant)

| Term | Meaning |
|---|---|
| Panel | Long table of bars, one row per `(symbol, datetime)`; `datetime` is the **bar end** in UTC ([Spec 03](../../specs/03_DATA_MODEL_AND_CONTRACTS.md) §1) |
| Alpha | `def alpha(df, **params) -> Series` returning raw target weights |
| Profile | A **market profile**: venue rules (lot size, fees, sessions, short allowed) in YAML; built-in: `binance_spot` |
| Execution profile | One file that says how an order is worked: algorithm, timing, price, sizes, age of the data ([Spec 44](../../specs/44_EXECUTION_PROFILES.md)). Never called "profile" alone |
| Run | One stored result: a backtest, a comparison or an optimization, identified by a 16-hex id; a unique prefix of 4 or more characters is accepted |
| Step | One parameter combination inside a run (a backtest has exactly one, `idx = 0`) |
| Dataset | A Parquet panel in `data/` plus an optional `<name>.meta.json` sidecar |
| Envelope | The JSON wrapper `{"ok": ..., "schema": ..., "data"/"error": ...}` |
