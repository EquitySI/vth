# VectorTrading (Polars Trading)

> **A Fully Open-Source, Minimalist, Educational Vectorized Quantitative Research & Multi-Market Trading Engine powered by Polars.**

---

## 🎯 Executive Summary

**VectorTrading** is a production-capable, education-first quantitative trading framework designed from first principles around **Polars**. It solves the core dilemmas in modern algorithmic trading:
1. **Zero Code Discrepancy (No Train-Serve Skew):** The exact same alpha function runs in vectorized historical backtesting and real-time live trading.
2. **No Stateful Warmup Headaches:** Eliminates complex incremental indicator state machines ($O(1)$ streaming state). In live trading, it maintains an in-memory rolling buffer of the last $N$ bars (e.g., 300 bars) and evaluates the vectorized expression freshly on each candle close in **under 50 microseconds**.
3. **Pluggable Multi-Market Microstructure:** Native first-class support for diverse global markets:
   - **Vietnam Equities (HSX/HNX):** Long-only, $T+2.5$ settlement delay tracking, 100-share board lots, $\pm7\%$ price bands, and 0.1% transaction tax.
   - **Vietnam Derivatives (VN30F):** Two-way shorting, $T+0$, margin management.
   - **Crypto Perpetuals:** 24/7 continuous trading, funding rates, fractional lots.
   - **US Equities:** Reg T margin, $T+1$ settlement, fractional shares.
4. **Pure Polars & Python:** Zero dependencies on Pandas or NumPy. All array math, rolling operations, and cross-sectional rankings are powered by Polars' multi-threaded AVX2/AVX-512 SIMD engine.
5. **Decoupled Architecture:** Follows the clean **Positions Frame Contract** discovered in institutional hedge fund engines: Alphas output pure target weights $\in [-1.0, 1.0]$; the Execution Reconciler handles lot sizes, cash availability, and broker routing.

---

## 🏗️ Architecture

One Python process serves the API and the UI; the hot paths are Rust (see `specs/25` and `specs/26`).

```
 Browser (Vite + React + TypeScript)         Python process (uvicorn, 127.0.0.1)           Rust, in-process
┌──────────────────────────────┐ HTTP/JSON  ┌───────────────────────────────────┐ PyO3  ┌────────────────────────┐
│ Alpha Studio (Monaco editor, │ + SSE      │ server/   FastAPI, thin routes     │ ────► │ vector_trading._core   │
│ autocomplete, diagnostics),  │ ◄────────► │ services/ data, alphas, backtest,  │       │ Series / DataFrame on  │
│ runs, charts, datasets       │            │           store, jobs, completion  │       │ the Polars crate, ta   │
│ types generated from OpenAPI │            │ host/     alpha + operator registry│       │ (148 operators),       │
└──────────────────────────────┘            └───────────────────────────────────┘       │ simulated broker       │
                                                                                         └────────────────────────┘
```

* **Alphas are plain Python files** in `alphas/` (`@register_alpha`), written against the Rust `Series`.
* **Indicators are Rust on Polars** (rolling, ewm, shift, cumulative sums as expressions, not loops).
* **The server runs your alpha code** with no login: it binds `127.0.0.1`, writes only inside `alphas/`, and refuses unknown host names, pages from other sites and cross-site reads of `/api/` ([server access](docs/server_access.md)).

---

## ⚡ Run it

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install maturin && maturin develop --release   # builds the Rust extension and installs the package
(cd web && npm install && npm run build)           # builds the UI into web/dist
pbt data sample                                     # writes data/sample_panel.parquet
pbt ui                                              # the web UI on http://127.0.0.1:8000 (gateway: /api/v1/cli)
```

### One interface: the `pbt` command line

Every feature is a `pbt` command ([Spec 28](specs/28_CLI_CORE_AND_CLIENTS.md)). Output is plain text;
`--json` prints one envelope, `--ndjson` prints progress events. The terminal UI, the web UI and the
desktop app only run these commands.

```bash
pbt alphas list                                     # alphas and their parameters
pbt backtest -a sample_momentum -d sample_panel     # text summary; the run is stored
pbt backtest -a sample_momentum -d sample_panel --stop-loss 0.03 --max-drawdown 0.2 --json
pbt compare -a sample_momentum -d sample_panel --stop-loss 0.03   # raw, with risk controls, benchmark
pbt runs list / show R / export R --what trades / compare R1 R2
pbt optimize -a sample_momentum -d sample_panel -g lookback=10..30:10
pbt data download -s dnse -m futures --symbols VN30F1M --id vn30f --interval 1d
pbt paper start -a sample_momentum --feed dataset:sample_panel --max-order-value 2000
pbt paper status / pause / resume / stop --flatten
pbt --help                                          # the whole command tree
```

### Continuous integration and releases

Pull requests and pushes to `main` only **validate** (ruff, mypy, Rust fmt/clippy/tests, the Python
tests with coverage gates, the web and terminal UI checks). Nothing is built for distribution
there. A **release** builds everything for Linux, macOS and Windows: push a tag `vX.Y.Z` that
matches `pyproject.toml`, or run the *release* workflow by hand with *dry run* to try it. It
produces the Python wheels, the desktop installers (`.deb`, AppImage, `.dmg`, `.msi`, setup `.exe`,
each with a bundled `pbt`) and the `pbt-tui` binaries, and attaches them to the GitHub release.

### Clients

| Client | Start | Notes |
|---|---|---|
| Web UI | `pbt ui` (or `pbt serve`) | Vite + React; talks to the gateway `POST /api/v1/cli`; `cd web && npm run dev` for development |
| Desktop app | `cd apps/desktop && npm install && npm run dev` | Tauri 2 around the same UI; runs `pbt` as a child process ([apps/desktop/README.md](apps/desktop/README.md)) |
| Terminal UI | `cd apps/tui && cargo install --path . && pbt tui` | Rust, `ratatui`; one static binary `pbt-tui` |
| Mobile app | `cd apps/mobile && npm ci && npm start` | Expo (iOS and Android) as a remote for the PC ([apps/mobile/README.md](apps/mobile/README.md)) |

### Mobile app

The mobile app (iOS and Android) is a **remote** for the PC: it watches runs, alphas, datasets and
paper trading, controls paper trading, and chats with the agent CLIs installed on the PC. All work
stays on the PC. The app holds one revocable device token in the platform secure store and can do
only what the server-side `mobile` scope allows: no alpha or dataset editing, no downloads, no
backtest or optimize launch, no harness configuration and no push notifications. The app id
`com.vectortrading.remote` and the name `VectorTrading` are placeholders.

**Start the server and pair.** The server binds a private address only; `--host auto` prefers a VPN
address, then the LAN address, then loopback.

```bash
pbt serve --remote                      # loopback/LAN/VPN address, prints a pairing code
pbt serve --remote --name workstation --pair
pbt remote pair                         # a fresh code and link for a running server
pbt remote status                       # is it running, and how many devices are paired
```

On the phone, open **Pair**, scan the QR code (once the QR screen lands) or type the host, port
(default `8765`) and the eight-character code. Each code is single use and expires after 300 seconds
by default (`pbt remote pair --ttl SECONDS`, 60 to 3600).

**Network advice.** Use a VPN address (`100.64.0.0/10`, a mesh-VPN IPv6 prefix, or your VPN's
address range) when the phone is not on the same trusted network: the app marks VPN and loopback as
encrypted and every LAN or host-name address as **not encrypted**. Public addresses are refused
without `--allow-public`, and the app asks for an explicit confirmation before pairing with one.
Version 1 has no TLS of its own; the VPN is what protects the token and the data.

**Limits.** The phone can list and read runs, alphas, profiles and datasets; pause, resume, stop and
stop-and-flatten paper trading; and use the chat commands (harnesses, models, reasoning, sessions,
search, send, cancel). It cannot start paper trading, change harness `extra_args`, read arbitrary
paths, pass `--db`/`--home`/`--out`, or read standard input.

**Revoking.** `pbt remote devices` lists devices (id, name, platform, created, last seen, state);
`pbt remote revoke d_8f9a2b1c3d` revokes one, `pbt remote revoke --all` revokes every active device.
A revoked token fails on the next request, and a reply streaming to that device stops. The app also
has **Settings -> Unpair this phone**, which revokes the calling device and clears the local pairing.

```bash
cd apps/mobile && npm ci && npm run check    # TypeScript, ESLint and Jest (no device needed)
cd apps/mobile && npx expo export --platform android --output-dir /tmp/vt-export-android
cd apps/mobile && npx expo export --platform ios --output-dir /tmp/vt-export-ios
make mobile-e2e                              # real remote server + fake harness + Node API client
```

`make mobile-e2e` needs Node.js 22 or newer but no phone, Android SDK or Xcode. It starts
`pbt serve --remote` on loopback with a temporary home, pairs, streams chat, cancels a turn, checks
the 403 scope refusal and the 401 after revoke, and verifies that `server.json` is removed and the
audit log holds neither the token nor the chat text. Native builds are made only by
`.github/workflows/mobile-release.yml` on a published release or a `mobile-v*` tag, with EAS Build;
it needs the `EXPO_TOKEN` repository secret and the iOS credentials configured in the EAS project
(no secret is stored in this repository). See [apps/mobile/README.md](apps/mobile/README.md) for
what cannot be checked without a device.

### Bots (Bot Mode)

VectorTrading supports persistent, named AI agents ("bots") organized into departments. The bot `father` is the **chief of staff** and manages every bot, department and schedule; a department may have a **head** that manages the bots of its own department. Each bot works in its own directory under `<home>/bots/<id>/` with dedicated instructions (`AGENT.md`), skills, memory notes, and workspace files.

```bash
pbt bots list                                       # Chief of staff, departments, and unassigned bots
pbt bots create analyst --name "Analyst" --department research --harness claude
pbt departments edit research --head analyst        # the head manages the department's bots
pbt bots memory append analyst "Reviewed VN30F trend signals"
pbt chat send --bot analyst --new -- new "What do the latest run metrics indicate?"
pbt bots schedules add analyst daily --name "Daily report" --cron "0 9 * * 1-5" \
  --tz Asia/Ho_Chi_Minh --prompt-file prompts/daily.md --json
pbt bots schedules list --json                      # next runs, statuses and scheduler state
```

Schedules run a stored prompt as a chat turn at set times (once, every N minutes, or a cron expression in a time zone). They fire while `pbt serve`, `pbt bots schedules daemon`, or an operating-system entry calling `pbt bots schedules run-due` holds the home's scheduler lock.

Bots operate under path confinement and authorization scopes (`VT_BOT_ID`): the chief of staff manages everything, a head its own department, a worker itself. All mutations, guarded commands, refusals and scheduled runs are recorded in `<home>/bots/audit.log`. See [`docs/bots.md`](docs/bots.md) for architecture, roles, schedules, scheduler hosts and security limits, and [`docs/release-notes/bot-organization.md`](docs/release-notes/bot-organization.md) for the changes in this release.

```bash
pytest                                              # Python tests, including tests/cli
cargo test --workspace                              # Rust core; apps/tui and apps/desktop/src-tauri have their own
(cd web && npm run check && npx playwright test)    # web: types, unit tests, build; browser flows need `pbt serve --port 8123`
```

The editor offers completion for every `ta.*` operator (kind, memory class, tier and parameters),
dataset columns inside `df["..."]`, and the `Series` API; it flags unknown operators, banned imports
and look-ahead patterns while you type. **Check causality** runs the prefix test of Spec 06.
**Optimize** sweeps a grid (`8..16:2`, `[1,2,3]`, a constraint like `fast < slow`), ranks combinations by their
*training* objective only, and reports the held-out test period with overfitting indicators.

---

## 🚀 Quick Start Example (Zero Polars Imports)

### 1. Define an Alpha (Pandas-style Ergonomics with SIMD Speed)
```python
# alphas/dual_momentum.py - No "import polars" needed!
from vector_trading import DataFrame, Series, register_alpha, ta

@register_alpha("dual_momentum", description="20-day returns filtered by 50 EMA trend")
def dual_momentum_alpha(
    df: DataFrame,
    lookback: int = 20,
    ema_span: int = 50,
    top_pct: float = 0.90
) -> Series:
    """Long top 10% momentum stocks whose price is above the 50 EMA."""
    trend_filter = df['close'] > ta.ts_ema(df['close'], span=ema_span)
    momentum = df['close'].pct_change(lookback)
    
    # Filtered momentum and cross-sectional ranking
    valid_mom = trend_filter * momentum
    is_top_decile = ta.cs_rank(valid_mom) >= top_pct
    
    return is_top_decile.astype(float)
```

### 2. Run a Backtest (Vietnam stocks on HOSE)
```python
from vector_trading import _core, evaluate, get_alpha, discover_alphas
from vector_trading.services import data, profiles
from vector_trading.services.settings import load_settings

settings = load_settings()
discover_alphas(settings.alphas_dir)

df = data.load_panel(settings, "sample_vn30_panel")        # a Rust DataFrame (Polars crate)
weights = evaluate(get_alpha("sample_momentum"), df, {"lookback": 20})
result = _core.simulate(df, weights, profiles.get_profile(settings, "vn_stock_hose"))
print(result.metrics)
```
The same run from the terminal: `pbt backtest -a sample_momentum -d sample_panel -P lookback=20`.

### 3. Download Data (Parquet, background job)
Open **Datasets -> Download** in the UI, or call the API. A download is a job: it reports a percentage
over Server-Sent Events and keeps running when you leave the page.

```bash
curl -X POST localhost:8000/api/v1/downloads -H 'content-type: application/json' -d '{
  "source": "vietnam", "market": "hose", "symbols": ["FPT", "ACB", "VCB"],
  "interval": "1d", "start": "2022-01-01", "dataset_id": "vn_banks_daily"}'
```

| Source | Markets | Notes |
| :--- | :--- | :--- |
| `vietnam` | HOSE, HNX, UPCOM, ETF, VN30 futures, indices | Prices in VND. Baskets VN30, VN100, HNX30 and more. Intraday history is limited to about 31 days. Futures are scaled by 100,000 (value of one contract). Indices are data only. |
| `binance` | spot and USDT perpetual futures | Public market-data endpoints, no key needed. Perpetuals are named `BTCUSDT.PERP` so spot and futures coexist. |
| `yahoo` | global equities, ETFs, indices, FX | Daily bars end at 00:00 UTC of the next day. |
| `synthetic` | random walk | Offline, for trying the tools. |

Datasets are `data/{id}.parquet` with a `{id}.meta.json` record (source, market, request), so a
dataset can be **refreshed** from its last bar. Every download is **live** by default: a realtime feed
adds each bar as it closes (never a bar still forming) and tracks the latest prices, so a live run
always has current data. Stop or restart it with **Go live** in the viewer, or untick *Keep it live*. In the viewer you can filter and page rows, see
per-symbol statistics and data-quality checks, draw candles, and **merge** datasets (union or join) and
save the result. Built-in profiles `vn_stock_hose`, `vn_stock_hnx`, `vn_stock_upcom` and
`vn_futures_vn30` do not model T+2 settlement, the 0.1 % sell tax, price bands or margin
(see `specs/27_DATA_SOURCES_AND_DATASET_TOOLS.md`). `scripts/smoke_sources.py` checks the live
vendors by hand.

### 4. One OHLCV store, cross-market alphas
Every download also lands in **one Polars frame** (`data/store/ohlcv.parquet`) with `market`, `source`,
`symbol`, `instrument` and `interval` columns. Open **OHLCV store** in the UI to filter it by market,
symbol or any column, tick instruments, and save them as one panel. Markets close at different times, so
a panel picks a **clock** instrument and stamps the others on its bar ends with their latest *already
closed* bar, never a later one. Alphas then read another instrument with `ta.ref(close, symbol="VN30")`:

```bash
.venv/bin/python scripts/seed_ohlcv.py     # real data: VN30 futures, index, stocks, crypto spot + perp
```

The `alphas/` folder has examples on it: `vn30f_trend_vol`, `vn30f_basis_reversion` (futures vs the VN30
index), `vn30f_breadth_regime` (VN30 stock breadth), `vn30f_btc_risk_on` (Bitcoin as a risk gauge),
`btc_perp_basis_trend` (perpetual premium over spot) and `crypto_perp_momentum_ls`. They are examples of
the mechanics, not recommendations: the seed script prints the in-sample result of each, and some lose money.

### 5. New alpha: select data, transform, code
**Alphas → New alpha** is three steps. *Select datasets* from the OHLCV store (the same instrument may be
stored at 1-minute and daily). *Transform & merge* brings them to one panel: a bar size, a clock
instrument, and per instrument which stored size to read; finer bars are resampled up, coarser ones are
stamped on the clock's bars with their latest closed bar. *Alpha code* gives a readable random name
(`amber_falcon`, re-roll as you like) and a starting template whose first lines are the generated
`data={...}` block; `df` is that panel. A run needs no dataset: the alpha builds its own.

```python
@register_alpha(
    name="calm_walrus",
    data={
        "instruments": ["VN30F1M", "VN30", "BTCUSDT.PERP"],
        "interval": "1h",
        "read_at": {"VN30F1M": "1m", "VN30": "1d", "BTCUSDT.PERP": "1m"},
        "align_to": "VN30F1M",
    },
)
def calm_walrus(df, target="VN30F1M", ...): ...
```

### 6. Browse alphas, build a pool
**Alphas** lists every alpha with its latest backtest (Sharpe, Return, Max DD, Turnover and more).
Search and filter by profile, dataset or a metric limit, tick alphas to put them in the **pool**, and
the Pool tab shows how their daily returns correlate, the equal-weight pool against each member, and
which other alphas would add the least correlation. A click on an alpha opens its dialog: metrics,
equity, every run, parameters and code. The theme follows the system (or choose Light or Dark).

### 7. Local Alpha Blending (Ensemble Strategy)
```python
from vector_trading import DataFrame, Series, get_alpha, register_alpha

@register_alpha("ensemble", description="0.4 * momentum + 0.6 * a second alpha")
def ensemble(df: DataFrame, lookback: int = 20) -> Series:
    a1 = get_alpha("sample_momentum").fn(df, lookback=lookback)
    a2 = get_alpha("dual_momentum").fn(df)
    return 0.4 * a1 + 0.6 * a2
```

---

## 📚 Specification Index

The complete plan lives in [`specs/`](specs/). Start with [`specs/00_INDEX.md`](specs/00_INDEX.md).

| File | Document | Description |
| :--- | :--- | :--- |
| [`00_INDEX.md`](specs/00_INDEX.md) | **Index** | Reading order by role, status of every document. |
| [`01_OVERVIEW_AND_SCOPE.md`](specs/01_OVERVIEW_AND_SCOPE.md) | **Overview and scope** | Purpose, principles, what is in and out of scope, glossary. |
| [`02_ARCHITECTURE.md`](specs/02_ARCHITECTURE.md) | **Architecture** | Layers, repository layout, extension points, dependencies. |
| [`03_DATA_MODEL_AND_CONTRACTS.md`](specs/03_DATA_MODEL_AND_CONTRACTS.md) | **Data model and contracts** | Panel schema, alpha contract, types, public API names, errors. |
| [`04_SERIES_AND_DATAFRAME_API.md`](specs/04_SERIES_AND_DATAFRAME_API.md) | **Series and DataFrame API** | Pandas-like wrapper and its panel semantics. |
| [`05_TA_OPERATOR_CATALOG.md`](specs/05_TA_OPERATOR_CATALOG.md) | **TA operator catalog** | `ts_*`, `cs_*`, `tf_*`, `cdl_*` operators in three tiers. |
| [`06_CAUSALITY_AND_PARITY.md`](specs/06_CAUSALITY_AND_PARITY.md) | **Causality and parity** | Prefix test, lookback measurement, `pbt check`. |
| [`07_MARKET_PROFILES.md`](specs/07_MARKET_PROFILES.md) | **Market profiles** | Venue trading rules, calendar, the `binance_spot` profile, custom profiles. |
| [`08_SIMULATED_ACCOUNT_AND_RECONCILER.md`](specs/08_SIMULATED_ACCOUNT_AND_RECONCILER.md) | **Simulated account and reconciler** | One simulated account, weights to orders. |
| [`09_RISK_AND_WEIGHT_PIPELINE.md`](specs/09_RISK_AND_WEIGHT_PIPELINE.md) | **Risk and weight pipeline** | Position modes, caps, stops, circuit breakers. |
| [`10_BACKTEST_ENGINE.md`](specs/10_BACKTEST_ENGINE.md) | **Backtest engine** | Loop order, fill model, metrics, result object. |
| [`11_ALPHA_REGISTRY_AND_PLAYBOOK.md`](specs/11_ALPHA_REGISTRY_AND_PLAYBOOK.md) | **Alpha registry and playbook** | `@register_alpha`, discovery, example alphas. |
| [`12_OPTIMIZATION_AND_SNAPSHOTS.md`](specs/12_OPTIMIZATION_AND_SNAPSHOTS.md) | **Optimization and snapshots** | Grid search with train/test split, SQLite run store. |
| [`13_CLI.md`](specs/13_CLI.md) | **CLI** | `pbt` commands, flags, JSON output contract. |
| [`14_DATA_LOADING_AND_INGESTION.md`](specs/14_DATA_LOADING_AND_INGESTION.md) | **Data** | Loader, validation, fingerprint, sample generator, Binance public data fetcher. |
| [`15_PAPER_TRADING.md`](specs/15_PAPER_TRADING.md) | **Paper trading** | Feed (replay, Binance), simulated broker, paper loop. |
| [`16_WEB_UI.md`](specs/16_WEB_UI.md) | **Web UI** | Later milestone: browser dashboard that calls the CLI. |
| [`17_TERMINAL_UI.md`](specs/17_TERMINAL_UI.md) | **Terminal UI** | Optional, deferred. |
| [`18_AGENT_SKILL_AND_SETUP.md`](specs/18_AGENT_SKILL_AND_SETUP.md) | **Agent skill and setup** | `setup.sh` and the agent skill. |
| [`19_CODING_RULES.md`](specs/19_CODING_RULES.md) | **Coding rules** | Rules every pull request follows. |
| [`20_TESTING_AND_QUALITY.md`](specs/20_TESTING_AND_QUALITY.md) | **Testing and quality** | Required tests, invariants, CI. |
| [`21_TEAM_WORKFLOW.md`](specs/21_TEAM_WORKFLOW.md) | **Team workflow** | Lanes, file ownership, task lifecycle, working with AI developers. |
| [`22_ROADMAP_AND_MILESTONES.md`](specs/22_ROADMAP_AND_MILESTONES.md) | **Roadmap** | Milestones, exit criteria, effort. |
| [`23_TASK_BOARD.md`](specs/23_TASK_BOARD.md) | **Task board** | All tasks with dependencies and owned files. |
| [`24_DECISIONS_AND_OPEN_QUESTIONS.md`](specs/24_DECISIONS_AND_OPEN_QUESTIONS.md) | **Decisions and open questions** | Decision log, open questions, risks. |

---

## ⚖️ License & Open Source Commitment

This project is released under the **MIT License** (see [`LICENSE`](LICENSE)). It is 100% free and open-source for personal, academic, and commercial use, with zero proprietary enterprise paywalls.
