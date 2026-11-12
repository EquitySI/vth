# Spec 24: Decisions and Open Questions

| | |
|---|---|
| **Status** | Living document |
| **Owner** | Project manager |
| **Related** | [21 Team workflow](21_TEAM_WORKFLOW.md), section 6 (contract change requests) |

Part 1 records decisions already made, with the reason, so nobody reopens them by accident.
Part 2 lists questions that still need an answer from the project manager. Part 3 lists risks.

---

## Part 1. Decision log

Status values: **Decided** (build on it) or **Default** (chosen so work can start; the PM may
change it before the milestone noted).

| ID | Decision | Reason | Status | Spec |
|---|---|---|---|---|
| D-01 | An alpha returns **raw target weights**. The platform clips and scales them down. It never scales up. | Keeps alphas simple and makes the result predictable. | Decided | 03, 09 |
| D-02 | `Series` is **eager** and aligned row by row with its parent panel. Time-axis operations run per symbol; `cs_*` operations run per datetime. | Simple to reason about, easy to inspect, no nested window expressions. | Decided | 04 |
| D-03 | Look-ahead safety is **proven by the prefix test**. The API guard is only a convenience. Lookback is **measured**. | A guard on `shift(-1)` cannot see whole-column statistics or custom code. | Decided | 06 |
| D-04 | ~~Two account models: cash and margin.~~ **Superseded by D-31:** one simulated account. | Version 1 is a simulator, not a model of a broker's account. | Superseded (2026-11-12) | 08 |
| D-05 | **Position mode is part of `RiskConfig`**, not of the market profile. A profile only states whether shorting is possible. | A profile describes a market; a mandate describes a strategy. | Decided | 07, 09 |
| D-06 | The **web UI calls the CLI**. There is no Python web server in the research path. | One implementation of every feature; the CLI stays complete. | Decided | 13, 16 |
| D-07 | The prototype's HTTP server module is **removed** from the core. | Follows from D-06. Live control uses the state database (D-17). | Decided | 02, 13 |
| D-08 | **No pandas.** NumPy only inside `ta/_kernels.py` for recursive indicators. | Small dependency surface; recursive indicators need a loop and plain Python is too slow. | Amended by D-39 (2026-11-12): kernels are Rust, NumPy is not used at all | 02, 05 |
| D-09 | Storage is **SQLite only**, one concrete `SnapshotStore` class. No storage abstraction layer. | An abstraction with one implementation is guesswork. Add it when a second backend is real. | Decided | 12 |
| D-10 | Run ids are **random**; a separate **`config_hash`** enables reuse. A run is written **atomically** at the end. | Random ids never collide; the hash gives caching; atomic writes keep the store consistent. | Decided | 12 |
| D-11 | **One market profile per panel and per run** in version 1. | Cross-market strategies need multi-account logic that is out of scope. | Decided | 03, 11 |
| D-12 | Money, prices and quantities are **floats**. | Simple and fast. Accounting identities are tested to `1e-6` relative. Revisit only if a test shows a real problem. | Decided | 19 |
| D-13 | The strategy import check is a **lint**, not a security sandbox. | Python cannot be sandboxed by an import list. Saying otherwise would mislead users. | Decided | 11 |
| D-14 | A bar's `datetime` is its **end time in UTC**. | The decision time of a bar is then simply its timestamp. | Decided | 03 |
| D-15 | ~~Settlement as trading days plus a local time.~~ **Superseded by D-31:** no settlement is modelled. | Not needed for Binance spot or a simulator. | Superseded (2026-11-12) | 07 |
| D-16 | The optimizer uses a **train/test split by default** and ranks on the training period only. | In-sample ranking alone misleads its user. | Decided | 12 |
| D-17 | In paper trading the **broker (the simulated one) is the source of truth** for cash and positions. Control (pause, stop) goes through the state database; **no network port** is opened. | A local ledger drifts from the broker; an open port is an attack surface. | Decided | 15 |
| D-18 | Indicators are **implemented in this repository** on Polars expressions, delivered in three tiers. | Full control of semantics (grouping, nulls, seeds) and no external API risk. | Default (review before M2) | 05 |
| D-19 | **Not in scope:** multi-tenant cloud service, billing, several investor accounts. | Different product with legal and operational weight. | Decided | 01 |
| D-20 | After a stop, a symbol stays out **until the alpha lets go** (zero or opposite sign). Stops have two execution models, `INTRABAR` and `NEXT_BAR`. | Without the first rule a stop is undone on the next bar. The second makes backtests comparable with what a bar-based live engine can do. | Decided | 09 |
| D-21 | **Python 3.11+, Polars 1.0+.** | Modern typing and a stable Polars API. | Extended by D-45 (2026-11-12): plus a pinned Rust toolchain | 02 |
| D-22 | The CLI command is **`pbt`**. Every command has `--json` with a common envelope. | One surface for people, scripts, agents and the web UI. | Decided | 13 |
| D-23 | Balanced long/short mode scales the **larger side down** to the smaller side. | Consistent with D-01 (never scale up) and respects caps. | Default (review before M2) | 09 |
| D-24 | Default fill convention is **next bar open**. | The common conservative choice. `next_close` is available per run. | Default (review before M1 ends) | 10 |
| D-25 | The committed sample data uses **fictional symbols** (`SYM01USDT`..`SYM08USDT`). | Nobody should mistake synthetic prices for real market history. | Default (review before M1 ends) | 14 |
| D-26 | Paper trading is built in this repository (M5) and is the priority after M2. **No real order is sent to any exchange**, including a test network. `pbt signal` exports the positions frame for anyone who executes elsewhere. A real-money broker needs its own design review and is not planned. | Paper trading reuses the engine at low cost; a real broker carries real risk. | Decided (revised 2026-11-12) | 15 |
| D-27 | ~~Version 1 downloads no market data.~~ **Superseded by D-32:** only Binance public market data is downloaded. | Keeps the scope to one source whose public endpoints need no credentials. | Superseded (2026-11-12) | 14 |
| D-28 | License is **MIT**. `pyproject.toml` and `README.md` must both say MIT, and a `LICENSE` file exists. Answers Q-01. | Keeps what `pyproject.toml` already declares; simplest for contributors. | Decided (2026-11-12) | 18 |
| D-29 | Author and owner name in package metadata is **"VectorTrading contributors"**. No repository URL until the owner provides one. Answers Q-02. | A neutral name that needs no change when the team changes. | Decided (2026-11-12) | 18 |
| D-30 | Work is delegated to AI agents through an agent orchestrator: one worktree and branch per task, merged into `main` by the project manager after review. Agent tiers: a **strong** model for almost all backend and hard tasks; a **medium** model for medium backend tasks and for frontend (web) tasks; a **light** model for simple tasks, docs, test cases and checklists (see Spec 21, section 9). | Matches Spec 21 (one worktree per agent) and the effort sizes of Spec 23. | Decided (2026-11-12) | 21 |
| D-31 | **Scope: simulation and paper trading only.** One `SimAccount` (cash, signed positions at average cost, fees, optional leverage limit). Removed: cash/margin split, settlement locks, FIFO lots, taxes, margin calls, liquidation, funding, price limits, contract multipliers, corporate-action position adjustment, the Vietnam, US and futures built-in profiles. The `Account` protocol stays so a custom account can be added later. | The user asked not to implement full account features and to only simulate and paper trade, with Binance or a custom venue later. | Decided (2026-11-12) | 01, 07, 08, 10, 15 |
| D-32 | **Binance public market data** is the one built-in data source: history by REST and closed bars by WebSocket, no API key, no account or order endpoint. Other sources are written by users as custom feeds. | Gives real data for research and paper trading without credentials or real-money risk. | Decided (2026-11-12) | 14, 15 |
| D-33 | **Corporate actions are out of scope.** The `adj_factor` column is reserved and must be `1.0` if present; there is one set of prices. | Crypto spot has no splits or dividends; removes position adjustment logic. | Decided (2026-11-12) | 03, 14 |
| D-34 | The only built-in profile is `binance_spot`. Custom venues are YAML profiles (`extends` allowed). Per-symbol quantity, tick and minimum-order rules come from the instruments table (from Binance `exchangeInfo`). Network libraries (`httpx`, `websockets`, extra `binance`) are imported only in `data/sources/binance.py` and `paper/feeds/binance.py`. | Keeps the network surface to two small modules and the core install dependency-light. | Decided (2026-11-12) | 02, 07, 19 |
| D-35 | Paper trading fills orders at the **next bar's open** (same as the backtest), so there is one bar of latency by design and replay parity is exact. | One fill model for research and paper trading. | Decided (2026-11-12) | 10, 15 |
| D-36 | **CLI output is Markdown by default; `--json` gives JSON; `--ndjson` gives events.** stdout never has colour codes; progress bars and errors go to stderr. | AI agents read Markdown directly; programs and the web UI use JSON. One rendering path (`cli/markdown.py`). | Decided (2026-11-12) | 13 |
| D-37 | **Datasets are Parquet files plus a `.meta.json` sidecar** that records how they were downloaded. `data refresh` downloads the snapshot again from that recipe and replaces the file atomically. The web Datasets page is a client of `pbt data list / show / preview / fetch / refresh`. | The user wants to see, refresh and re-download datasets from the CLI and the web, with the same behaviour in both. | Decided (2026-11-12) | 14, 16 |
| D-38 | **Long operations report progress and can be cancelled** through `ProgressEvent` and `CancelToken` (`core/progress.py`). Only the CLI handles signals. Cancel completes within 2 s, leaves no partial output, never damages an existing dataset, and exits with code 4. | A download of many symbols must show percent complete and be stoppable from the terminal and the browser. | Decided (2026-11-12) | 03, 13, 14 |
| D-39 | **Language split: alphas in Python, simulation in Rust.** The backtest ledger, simulated account, reconciler, weight pipeline, risk (stops, breakers), metrics, fill model, market-profile and calendar rules, panel normalization and validation, the sample generator, grid/split/ranking/overfitting helpers, recursive indicator kernels and the paper trading step are written in Rust (crate `vt-core`) with Polars for table work. The `Series`/`DataFrame` API, `ta`, the registry, `pbt check`, orchestration (`backtest`, `compare`, `optimize`), the store, files, network, feeds and the CLI stay in Python. There is no pure-Python fallback of the core. | The ledger is the slow sequential part; one Rust implementation also makes backtest and paper parity true by construction. Authors keep Python. | Decided (2026-11-12) | 25, 02, 08, 09, 10, 12, 14, 15 |
| D-40 | **Polars on both sides; frames cross the boundary zero-copy** (Arrow C interface through `pyo3-polars`). The Rust ledger loop works on flat arrays extracted once, never calling Polars per bar. | Keeps one table library and no copies; per-bar Polars calls are far slower than array reads. | Decided (2026-11-12) | 25 |
| D-41 | **`vt-core` is pure compute: no file, network, database, process, environment or clock access, and no PyO3 dependency.** Disk, SQLite, HTTP, WebSocket and signals are Python. Times and seeds are arguments. | Testable with `cargo test` alone, small attack surface (no order endpoint can appear in the core), deterministic. | Decided (2026-11-12) | 25, 19 |
| D-42 | **One simulation step.** `Simulator::step` is the unit of simulation. The backtest loop repeats it; paper trading calls it once per closed bar. | Parity by construction instead of two implementations kept in sync. | Decided (2026-11-12) | 25, 10, 15, 06 |
| D-43 | **Rules and defaults exist once, in Rust.** Python config classes (`MarketProfile`, `RiskConfig`, `BacktestConfig`) validate through `_core`; enums, defaults and column names are checked against `_core` by contract tests. Shared golden files serve both test suites. | Two implementations of a rule drift. | Decided (2026-11-12) | 25, 03 |
| D-44 | **Sweeps run on threads, not processes.** The Rust core releases the GIL, and Polars releases it during alpha evaluation. `jobs = N` gives the same result as `jobs = 1`. | No re-import of strategy files in workers, no pickling of frames. | Decided (2026-11-12) | 25, 12 |
| D-45 | **Build and distribution: `maturin`, mixed Python/Rust package, `vector_trading._core`, Rust stable pinned in `rust-toolchain.toml`, no nightly features.** Users install a wheel; developers need the Rust toolchain. `import vector_trading` never loads the extension. | Standard PyO3 packaging; keeps start-up fast. | Decided (2026-11-12) | 25, 02, 18 |

### How to add a decision

Append a row with the next id, the date in the reason cell if it matters, and the specs it affects.
Update those specs in the same pull request. Never edit the meaning of an old row; add a new row
that replaces it and mark the old one "Replaced by D-xx".

---

## Part 2. Open questions for the project manager

Each has a recommended answer so work is not blocked. "Needed by" is the milestone where the
answer starts to matter.

| ID | Question | Options | Recommendation | Needed by |
|---|---|---|---|---|
| Q-01 | **Which license?** `pyproject.toml` says MIT; the README says Apache 2.0. | MIT / Apache 2.0 / other | Pick one and make both files agree. Apache 2.0 if patent protection matters, MIT if simplicity matters. | M0 (**Resolved by D-28**) |
| Q-02 | **Project metadata**: author or organization name in `pyproject.toml`, repository URL. | - | Fill in with the real owner. | M0 (**Resolved by D-29**) |
| Q-03 | **Who verifies the Binance facts** in the built-in profile and the endpoint design (tasks `PRF-08`, `DAT-08`, `LIV-12`)? | Named person | Someone who uses the exchange, with links to the sources. | M1 |
| Q-04 | ~~Default initial cash.~~ **Resolved by D-31:** default `initial_cash` is 10,000 in the profile currency (USDT for `binance_spot`). | - | - | M1 |
| Q-05 | **Is `simulate` kept** as an alias of `backtest`? | Keep / drop | Keep one alias; drop the prototype's `history` alias. | M1 |
| Q-06 | **Are candlestick patterns needed** in M2, or can they move to tier 3? | M2 / M6 | Move to M6 unless a user asks; they are rarely used in systematic strategies. | M2 |
| Q-07 | **In-house indicators or a third-party indicator library** (D-18)? | In-house / wrap a library | In-house for tier 1 (small, and semantics matter). Re-evaluate for tier 2 and 3: check license, null and grouping semantics, and maintenance of any candidate. | M2 |
| Q-08 | ~~Price quotation.~~ **Resolved by D-31:** prices are used as given; there is no `price_scale`. | - | - | M1 |
| Q-09 | **Is the terminal UI wanted** at all? | Build in M6 / drop | Drop unless paper trading over SSH becomes a daily activity. | M5 |
| Q-10 | ~~Which broker first.~~ **Resolved by D-26:** no real broker is planned. A custom feed or broker is a later extension (`LIV-13`). | - | - | M5 |
| Q-11 | **Hosting of the repository and CI** (which service, which runners). | - | Any service with pull requests, CODEOWNERS and CI works. | M0 |
| Q-12 | **Issue tracker**: keep tasks only in [Spec 23](23_TASK_BOARD.md) or copy them to a tracker? | File only / tracker | Tracker for teams of more than three; the file stays the master list. | M0 |
| Q-13 | ~~Cash dividends.~~ **Resolved by D-33:** corporate actions are out of scope. | - | - | M2 |
| Q-14 | **Existing prototype code**: refactor it task by task, or rewrite modules from the spec? | Refactor / rewrite | Let task `FND-11` (prototype audit) decide per module. Rewrite where the model changed (Series semantics, accounts, store); refactor the rest. | M0 |
| Q-15 | **Confirm the boundary** of [Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 3: network clients (Binance REST and WebSocket), SQLite and the CLI stay in Python; the paper loop is Python around a Rust step. Should any of them move to Rust? | Keep as written / move the Binance client to Rust / move the whole CLI to Rust | Keep as written: moving the CLI would force embedding Python to run alphas, and a Rust network client adds a second place that must never contain an order endpoint. | M0 |
| Q-16 | **Supported platforms and wheel form.** Which platforms must have wheels for the first release, and is one `abi3` wheel per platform acceptable (if `pyo3-polars` allows it)? | Linux x86_64 and aarch64, macOS arm64 and x86_64, Windows x86_64; abi3 yes/no | The five platforms listed; decide abi3 from the result of `RS-03`. | M0 |
| Q-17 | **Version policy for Rust Polars and the Rust toolchain** (minimum supported Rust version, how often to bump Polars). | Pin both and bump quarterly / track latest | Pin both in `Cargo.lock` and `rust-toolchain.toml`; bump deliberately with the CI matrix of [R-12](24_DECISIONS_AND_OPEN_QUESTIONS.md). | M0 |

---

## Part 3. Risks

| ID | Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|---|
| R-01 | A look-ahead or accounting bug gives attractive but wrong results | Medium | High | Invariants I1 to I4, golden scenarios, prefix pre-check on every run |
| R-02 | Venue rules in the profile or in the instruments table are wrong (fees, steps, minimum order value) | Medium | High | `PRF-08` verification with sources; assumptions block in every report |
| R-03 | The indicator catalog absorbs most of the effort | High | Medium | Tiers; tier 1 only in M1; Q-06 and Q-07 |
| R-04 | Contracts change after M0 and every lane must rework | Medium | High | M0 freeze review; contract change request process; fakes updated together with types |
| R-05 | Users trust optimizer output that is overfit | High | High | Split by default, test columns always shown, rank-correlation warning, wording rules for docs and skill |
| R-06 | The Python ledger loop is too slow for long intraday histories | Medium | Medium | Performance tests from M2; pre-extraction rule in Spec 19; optimize the loop before considering compiled code |
| R-07 | Parallel AI agents produce inconsistent names or overlapping edits | Medium | Medium | File ownership per task, one worktree per agent, public-API and schema tests in CI, human review |
| R-08 | Paper results are mistaken for achievable live results (one-bar latency, flat slippage, no depth, free shorts) | Medium | High | Assumptions block in every report; promotion review in Spec 15 section 11; no real-order code in the repository |
| R-09 | Polars changes behaviour between versions | Medium | Medium | Pin a minimum version, run CI against the latest release nightly, golden tests |
| R-10 | The Binance public API changes (endpoints, limits, stream format) | Medium | Medium | Recorded-response tests; a small client in two modules; manual `network` tests; verification tasks |
| R-11 | Scope creep back toward a hosted multi-user product | Medium | High | D-19; non-goals in Spec 01; new scope needs a decision row |
| R-12 | The Rust Polars version and the Python Polars version drift apart and the Arrow hand-over breaks or copies | Medium | High | Arrow C interface between them; pinned Rust Polars; CI matrix against the minimum and latest Python Polars; spike `RS-03`; a copy-detection test |
| R-13 | Rust build friction: long compile times, a toolchain that contributors and AI agents lack, large wheels | High | Medium | Minimal Polars feature set, cached CI builds, `setup.sh` toolchain check with install hints, prebuilt wheels for users, `RS-08` |
| R-14 | The two languages drift (enum values, defaults, messages, column names) | Medium | Medium | D-43: rules once in Rust; contract tests; shared golden files; the Python mirrors are thin |
| R-15 | Debugging across the FFI boundary is slow; panics or exceptions lose context | Medium | Medium | Three-part error messages carry the offending value; `VtError.details`; panic guard to `InternalError`; the Python reference ledger in `tests/reference/` as an oracle |
| R-16 | Fewer reviewers and agents are strong in Rust, so review capacity limits progress | Medium | Medium | Rust tasks go to the strong tier ([Spec 21](21_TEAM_WORKFLOW.md) section 9.5); small modules with golden and property tests; pair a Rust reviewer per Rust lane |
