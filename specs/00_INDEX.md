# Vector Trading Harness Specification Index

This directory is the complete plan for building Vector Trading Harness: what it is, how it is
structured, the exact contracts between its parts, the rules for writing code, and the list of tasks.

The command's name is `vth` ([Spec 36](36_PRODUCT_NAMES.md)).
The old name `pbt` still runs it as an alias. <!-- legacy name until 0.3.0 -->

If two documents disagree, the order of authority is:
[03 Data model and contracts](03_DATA_MODEL_AND_CONTRACTS.md) first, then
[25 Rust implementation and Python alpha host](25_RUST_CORE_AND_PYTHON_BINDING.md) for **where** something is
implemented (the feature specs keep authority over **what** it does), then the feature spec, then
everything else (README, code comments, the skill file).

---

## 1. Start here

| You are | Read in this order |
|---|---|
| **Project manager** | [01](01_OVERVIEW_AND_SCOPE.md) -> [22 Roadmap](22_ROADMAP_AND_MILESTONES.md) -> [23 Task board](23_TASK_BOARD.md) -> [21 Team workflow](21_TEAM_WORKFLOW.md) -> [24 Decisions and open questions](24_DECISIONS_AND_OPEN_QUESTIONS.md) |
| **Developer (human or AI)** | [01](01_OVERVIEW_AND_SCOPE.md) -> [02](02_ARCHITECTURE.md) -> [03](03_DATA_MODEL_AND_CONTRACTS.md) -> [25 Rust implementation and Python alpha host](25_RUST_CORE_AND_PYTHON_BINDING.md) -> [19 Coding rules](19_CODING_RULES.md) -> [20 Testing](20_TESTING_AND_QUALITY.md) -> the spec named on your task |
| **Reviewer / lane lead** | [21](21_TEAM_WORKFLOW.md) sections 3 and 8 -> your lane's spec -> [20](20_TESTING_AND_QUALITY.md) section 3 |
| **Strategy author** | [01](01_OVERVIEW_AND_SCOPE.md) -> [11 Alphas](11_ALPHA_REGISTRY_AND_PLAYBOOK.md) -> [04 Series API](04_SERIES_AND_DATAFRAME_API.md) -> [05 Operators](05_TA_OPERATOR_CATALOG.md) -> [06 Causality](06_CAUSALITY_AND_PARITY.md) section 5 |

## 2. Documents

### Product and structure

| # | Document | What it defines | Status | Milestone |
|---|---|---|---|---|
| 01 | [Overview and scope](01_OVERVIEW_AND_SCOPE.md) | Purpose, users, principles, in and out of scope, glossary | Ready | - |
| 02 | [Architecture](02_ARCHITECTURE.md) | Rust crates and module order, import rules, repository layout, data flow, extension points, dependencies, performance targets; DuckDB only for the SQL box, and the data settings, cache status and lock files | Ready | M0 |
| 03 | [Data model and contracts](03_DATA_MODEL_AND_CONTRACTS.md) | Panel schema, alpha contract, positions frame, domain types, account contract, public API names, errors, JSON conventions | Ready, frozen at end of M0 | M0 |
| 36 | [Product names](36_PRODUCT_NAMES.md) | The product, command and repository names that change and the ones that stay, the alias until 0.3.0, the names module and the names check with its allowlist | Ready | - |
| 28 | [The CLI as the core interface, and its clients](28_CLI_CORE_AND_CLIENTS.md) | `vth` is the only interface: text by default, `--json`, `--ndjson`; the gateway; the terminal UI, web UI and desktop app as clients; the full command inventory and checklist, with `data sql`, `data export`, `data cache`, `data list --all`, the long-lived worker and the strategy commands | Ready, living checklist | M3 to M5 |
| 27 | [Data sources, downloads and dataset tools](27_DATA_SOURCES_AND_DATASET_TOOLS.md) | Python download layer (DNSE and SSI for the Vietnam market, Binance, OKX, Bybit, Hyperliquid, DEX pools through GeckoTerminal, Yahoo, synthetic), panel names of a download, realtime feed, jobs with percent progress, Parquet + sidecar, dataset query, stats, filters and merge, Vietnam markets and profiles; one dataset format for every source and market, with the venue in every dataset's identity; the storage decision (Parquet and SQLite stay, DuckDB only for SQL, write locks across processes, export), a data cache with a memory budget, SQL over one dataset, one list of datasets downloaded or not, and one dataset per broker market and bar size holding the market's symbol list, with an alpha that picks its symbols by filtering over several markets | Ready | M3 |
| 26 | [Python API server and Vite UI](26_PYTHON_API_AND_VITE_UI.md) | FastAPI service layer in the same process as the Rust core, job and SSE model, error shape, endpoints, autocomplete and diagnostics for the alpha editor, Vite + React + TypeScript pages; the library and the pool, which a strategy's builder starts from | Ready (supersedes 16) | M3, M4 |
| 25 | [Rust implementation and Python alpha host](25_RUST_CORE_AND_PYTHON_BINDING.md) | The computation in Rust, Python for alpha code, custom functions and, for now, the application layer: crate layout and purity rules, the Python-visible API, the alpha host, `Series` in Rust, errors, concurrency, determinism, build and test rules; the dataset read, the data cache and write locks in the crates | Ready | M0 |

### Alpha authoring

| # | Document | What it defines | Status | Milestone |
|---|---|---|---|---|
| 04 | [Series and DataFrame API](04_SERIES_AND_DATAFRAME_API.md) | The pandas-like wrapper, per-symbol and per-datetime semantics, allowed and blocked methods, the guard | Ready | M1 |
| 05 | [TA operator catalog](05_TA_OPERATOR_CATALOG.md) | Operators in three tiers, naming, metadata, definitions, test rules | Ready (tiers 1, 2) | M1, M2 |
| 06 | [Causality and parity](06_CAUSALITY_AND_PARITY.md) | Prefix test, lookback measurement, backtest-live parity, `vth check` | Ready | M1, M2 |
| 11 | [Alpha registry and playbook](11_ALPHA_REGISTRY_AND_PLAYBOOK.md) | `@register_alpha`, discovery, import check, seven example alphas | Ready | M1, M2 |

### Markets, money and risk

| # | Document | What it defines | Status | Milestone |
|---|---|---|---|---|
| 07 | [Market profiles](07_MARKET_PROFILES.md) | Venue rules (quantity step, minimum order value, fees, short and leverage limits), trading calendar, the `binance_spot` profile, custom profiles; profile kinds (`spot`, `stock`, `future`) and several profiles in one book | Ready | M1 |
| 08 | [Simulated account and reconciler](08_SIMULATED_ACCOUNT_AND_RECONCILER.md) | The one simulated account, weights to orders, worked examples | Ready | M1, M2 |
| 09 | [Risk and weight pipeline](09_RISK_AND_WEIGHT_PIPELINE.md) | `RiskConfig`, pipeline steps, stops, re-entry rule, breakers, comparison variants; risk at the leg and the book level for a book | Ready | M1, M2 |

### Engine, research and tools

| # | Document | What it defines | Status | Milestone |
|---|---|---|---|---|
| 10 | [Backtest engine](10_BACKTEST_ENGINE.md) | Loop order, fill model, metrics, result object, golden scenarios; books of one or two legs on their own profiles, with per-leg and book results, and a strategy version as a leg | Ready | M1, M2 |
| 12 | [Optimization and snapshots](12_OPTIMIZATION_AND_SNAPSHOTS.md) | Grid syntax, train/test split, overfitting indicators, SQLite schema, store API; the strategy run kinds and tables (version 5) | Ready | M1, M3 |
| 13 | [CLI](13_CLI.md) | Command tree, plain text (default) and JSON output, exit codes, schemas, NDJSON events, progress and cancel | Ready | M1 to M3 |
| 40 | [Strategies](40_STRATEGIES.md) | Several alphas traded as one, with versions: the flow from the library to a saved strategy; the correlation filter (measure, windows, threshold, minimum shared days); the weight methods of version 1 and their limits; a walk-forward judged out of sample, a holdout and the overfit warnings; netting into one account's orders and results per member; books for other venues or profiles; what a version pins, the alpha source store, reproduce and refit; one version per account with paper and sandbox before live; the commands and schemas. Every number is a default, not validated | Ready; section 10 built, the rest described | Not on a milestone yet |
| 14 | [Data loading and ingestion](14_DATA_LOADING_AND_INGESTION.md) | Loader, validation rules, fingerprint, sample generator, Binance public data fetcher with progress and cancel, dataset catalog and refresh; section 8 superseded by the downloads of Spec 27, and its sidecar replaced by `vt.dataset.v2` | Ready | M1, M2 |

### Later milestones

| # | Document | What it defines | Status | Milestone |
|---|---|---|---|---|
| 15 | [Paper trading](15_PAPER_TRADING.md) | Feeds (replay, Binance), buffer, simulated broker, loop, order checks, state and control, custom feed and broker extension; a paper session of a strategy version | Ready | M5 |
| 16 | [Web UI and the workspace on every device](16_WEB_UI.md) | Sections 1 to 10: the first web UI plan (a Next.js app that calls the CLI); its page and input rules still apply. Sections 11 to 20: one workspace UI for desktop, web, tablet and phone: what is missing and what to build, the feature table per platform with reasons, the screen list, the navigation (a sidebar whose sections open: Home, Research, Live trading, Bots and Schedules, and a system menu) with the place of every screen and one address per view, the names settled after each design round, the layout rules (top bar, sidebar, main view, dock, sessions), light and dark tokens, the metrics line and the value under the pointer, and the data and states of every screen, including a simple Home, the account center, the live views (Live, Orders, Positions, Logs), datasets in one list with SQL, the data cache, alerts, strategies, and schedules with their runs board | Sections 1 to 10 superseded by [26](26_PYTHON_API_AND_VITE_UI.md); sections 11 to 20 Ready, planned | M4 |
| 17 | [Terminal UI](17_TERMINAL_UI.md) | The first terminal UI plan (an optional two-screen monitor); the terminal UI is built as `apps/tui` | Superseded by [28](28_CLI_CORE_AND_CLIENTS.md) section 5.1 | M6 |
| 18 | [Agent skill and setup](18_AGENT_SKILL_AND_SETUP.md) | `setup.sh`, the agent skill, README requirements; `vth examples generate` behind the Generate examples action | Ready | M0, M3 |
| 29 | [Chat harnesses](29_CHAT_HARNESSES.md) | Chat with coding agent CLIs, each one a plugin; detection, config, sessions SQLite, streaming send, CLI commands, web and TUI clients | Ready | M3, M4, M5 |
| 30 | [Mobile remote companion app](30_MOBILE_REMOTE.md) | Mobile companion app (iOS, Android) as a remote for the PC server: pairing, device tokens, `vth serve --remote`, the `mobile` command scope, watching runs, alphas, datasets and paper trading, paper pause, resume and stop, chat; planned: pairing by a short link and a typed code with no QR, the tablet layout, the phone's live halt and the in-app alerts list | Ready | M4, M5 |
| 31 | [Bot mode](31_BOT_MODE.md) | Bots as directories under the home (config, instructions, skills, memory, files), departments, the Father bot, path confinement, the bot and Father command scopes, chatting with a bot through the harnesses, `vth bots` and `vth departments`, web, desktop and mobile screens, work packages; the strategy read rules and ids made from names | Ready | M4 |
| 33 | [Live connectors](33_LIVE_CONNECTORS.md) | The `Connector` protocol shared by every venue (models, errors, step-machine authentication, idempotent orders, fills cursor), the registry and entry-point discovery, the `fake` connectors, the contract suite, the live-guard and review rules, the account trail, a live account's strategy version and the venue table of the account center; planned: what live trading lacks, the order of work and its safety rules, and more brokers and exchanges (Alpaca Markets, Interactive Brokers, Bitget, Gate.io, HTX) | Ready | M6 |
| 34 | [Sandbox and live halves](34_SANDBOX_LIVE_SPLIT.md) | Sandbox halves in core, live halves in an external package, one venue base and one wire mapping per venue, the `(id, environment)` registry key, the environment fence and contract revision, the venue template and its mutation test, migration; sandbox connectors as their own connectors (`<venue>-sandbox`) in vth, live connectors in the connector package; planned: the sandbox connectors of the new venues | Ready | M6 |
| 35 | [Execution model](35_EXECUTION_MODEL.md) | Parent and child orders, slicing algorithms (market, limit, best bid/ask, TWAP, VWAP), the runtime clock and journal, failure semantics and exit codes, the external algorithm seam | Ready | M6 |
| 32 | [Bot organization and schedules](32_BOT_ORGANIZATION_AND_SCHEDULES.md) | The chief of staff (the bot `father` renamed for people), department heads that manage their own department, the head scope and origin rules, built-in role skills, schedules of a bot (once, interval, a time of day that repeats, cron in a time zone) run as chat turns, each in a new session, by one scheduler per home with no system scheduler, `vth bots schedules`, web, desktop and mobile screens, work packages; the repeat trigger, the runs board and ids made from names (ORG-16 to ORG-19) | Ready | M4 |
| 38 | [Live export](38_LIVE_EXPORT.md) | Live export under `/api/v1/export/`: export keys stored as hashes with topics, origins, expiry and usage rows; the topic field lists and the change feed; the key check and the export-path Origin rule; the SSE stream; the MCP endpoint and its seven read-only tools; acting over MCP, where a key with a grant proposes buy limit orders on a sandbox account and a person confirms each one in a terminal; remote mode | Ready | M6 |
| 37 | [Plugin packages](37_PLUGIN_PACKAGES.md) | One place for the connector and execution plugin packages: the two-row catalog with no URL, `vth plugins list` everywhere, `install`, `update` and `remove` only on a person's own terminal from an https git URL pinned to a commit or a local folder, the git settings and the build rule, the staged check in a new process, refusals, restart, outbound data; the six plugin kinds in `list`, `pins.json` v2 and `vth plugins migrate`; every package built from its source | Ready | M6 |
| 39 | [Bot Dock](39_BOT_DOCK.md) | The bot profile folder (layout 2: `AGENTS.md` with a generated tail, `SOUL.md`, `MEMORY.md`, `.agents/skills/`), the marker lines and the copies for the harnesses, the platform texts, and the automatic migration from layout 1 with its steps, rules and audit line; planned: the dock as the base of the workspace on every device, the page context of the account center, of datasets and of alerts, the whole address as context, and a New bot that asks for no id | Ready | M4 |
| 41 | [Extension interfaces](41_EXTENSION_INTERFACES.md) | The three Python extension contracts (a data source with a historical load and a realtime append, an execution algorithm, a broker), the `[tool.vth]` manifest, the entry-point groups and contract revisions, the offline conformance suite, the JS plugin manifest, sandbox and read-only host API 1 with its JSON Schema, the fields of `vth plugins list`, `install`, `js-list` and `js-install`, and the CCR record for Specs 27, 33, 35, 36 and 37; discovery of sources, install by folder name, the JS host; the six plugin kinds (`profile`, `connector`, `dataset`, `execution`, `page`, `harness`), catalog index v2 with README listings, `profile.yaml` v2 and the Python-only rule | Ready | M6 |
| 42 | [Distributed mode](42_DISTRIBUTED_MODE.md) | One main, compute workers and remotes: the roles and what each holds, the decisions of D-140, the addendum of Spec 30 (the platforms `laptop`, `desktop` and `worker`, the scopes `operator` and `worker`, `remote pair --scope`, a laptop's web UI and sign-in page, the desktop app as a remote, `serve --node`) and of Spec 28 section 3, outbound data and the limits of version 1 | Ready | Not on a milestone yet |
| 43 | [Logic proof](43_LOGIC_PROOF.md) | Rules that are proved in Lean 4, tested on many drawn cases and gated: the manifests `logic.json` for the Python code and `crates/vt-core/logic.json` for the money rules of the simulator (REC-R1, REC-R2, ACC-R1, ACC-R2, WGT-R1) with their number ranges, when the gate runs each one in `make check`, the market data append rule DATA-R1, the execution plan rules EXE-R3 to EXE-R8, the limits of a live account CAP-R1 to CAP-R4 and VAL-R1, the send of an order SEND-R1 to SEND-R3, and the check of an execution, a connector or a profile package, `python -m vector_trading.extensions.logic` | Ready | M6 |
| 44 | [Execution profiles](44_EXECUTION_PROFILES.md) | One file that says how an order is worked, `execution-profile.yaml` (`vt.exec.profile.v1`): every field with its values and its kind, hard or aim, the contradictions that are refused, the stored versions that never change (EXP-R1, EXP-R11), `vth exec profiles`, the plugin kind `execution-profile` and the key `execution_profile` of a plugin's page; which one an order follows and the run of `vth exec run` by it (EXP-R2 to EXP-R10, EXP-R12, EXP-R15, EXP-R16) | Ready | M6 |

### How the team works

| # | Document | What it defines | Status |
|---|---|---|---|
| 19 | [Coding rules](19_CODING_RULES.md) | Tooling, style, architecture rules, numbers, time, errors, determinism, Rust rules, definition of done | Ready |
| 20 | [Testing and quality](20_TESTING_AND_QUALITY.md) | Test layout, required tests per kind of code, system invariants, golden tests, coverage, CI | Ready |
| 21 | [Team workflow](21_TEAM_WORKFLOW.md) | Lanes and file ownership, hot files, task lifecycle, contract change requests, pull request and review checklists, working with AI developers | Ready |
| 22 | [Roadmap and milestones](22_ROADMAP_AND_MILESTONES.md) | Seven milestones with goals, exit criteria, demo scripts, effort, cut order | Ready |
| 23 | [Task board](23_TASK_BOARD.md) | The first plan: 185 tasks in 19 lanes with size, dependencies, owned files and a "done when" check; start order; critical path. Not ticked since GitHub issues became the task tracker ([Q-12](24_DECISIONS_AND_OPEN_QUESTIONS.md)) | Superseded by GitHub issues |
| 24 | [Decisions and open questions](24_DECISIONS_AND_OPEN_QUESTIONS.md) | Decision log, questions for the project manager, risks | Living |

## 3. Status meanings

| Status | Meaning |
|---|---|
| **Ready** | Complete enough to implement. Tasks may start. |
| **Draft** | The direction is set; details will change. Do not start tasks without the lane lead. |
| **Deferred** | Not planned for now. Kept so the idea is not lost. |
| **Living** | Updated continuously by its owner. |
| **Frozen** | Changes only through a contract change request ([21](21_TEAM_WORKFLOW.md), section 6). |
| **Superseded** | Replaced by the document or tool named next to it. Kept as a record, and for the rules it still holds where the replacing document says so. Do not start tasks from it. |

## 4. Structure of a feature spec

Every feature spec has the same parts, so readers know where to look:

1. A header table: status, milestone, owner lane, code location, dependencies.
2. Purpose and model.
3. Exact definitions: fields, signatures, algorithms, tables of rules.
4. Worked examples that become unit tests.
5. **Acceptance checklist**: testable statements. A milestone is accepted by walking through these.
6. **Tasks**: the ids on the task board that implement the spec.

## 5. Lanes at a glance

| Lane | Area | Spec | Tasks |
|---|---|---|---|
| FND | Foundation, contracts, CI | 02, 03, 19 | 13 |
| RS | Rust workspace, alpha host, launcher, stubs, packaging | 25 | 9 |
| SER | Series and DataFrame | 04 | 8 |
| TA | Operators | 05 | 16 |
| PRF | Profiles and calendar | 07 | 8 |
| ACC | Simulated account and reconciler | 08 | 6 |
| RSK | Risk and weight pipeline | 09 | 8 |
| ENG | Backtest engine and checker | 06, 10 | 13 |
| REG | Registry and alphas | 11 | 8 |
| OPT | Optimization and store | 12 | 12 |
| CLI | Command line | 13 | 14 |
| DAT | Data and datasets | 14 | 11 |
| LIV | Paper trading and feeds | 15 | 13 |
| CON | Live connectors and venue halves | 33, 34 | 13 |
| EXE | Execution algorithms | 35 | 5 |
| WEB | Web UI | 16 | 14 |
| TUI | Terminal UI | 17 | 3 |
| DOC | Docs and setup | 18 | 6 |
| QA | Quality | 20 | 5 |

## 6. Keeping the specs true

- A pull request that changes behaviour updates the spec in the same pull request.
- A question that a developer had to ask is answered **in the spec**, not only in chat.
- Numbers in example outputs are illustrative and are labelled so.
- Specs describe this repository only. They do not refer to other code bases or products, except
  libraries this project depends on.
