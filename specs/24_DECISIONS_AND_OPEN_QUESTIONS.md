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
| D-04 | Two account models: **cash** and **margin**. | Stocks with settlement locks and leveraged futures cannot share one ledger without errors. | Decided | 08 |
| D-05 | **Position mode is part of `RiskConfig`**, not of the market profile. A profile only states whether shorting is possible. | A profile describes a market; a mandate describes a strategy. | Decided | 07, 09 |
| D-06 | The **web UI calls the CLI**. There is no Python web server in the research path. | One implementation of every feature; the CLI stays complete. | Decided | 13, 16 |
| D-07 | The prototype's HTTP server module is **removed** from the core. | Follows from D-06. Live control uses the state database (D-17). | Decided | 02, 13 |
| D-08 | **No pandas.** NumPy only inside `ta/_kernels.py` for recursive indicators. | Small dependency surface; recursive indicators need a loop and plain Python is too slow. | Decided | 02, 05 |
| D-09 | Storage is **SQLite only**, one concrete `SnapshotStore` class. No storage abstraction layer. | An abstraction with one implementation is guesswork. Add it when a second backend is real. | Decided | 12 |
| D-10 | Run ids are **random**; a separate **`config_hash`** enables reuse. A run is written **atomically** at the end. | Random ids never collide; the hash gives caching; atomic writes keep the store consistent. | Decided | 12 |
| D-11 | **One market profile per panel and per run** in version 1. | Cross-market strategies need multi-account logic that is out of scope. | Decided | 03, 11 |
| D-12 | Money, prices and quantities are **floats**. | Simple and fast. Accounting identities are tested to `1e-6` relative. Revisit only if a test shows a real problem. | Decided | 19 |
| D-13 | The strategy import check is a **lint**, not a security sandbox. | Python cannot be sandboxed by an import list. Saying otherwise would mislead users. | Decided | 11 |
| D-14 | A bar's `datetime` is its **end time in UTC**. | The decision time of a bar is then simply its timestamp. | Decided | 03 |
| D-15 | Settlement is expressed as **trading days plus a local time**, not as a fractional number of days. | "2.5 days" cannot be computed across weekends and holidays; "2 trading days, 13:00" can. | Decided | 07 |
| D-16 | The optimizer uses a **train/test split by default** and ranks on the training period only. | In-sample ranking alone misleads its user. | Decided | 12 |
| D-17 | In live mode the **broker is the source of truth** for positions and sellable quantity. Control (pause, kill) goes through the state database; **no network port** is opened. | A local ledger drifts from reality; an open port is an attack surface. | Decided | 15 |
| D-18 | Indicators are **implemented in this repository** on Polars expressions, delivered in three tiers. | Full control of semantics (grouping, nulls, seeds) and no external API risk. | Default (review before M2) | 05 |
| D-19 | **Not in scope:** multi-tenant cloud service, billing, several investor accounts. | Different product with legal and operational weight. | Decided | 01 |
| D-20 | After a stop, a symbol stays out **until the alpha lets go** (zero or opposite sign). Stops have two execution models, `INTRABAR` and `NEXT_BAR`. | Without the first rule a stop is undone on the next bar. The second makes backtests comparable with what a bar-based live engine can do. | Decided | 09 |
| D-21 | **Python 3.11+, Polars 1.0+.** | Modern typing and a stable Polars API. | Decided | 02 |
| D-22 | The CLI command is **`pbt`**. Every command has `--json` with a common envelope. | One surface for people, scripts, agents and the web UI. | Decided | 13 |
| D-23 | Balanced long/short mode scales the **larger side down** to the smaller side. | Consistent with D-01 (never scale up) and respects caps. | Default (review before M2) | 09 |
| D-24 | Default fill convention is **next bar open**. | The common conservative choice. `next_close` is available per run. | Default (review before M1 ends) | 10 |
| D-25 | The committed sample data uses **fictional symbols** (`S01`..`S30`). | Nobody should mistake synthetic prices for real market history. | Default (review before M1 ends) | 14 |
| D-26 | Paper trading is built in this repository (M5). A real broker adapter (M6) starts only after a design review. `pbt signal` exports the positions frame for anyone who executes elsewhere. | Paper trading reuses the engine at low cost; a real broker carries real risk. | Default (review before M5) | 15 |
| D-27 | Version 1 downloads **no market data**. The user supplies files. | Each data source has its own terms and quirks; none is needed to deliver the core. | Decided | 14 |
| D-28 | License is **MIT**. `pyproject.toml` and `README.md` must both say MIT, and a `LICENSE` file exists. Answers Q-01. | Keeps what `pyproject.toml` already declares; simplest for contributors. | Decided (2026-11-12) | 18 |
| D-29 | Author and owner name in package metadata is **"VectorTrading contributors"**. No repository URL until the owner provides one. Answers Q-02. | A neutral name that needs no change when the team changes. | Decided (2026-11-12) | 18 |
| D-30 | Work is delegated to AI agents through Orca: one worktree and branch per task, merged into `main` by the project manager after review. Agent roles: Claude Sonnet 5.5 (hard tasks), Antigravity Gemini 3.8 Flash (medium), Claude Haiku 5.5 (simple, docs, tests). | Matches Spec 21 (one worktree per agent) and the effort sizes of Spec 23. | Decided (2026-11-12) | 21 |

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
| Q-03 | **Who verifies the market facts** in the built-in profiles (task `PRF-08`)? | Named person | Someone who trades these markets, with links to the sources. | M1 |
| Q-04 | **Default initial cash** is 1,000,000,000, which only makes sense in VND. | Keep / make it required when the profile currency is not VND / per-profile default | Add `default_initial_cash` to each profile YAML (CCR needed). | M1 |
| Q-05 | **Is `simulate` kept** as an alias of `backtest`? | Keep / drop | Keep one alias; drop the prototype's `history` alias. | M1 |
| Q-06 | **Are candlestick patterns needed** in M2, or can they move to tier 3? | M2 / M6 | Move to M6 unless a user asks; they are rarely used in systematic strategies. | M2 |
| Q-07 | **In-house indicators or a third-party indicator library** (D-18)? | In-house / wrap a library | In-house for tier 1 (small, and semantics matter). Re-evaluate for tier 2 and 3: check license, null and grouping semantics, and maintenance of any candidate. | M2 |
| Q-08 | **Price data conventions** of the main user: are Vietnam prices quoted in VND or in thousand VND? | - | Decide and document; it sets `price_scale` in examples. | M1 |
| Q-09 | **Is the terminal UI wanted** at all? | Build in M6 / drop | Drop unless paper trading over SSH becomes a daily activity. | M5 |
| Q-10 | **Which broker first** for M6, and is unattended operation possible with its login flow? | - | Decide in the M6 design review ([Spec 15](15_LIVE_AND_PAPER_TRADING.md), section 9). | M5 end |
| Q-11 | **Hosting of the repository and CI** (which service, which runners). | - | Any service with pull requests, CODEOWNERS and CI works. | M0 |
| Q-12 | **Issue tracker**: keep tasks only in [Spec 23](23_TASK_BOARD.md) or copy them to a tracker? | File only / tracker | Tracker for teams of more than three; the file stays the master list. | M0 |
| Q-13 | **How should cash dividends be treated?** Version 1 treats every `adj_factor` change as a share adjustment (dividends reinvested). | Keep / add a separate dividends column | Keep for version 1 and state it in reports. | M2 |
| Q-14 | **Existing prototype code**: refactor it task by task, or rewrite modules from the spec? | Refactor / rewrite | Let task `FND-11` (prototype audit) decide per module. Rewrite where the model changed (Series semantics, accounts, store); refactor the rest. | M0 |

---

## Part 3. Risks

| ID | Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|---|
| R-01 | A look-ahead or accounting bug gives attractive but wrong results | Medium | High | Invariants I1 to I4, golden scenarios, prefix pre-check on every run |
| R-02 | Market rules in profiles are wrong (fees, settlement, margin) | Medium | High | `PRF-08` verification with sources; `pbt profiles sellable` to check by example; assumptions block in every report |
| R-03 | The indicator catalog absorbs most of the effort | High | Medium | Tiers; tier 1 only in M1; Q-06 and Q-07 |
| R-04 | Contracts change after M0 and every lane must rework | Medium | High | M0 freeze review; contract change request process; fakes updated together with types |
| R-05 | Users trust optimizer output that is overfit | High | High | Split by default, test columns always shown, rank-correlation warning, wording rules for docs and skill |
| R-06 | The Python ledger loop is too slow for long intraday histories | Medium | Medium | Performance tests from M2; pre-extraction rule in Spec 19; optimize the loop before considering compiled code |
| R-07 | Parallel AI agents produce inconsistent names or overlapping edits | Medium | Medium | File ownership per task, one worktree per agent, public-API and schema tests in CI, human review |
| R-08 | Live trading loses money because of a platform fault | Low (after gates) | Very high | Paper first, replay parity test, order-level limits, kill switch, go-live checklist, design review before M6 |
| R-09 | Polars changes behaviour between versions | Medium | Medium | Pin a minimum version, run CI against the latest release nightly, golden tests |
| R-10 | Corporate-action handling is too coarse for dividend-heavy strategies | Medium | Medium | State the approximation in reports; Q-13 |
| R-11 | Scope creep back toward a hosted multi-user product | Medium | High | D-19; non-goals in Spec 01; new scope needs a decision row |
