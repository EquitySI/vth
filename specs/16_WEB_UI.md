# Spec 16: Web UI and the Workspace on Every Device

| | |
|---|---|
| **Status** | Sections 1 to 10: **Superseded by [Spec 26](26_PYTHON_API_AND_VITE_UI.md)** (decisions D-52 and D-53; status meanings in [Spec 00](00_INDEX.md) section 3): the UI is a Vite + React app served by the Python FastAPI server, which reaches the core through the gateway ([D-71](24_DECISIONS_AND_OPEN_QUESTIONS.md), [Spec 28](28_CLI_CORE_AND_CLIENTS.md) section 5.2), not a Next.js app. Kept for the page and input rules, which still apply. Sections 11 to 20: **Ready, planned and not built** ([D-106](24_DECISIONS_AND_OPEN_QUESTIONS.md) to [D-126](24_DECISIONS_AND_OPEN_QUESTIONS.md), issue #583): one workspace UI for desktop, web, tablet and phone, with the data of every screen, including the book, example, account center, dataset and alerts screens. From 2026-12-07 ([D-121](24_DECISIONS_AND_OPEN_QUESTIONS.md) to [D-123](24_DECISIONS_AND_OPEN_QUESTIONS.md)): three top-level items and a system menu, an address instead of a tab for every view, one list of datasets with Table, Chart and SQL views, the data cache, one metrics line, and the value under the pointer on every chart. Also from 2026-12-07 ([D-124](24_DECISIONS_AND_OPEN_QUESTIONS.md) to [D-126](24_DECISIONS_AND_OPEN_QUESTIONS.md)): the strategy screens (S-39 to S-42) and the version an account or a paper session runs. **Where each screen sits under the three items is pending the design round** ([Q-30](24_DECISIONS_AND_OPEN_QUESTIONS.md)). |
| **Milestone** | M4 (sections 1 to 10); sections 11 to 20 are not on a milestone yet |
| **Owner lane** | WEB (PC), MOB (tablet and phone) |
| **Code** | `web/`, `apps/desktop/`, `apps/mobile/` |
| **Depends on** | [13 CLI](13_CLI.md) (JSON schemas, NDJSON events); for sections 11 to 20 also [26](26_PYTHON_API_AND_VITE_UI.md) section 9, [28](28_CLI_CORE_AND_CLIENTS.md) section 5, [30](30_MOBILE_REMOTE.md), [33](33_LIVE_CONNECTORS.md), [34](34_SANDBOX_LIVE_SPLIT.md), [39](39_BOT_DOCK.md), for the book and example screens [07](07_MARKET_PROFILES.md), [10](10_BACKTEST_ENGINE.md) and [18](18_AGENT_SKILL_AND_SETUP.md), and for the strategy screens [40](40_STRATEGIES.md) |

---

## 1. Scope

A local, single-user dashboard for **research**: run backtests, sweep parameters, browse stored
runs, inspect profiles and alphas, with charts.

| In scope (M4) | Out of scope |
|---|---|
| Backtest page, optimize page, runs browser, run detail, alphas catalog, profiles catalog and validator, **datasets page with download, refresh, progress and cancel** | Paper trading screens (a read-only session monitor may follow in M6) |
| Runs on the user's own machine, bound to `127.0.0.1` | Multi-user access, login, remote hosting |
| Reads everything through `vth --json` | Any direct database access or trading logic in TypeScript |

## 2. Architecture

```
Browser (React)  ──fetch / EventSource──►  Next.js server (Node)  ──execFile / spawn──►  vth --json | --ndjson
                                             route handlers only                           (Python, in-process engine)
```

Rules:

1. **The web app contains no trading logic.** It builds argument lists, runs `vth`, and shows the
   JSON it gets back.
2. **One bridge module** (`web/src/lib/vth.ts`) is the only place that starts a process.
3. **Types come from the CLI.** TypeScript types are generated from the JSON Schema files in
   `vector_trading/cli/schemas/` (`npm run gen:types`). Hand-written copies are not allowed.
4. **Long commands stream.** `backtest`, `check` and `optimize` are started with `--ndjson`; each
   line is forwarded to the browser as a server-sent event.
5. **Each CLI call starts a Python process** (roughly 0.3 to 1 s of start-up). That is acceptable
   for research actions. List pages cache results for a few seconds and are invalidated when a job
   finishes.

## 3. Tech stack

| Part | Choice | Note |
|---|---|---|
| Framework | Next.js (App Router), React, TypeScript strict | Versions pinned exactly in `package.json` |
| Styling | Tailwind CSS | Dark and light themes from design tokens in one CSS file |
| Charts | TradingView Lightweight Charts | Pin one major version. The series-creation API differs between major versions; code samples must match the pinned one. |
| Data fetching | TanStack Query | Caching and invalidation |
| Forms | Generated from alpha parameter specs | No per-alpha form code |
| Tests | Vitest for the bridge and argument builders; Playwright for three end-to-end flows | |

## 4. Directory layout

```
web/
├── package.json
├── next.config.ts
├── src/
│   ├── app/
│   │   ├── layout.tsx
│   │   ├── page.tsx                      # overview: recent runs, quick launch
│   │   ├── backtest/page.tsx
│   │   ├── optimize/page.tsx
│   │   ├── runs/page.tsx
│   │   ├── runs/[id]/page.tsx
│   │   ├── alphas/page.tsx
│   │   ├── profiles/page.tsx
│   │   ├── datasets/page.tsx            # list, download and refresh
│   │   ├── datasets/[name]/page.tsx     # details and row preview
│   │   └── api/
│   │       ├── alphas/route.ts           # GET  -> vth alphas list
│   │       ├── profiles/route.ts         # GET  -> vth profiles list
│   │       ├── profiles/validate/route.ts# POST -> vth profiles validate (temp file)
│   │       ├── data/route.ts             # GET  -> list of panel files + vth data inspect
│   │       ├── datasets/route.ts         # GET  -> vth data list --json
│   │       ├── datasets/[name]/route.ts  # GET  -> vth data show --json
│   │       ├── datasets/[name]/preview/route.ts # GET -> vth data preview --json
│   │       ├── runs/route.ts             # GET  -> vth runs list
│   │       ├── runs/[id]/route.ts        # GET  -> vth runs show
│   │       ├── runs/[id]/export/route.ts # GET  -> vth runs export
│   │       ├── jobs/route.ts             # POST -> start backtest | optimize | check | data_fetch | data_refresh ; GET -> list jobs
│   │       ├── jobs/[id]/route.ts        # GET  -> job status ; DELETE -> cancel
│   │       └── jobs/[id]/events/route.ts # GET  -> server-sent events
│   ├── lib/
│   │   ├── vth.ts                        # the bridge
│   │   ├── args.ts                       # typed request -> argument list
│   │   ├── jobs.ts                       # in-memory job registry
│   │   └── types.gen.ts                  # generated
│   ├── components/
│   │   ├── charts/                       # EquityChart, DrawdownChart, ParameterHeatmap
│   │   ├── forms/                        # ParamForm, RiskForm, GridBuilder
│   │   ├── tables/                       # RunsTable, StepsTable, TradesTable, DatasetsTable, PreviewTable
│   │   ├── progress/                     # ProgressBar (percent, label, cancel button)
│   │   └── ui/                           # buttons, inputs, dialogs
│   └── styles/globals.css
└── tests/
```

Ownership inside `web/` follows the same idea as the Python package: one page directory or one
component directory per task, shared files (`lib/vth.ts`, `lib/args.ts`, `types.gen.ts`,
`layout.tsx`) owned by the WEB lane lead.

## 5. The bridge (`lib/vth.ts`)

```ts
export async function pbtJson<T>(args: string[], opts?: { timeoutMs?: number }): Promise<T>;
export function pbtStream(args: string[]): { id: string; events: AsyncIterable<PbtEvent>; cancel(): void };
```

| Rule | Detail |
|---|---|
| Executable | `process.env.PBT_BIN`, default `../.venv/bin/vth` |
| Working directory | The repository root (`process.env.VT_PROJECT_ROOT`, default `..`) |
| No shell | `execFile` / `spawn` with an argument array. Never a command string. |
| Envelope | `pbtJson` parses stdout, returns `data` when `ok`, throws a typed `PbtError(code, message, details)` otherwise |
| stderr | Captured and attached to errors; never parsed |
| Time-outs | 30 s for query commands; none for jobs (they are cancellable) |
| Cancel | Sends SIGTERM, then SIGKILL after 5 s |

### 5.1 Input rules (security)

The server runs code on the user's machine, so inputs are restricted even though it only listens on
localhost.

| Input | Rule |
|---|---|
| Alpha | Must be a name returned by `vth alphas list`. File paths are not accepted from the browser. |
| Profile | Must be an id returned by `vth profiles list` |
| Data file | Must be one of the files found under `data/` by the server |
| Dataset name | Must match `^[a-z0-9_]{1,64}$` and be returned by `vth data list` (for `refresh` and `preview`), or be a new name for a download. Paths are never accepted from the browser. |
| Download request | Symbols: 1 to 50 values, each `^[A-Z0-9]{2,20}$`; interval from the list in [Spec 15](15_PAPER_TRADING.md), section 5; dates ISO 8601 with `from < to`; the source is fixed to `binance` |
| Parameter names | Must be parameters of the chosen alpha |
| Parameter values, grid values | Validated against the declared type; passed as separate arguments |
| Constraint | Passed as one argument; validated by the CLI's own evaluator |
| Uploaded profile YAML | Written to a temp file with a server-chosen name; size limit 64 KB |
| Server binding | `127.0.0.1` only. `vth ui --host` other than localhost prints a warning and requires `--i-understand`. |

## 6. Jobs

- A job is one running `vth` process started by `POST /api/jobs` with
  `{kind: "backtest" | "optimize" | "check" | "data_fetch" | "data_refresh", request: {...}}`.
- The registry is in memory in the Next.js server. At most 2 jobs run at once; more are queued.
- `GET /api/jobs/:id/events` streams the NDJSON events as server-sent events and replays past events
  for a client that connects late.
- **Progress and cancel.** `progress` events carry `percent` ([Spec 13](13_CLI.md), section 3.5); the UI shows them in a progress bar with the label (symbol). `DELETE /api/jobs/:id` sends `SIGTERM` to the `vth` process, then `SIGKILL` after 5 s; the CLI stops within 2 s on its own, ends with a `cancelled` event and exit code 4, and the UI shows "Cancelled" and leaves the existing dataset unchanged.
- When a job ends, its final `result` holds a `run_id` (or, for data jobs, the dataset name). The UI links to `/runs/<run_id>`. Results
  live in the snapshot store, not in the job registry, so restarting the web server loses nothing.

## 7. Pages

### 7.1 Backtest (`/backtest`)

| Area | Content |
|---|---|
| Form | Alpha (select), parameters (generated: number, checkbox or text per type, default pre-filled), profile, data file, period, initial cash, fill mode, slippage, risk settings (collapsible), compare toggle and benchmark |
| Run | Button starts a job; a progress line shows the events; errors show `error.message` and details |
| Result | Metric cards; equity chart (with raw, managed, benchmark lines when comparing); drawdown chart; monthly returns table; assumptions block; rejection and rule counts; events list; trades table (loaded on demand through `runs export`) |
| Always visible | The look-ahead pre-check status and the run id |

### 7.2 Optimize (`/optimize`)

| Area | Content |
|---|---|
| Grid builder | One row per parameter: fixed value, list, or range; live count of combinations; constraint text field |
| Settings | Objective, minimum trades, split (fraction or date, or off with a visible "in-sample only" label), jobs, experiment file (read in the browser, sent as text to `--experiment -`) |
| Progress | Bar with done/total and the current best |
| Result | Ranking table with train and test columns side by side; overfitting block with the warning text when present; parameter heatmap for any two parameters (train or test metric); link to each step's curves when stored |

### 7.3 Runs (`/runs`, `/runs/[id]`)

- List: filter by alpha text, profile, kind, date; pagination from the CLI; columns as in
  `vt.runs.list.v1`.
- Detail: run metadata (including data fingerprint, engine version, checked flag), steps table with
  server-side ordering and pagination, curves for stored steps, export buttons, delete with
  confirmation.

### 7.4 Alphas (`/alphas`) and Profiles (`/profiles`)

- Alphas: catalog with description, parameters, lookback, tags, source file; load errors shown at
  the top; "Backtest this" link.
- Alphas also holds the auto-eval switch ([Spec 29](29_CHAT_HARNESSES.md) section 9), off by
  default, with the text "Evaluating runs the alpha code an AI changed, as you, on this
  computer." It sends `vth alphas auto-eval on` or `off` and shows the answer. The chat pages,
  the bot chat pane and a schedule's run history show the evaluation of each turn as an Eval
  Delta card or column (`vth alphas evals --session ID`).
- Profiles: cards with the rules in plain words (for example "Orders below 5 USDT are dropped"); a validator panel where YAML is pasted and problems are listed by field.

### 7.5 Datasets (`/datasets`, `/datasets/[name]`)

The user's Parquet datasets, with the same data as `vth data list`.

- **List:** a table (name, source, symbols, interval, first and last bar, rows, size, updated). Each
  row has a **Refresh** button when the dataset has a recipe ("download the snapshot again"), and a
  link to the details. A **Download new data** button opens a form: symbols, interval, from and to
  dates, dataset name. Submitting starts a `data_fetch` job.
- **Progress:** while a job runs, the row (or a panel at the top for a new download) shows a progress
  bar with the percent, the current symbol and a **Cancel** button. Only one data job per dataset
  name runs at a time. On success the list refreshes; on cancel or error the message is shown and
  the dataset is as it was.
- **Details:** metadata, columns, the recipe, and a paged preview of the first rows (limit 100 per
  page, optional symbol filter) from `vth data preview --json`.
- The page works with keyboard only; the progress bar is a `progressbar` element with
  `aria-valuenow`.

## 8. Launch

```bash
vth ui [--port 3000] [--open]        # runs `npm run start` in web/ with the right environment
cd web && npm install && npm run dev # development
```

`vth ui` checks that Node is installed and that `web/` has been built, and prints the exact command
to fix what is missing.

## 9. Acceptance checklist

- [ ] No TypeScript file contains a formula for a metric, a fee, a weight or a quantity.
- [ ] `types.gen.ts` is generated; CI fails if it is out of date with the schema files.
- [ ] Every route handler goes through `lib/vth.ts`; a lint rule forbids importing `child_process` elsewhere.
- [ ] Input rules in section 5.1 are enforced on the server and tested (an unknown alpha name, a path as alpha, an unknown parameter are rejected with HTTP 400).
- [ ] A backtest started in the browser appears in `vth runs list` in the terminal, and the reverse.
- [ ] Cancelling a job stops the Python process.
- [ ] A download started from the Datasets page shows a percent progress bar, can be cancelled, and a cancelled download leaves the existing dataset unchanged.
- [ ] Refresh re-downloads using the dataset's recipe and updates the row; a dataset without a recipe shows no Refresh button.
- [ ] The dataset preview shows the same rows as `vth data preview`.
- [ ] The optimize page never shows training metrics without the test columns unless the split is off, in which case the label "in-sample only" is visible.
- [ ] The three end-to-end tests pass: run a backtest; run a small sweep; open a stored run.
- [ ] The server listens on `127.0.0.1` by default.

## 10. Tasks

`WEB-01` to `WEB-14` on the [task board](23_TASK_BOARD.md).

---

## 11. What is missing, and what to build

> Sections 11 to 20 are a plan ([D-106](24_DECISIONS_AND_OPEN_QUESTIONS.md) to
> [D-126](24_DECISIONS_AND_OPEN_QUESTIONS.md), issue #583). Nothing in them is built yet. Where they
> change something that is built, the built behaviour stays as [Spec 26](26_PYTHON_API_AND_VITE_UI.md)
> section 9, [Spec 30](30_MOBILE_REMOTE.md) and [Spec 39](39_BOT_DOCK.md) describe it until the build
> card that changes it lands, and that card updates those sections in the same pull request.

vth is a harness for quantitative research: alphas in Python, a Rust core that runs vectorized
backtests and optimizations, paper trading, bots that work through agent CLIs, and one command line,
`vth`, that every client calls. Two things are missing for a person who wants to go from a backtest
to a live account without living in a terminal: live trading that has been proven, and an easy UI.
The table also names the smaller gaps this plan closes: pairing, books on several profiles, examples
from the UI, sandbox connectors that stand alone, more brokers and exchanges, one dataset format, and
alerts.

| Missing | Today | What to build | Spec |
|---|---|---|---|
| Proven live trading | Core ships the `Connector` contract, the live guard and the sandbox half of four venues; the connector package ships the live half of five venues; no venue has run against a real account, and every venue test replays recorded responses | Prove each venue in its sandbox, then on a real account with small caps, one venue at a time and paper first; then the screens that show live trading and stop it | [Spec 33](33_LIVE_CONNECTORS.md) section 14 |
| An easy UI | Fourteen pages in one flat list in the rail (`web/src/components/Layout.tsx`, `NAV`); one page at a time; running jobs listed in the rail; the tablet shows the phone layout with wider lists | One workspace around the Bot Dock: three top-level items and a system menu, an address for every view, a top bar and a sidebar with the bots; one feature table for the four platforms; light and dark from one set of tokens; the data of every screen written down | Sections 12 to 20, [Spec 39](39_BOT_DOCK.md) section 9 |
| Simple pairing | The phone scans a QR code, or the person types an address, a port and a code | The PC shows a short link and a code; the phone opens the link and types the code | [Spec 30](30_MOBILE_REMOTE.md) section 12 |
| Several profiles in one backtest | A run has one profile; futures, margin and settlement are not modelled (D-31) | A book of one or two legs, each on its own profile, with profile kinds `stock` and `future`, and per-leg and book results | [Spec 07](07_MARKET_PROFILES.md) section 10, [Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md) section 12, [Spec 10](10_BACKTEST_ENGINE.md) section 13 |
| Examples from the UI | Only the container's first start makes examples (`docker/seed_examples.py`) | `vth examples generate` and a Generate examples action in the PC's empty state | [Spec 18](18_AGENT_SKILL_AND_SETUP.md) section 8, section 18.32 |
| Sandbox connectors that stand alone | A venue id has a sandbox half and a live half; the account picks the environment | `<venue>-sandbox` connectors in vth, live connectors in the connector package, a Sandbox or Live badge on every account | [Spec 34](34_SANDBOX_LIVE_SPLIT.md) section 12 |
| More brokers and exchanges | Binance, OKX, Bybit (spot), DNSE and SSI; the connectors screen lists connectors, not venues | Alpaca Markets and Interactive Brokers (stock brokers), Bitget, Gate.io and HTX (crypto exchanges) on the same split; an account center that shows every venue as a stock broker or a crypto exchange, Connected or Not connected | [Spec 33](33_LIVE_CONNECTORS.md) section 15, [Spec 34](34_SANDBOX_LIVE_SPLIT.md) section 12.7, section 18.18 |
| One dataset format | Four sidecar shapes, two daily times for Vietnamese bars, microsecond time in downloads, and a union merge that can join two venues into one series | One format and one sidecar (`vt.dataset.v2`) for every source and market, with the venue in every dataset's identity | [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 10, sections 18.12 and 18.13 |
| Alerts | The app refreshes only what it shows while it is open, so a person learns of a halt, a stopped session or a finished run only by looking for it; the PC shows a job's end only in its jobs panel | An alerts list that the PC records and every client reads: a badge on the phone's Home and an Alerts screen; the top bar's bell, an Overview card and an Alerts page on the PC; push later | [Spec 30](30_MOBILE_REMOTE.md) section 14, section 18.34 |
| Simpler navigation | Six groups in the rail, a tab per object, two panes | Three top-level items, Home, Research (research and data) and Bots, with system items in a menu at the bottom left; opening a view changes the address and its query string, and that address goes to the chat as context | sections 13 and 14, [Spec 39](39_BOT_DOCK.md) section 9.8 |
| Data in one place | A dataset list, a separate OHLCV store screen and a download page; no way to ask the data a question | One list of datasets, downloaded or not, each with a Download action; a dataset opens in Table (column filters), Chart or SQL, where the SQL box is read-only and reaches nothing but that dataset | [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) sections 13 and 14, sections 18.12 and 18.13 |
| Data loaded once | Every backtest reads, hashes and converts its dataset again, in every process | A data cache with a memory budget (500 MB by default) that the person sets, each entry's size and the total shown | [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 12, section 18.35 |
| One way to read a result | Each screen picks its own metrics; few charts show their values | Return, Sharpe, MDD, fee rate and turnover, and win rate on one line, with one definition each; the value under the pointer on every chart | sections 17.4 and 17.5 |
| Strategies of several alphas, with versions | The pool compares stored runs in sample and can weight their curves; `backtest --combine` blends alphas with weights given by hand; nothing saves a blend, and an account runs one alpha | A builder from the library to a saved strategy: a correlation filter, weights fitted by a walk-forward and judged out of sample, results per member, versions that never change, and accounts that run one version, with paper and sandbox before live | [Spec 40](40_STRATEGIES.md), sections 18.36 to 18.39 |

What does not change: the CLI is the one interface ([D-69](24_DECISIONS_AND_OPEN_QUESTIONS.md));
every screen is a view over `vth` commands through the gateway or the desktop spawn and holds no
trading logic (section 2, rule 1); the input rules of section 5.1 apply to every PC screen; the phone
is a remote whose commands the server checks against an allow-list ([Spec 30](30_MOBILE_REMOTE.md)
section 4); the live guard lives only in the connector service ([Spec 33](33_LIVE_CONNECTORS.md) D8).

## 12. Platforms and features

### 12.1 The four platforms

| Platform | App | Reaches the PC through | Width | Input |
|---|---|---|---|---|
| Desktop | `apps/desktop`: the web build in a native window | the allow-listed `vth` argv it spawns ([Spec 28](28_CLI_CORE_AND_CLIENTS.md) section 5) | any window size | pointer and keyboard |
| Web | the web build in a browser on the PC (`vth ui`, `vth serve`) | the gateway on loopback | any window size | pointer and keyboard |
| Tablet | `apps/mobile` on a screen 700 points wide or wider | the gateway in remote mode, `mobile` scope | 700 points and up | touch, sometimes a keyboard |
| Phone | `apps/mobile` on a screen below 700 points | the same | 320 to 699 points | touch |

**The feature set follows the app; the layout follows the width** ([D-107](24_DECISIONS_AND_OPEN_QUESTIONS.md)).
Desktop and web are one build with one feature set and one layout. A narrow browser window keeps the
PC feature set and changes only its layout (section 14.6). The tablet has the phone's feature set on
a larger layout (section 15). "PC" below means desktop and web together.

### 12.2 Feature table

**Yes** is the full feature, **View** is reading only, **No** is absent. The tablet and phone columns
never grant more than the `mobile` scope allows ([Spec 30](30_MOBILE_REMOTE.md) section 4.1, with
the amendments of [Spec 31](31_BOT_MODE.md) section 9.1 and [Spec 32](32_BOT_ORGANIZATION_AND_SCHEDULES.md)
section 11.1); the new phone commands are the live halt of row 16
([D-111](24_DECISIONS_AND_OPEN_QUESTIONS.md)) and the two alerts commands of row 42
([D-118](24_DECISIONS_AND_OPEN_QUESTIONS.md)).

| # | Feature | Desktop | Web | Tablet | Phone | Reason |
|---|---|---|---|---|---|---|
| 1 | Overview: counts, recent runs, paper and live state | Yes | Yes | Yes | Yes | Everyone needs the state at a glance; it only reads |
| 2 | Alpha library and alpha detail (metrics, parameters, source) | Yes | Yes | View | View | Reading an alpha and its results away from the PC is useful and cheap |
| 3 | Alpha pool (correlations of many alphas) | Yes | Yes | No | No | It computes over many runs; `alphas pool` is refused for the phone |
| 4 | Alpha Studio, new alpha, lint, validate | Yes | Yes | No | No | Writing code needs the editor, a keyboard and the PC's files; authoring is a phone non-goal |
| 5 | Start a backtest, compare, check or optimization | Yes | Yes | No | No | Heavy work starts where its cost is seen, at the PC |
| 6 | Runs list, run detail, equity and drawdown, optimization steps | Yes | Yes | Yes | Yes | The most-read result; the payloads are small (`runs series --max-points`) |
| 7 | Compare runs on one chart | Yes, up to 6 | Yes, up to 6 | Yes, up to 6 | Yes, up to 3 | Three lines are the most a phone chart shows readably |
| 8 | Datasets: one list, downloaded or not, and the detail with its Table and Chart views (SQL is row 44), each with its venue and bar size | Yes | Yes | View | View | Reads are small and explain a run; the venue says whose prices a run used; the app keeps its list and detail ([Spec 30](30_MOBILE_REMOTE.md) section 6.10.7) and shows no row that is not downloaded |
| 9 | Dataset download, refresh, import, export, merge, delete | Yes | Yes | No | No | They call vendors or change data at the PC |
| 10 | OHLCV store screen: removed ([D-122](24_DECISIONS_AND_OPEN_QUESTIONS.md)) | No | No | No | No | Data has one concept, the dataset ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 14.3); the `ohlcv` commands stay for panels, the alpha's data step and the bots |
| 11 | Profiles: list and rules in plain words | Yes | Yes | No | No | A profile matters when a run is set up, which is PC work; the run detail already names its profile, and the phone's two profile reads stay unused, as today ([Spec 30](30_MOBILE_REMOTE.md) section 4.3) |
| 12 | Profile editor and validator | Yes | Yes | No | No | `profiles validate` reads a path; editing needs the PC |
| 13 | Paper: status, equity, positions, fills, decisions, events | Yes | Yes | Yes | Yes | Watching paper trading is the phone's main job |
| 14 | Paper: pause, resume, stop, stop and flatten | Yes | Yes | Yes | Yes | Control from anywhere, each behind a confirmation |
| 15 | Paper: start | Yes | Yes | No | No | Starting needs the alpha, data and profile on the PC |
| 16 | Live: halt one account (emergency stop) | Yes | Yes | Yes | Yes | Stopping only lowers risk, and the person who must stop is often away from the PC; resume stays at the PC |
| 17 | Connectors: sandbox and live connectors, accounts with their Sandbox or Live badge, balances, orders, fills, doctor, drift report | Yes | Yes | View | View | A person away from the PC sees what a live account holds and did (the eight reads of CCR PHN-01), and whether an account is test money or real money |
| 18 | Connector add (a sandbox or a live connector, [Spec 34](34_SANDBOX_LIVE_SPLIT.md) section 12), auth, enable, caps, resume, remove | Yes | Yes | No | No | Secrets and money limits are entered only at the PC |
| 19 | Order ticket (submit, cancel), live run, executions | Yes | Yes | No | No | No order entry on a phone ([Spec 33](33_LIVE_CONNECTORS.md) section 1) |
| 20 | Bots: list, departments, profile | Yes | Yes | View | View | Reads that explain who answers in chat |
| 21 | Bot files, memory editing, skills, settings popup, templates | Yes | Yes | No | No | Profile files are edited in the editor of [Spec 39](39_BOT_DOCK.md) section 8 |
| 22 | Schedules: list, runs, pause, resume, run now | Yes | Yes | Yes | Yes | Allowed for the phone by [Spec 32](32_BOT_ORGANIZATION_AND_SCHEDULES.md) section 11.1 |
| 23 | Schedules: add, edit, delete | Yes | Yes | No | No | Refused for the phone by the same section |
| 24 | Chat with a bot (the Bot Dock) | Yes, dock | Yes, dock | Yes, side panel from 1 100 pt, else Chat tab | Yes, Chat tab | Asking is the phone's other main job |
| 25 | Send the page as context with a message | Yes | Yes | No | No | The phone's `chat send` takes no `--context-url` |
| 26 | Chat sessions: new, rename, delete, search | Yes | Yes | Yes | Yes | Allowed for the phone |
| 27 | Harness configuration | Yes | Yes | No | No | Its `extra_args` run code on the PC (M-9 of Spec 30) |
| 28 | Jobs list: progress and cancel | Yes | Yes | No | No | Jobs are work the PC started; the phone starts none |
| 29 | Plugins list | Yes | Yes | No | No | Plugins change the code that places orders and are managed at the PC's terminal ([D-101](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| 30 | Export keys and acting over MCP (Connections) | Yes | Yes | No | No | A phone never creates or sees export keys ([Spec 38](38_LIVE_EXPORT.md) section 2.5) |
| 31 | Devices: pair a phone, list, revoke | Yes | Yes | No | No | Pairing starts at the PC the phone will trust ([Spec 30](30_MOBILE_REMOTE.md) section 12) |
| 32 | Pair with a PC, unpair this phone | No | No | Yes | Yes | The app side of pairing |
| 33 | Update the PC: check and install | Yes | Yes | Yes | Yes | The newest published release only (CCR PHN-01) |
| 34 | Settings: theme and language | Yes | Yes | Yes | Yes | Display choices belong to each device |
| 35 | Setup: choose the `vth` program and the home | Yes | No | No | No | Only the desktop app starts `vth` itself; the web is served by a running `vth` |
| 36 | Jobs list, command palette, shortcuts (the tabs and panes were removed by [D-121](24_DECISIONS_AND_OPEN_QUESTIONS.md), the bottom panel by [D-127](24_DECISIONS_AND_OPEN_QUESTIONS.md)) | Yes | Yes | No | No | They need a pointer, a keyboard and width; the app uses list and detail instead (section 15) |
| 37 | Tutorial | Yes | Yes | No | No | It teaches the PC workflow |
| 38 | Generate examples: alphas, data, runs, an optimization and bots ([Spec 18](18_AGENT_SKILL_AND_SETUP.md) section 8) | Yes | Yes | No | No | It runs backtests and optimizations and creates bots on the PC, which is heavy work that starts at the PC; the app's empty Home says where to do it |
| 39 | Book backtest: set up legs on several profiles and start it ([Spec 10](10_BACKTEST_ENGINE.md) section 13) | Yes | Yes | No | No | Choosing profiles, datasets, alphas and limits is authoring; the form picks profiles and never defines one |
| 40 | Book results: the book and each leg side by side, rolls and margin events, the realized hedge ratio | Yes | Yes | Yes | Yes | They are part of the run detail, which every platform reads |
| 41 | Account center: every venue in two groups (stock brokers, crypto exchanges), each Connected or Not connected, with its sandbox and live connectors, its accounts, its capabilities and its market data | Yes | Yes | View | View | It reads the two connector lists the phone may already call; adding an account stays at the PC (row 18) |
| 42 | Alerts: the list, the unread badge, open and mark read | Yes | Yes | Yes | Yes | The PC records what happened; a person away from it learns it the next time they open the app, and marking read changes nothing else ([Spec 30](30_MOBILE_REMOTE.md) section 14) |
| 43 | Push notifications of alerts to a closed app | No | No | No | No | Later ([D-118](24_DECISIONS_AND_OPEN_QUESTIONS.md)): a push needs a relay outside the PC. The desktop's system notification (12.4) is local and needs the app running |
| 44 | SQL over one dataset: the read-only box ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 13) | Yes | Yes | No | No | Writing SQL needs a keyboard; `data sql` is not in the `mobile` allow-list, and a query costs the PC's CPU and memory |
| 45 | Data cache: memory used, the budget, the entries; set the budget and the SQL limits; clear | Yes | Yes | No | No | It is the PC's memory, and a setting of the PC |
| 46 | One metrics line: return, Sharpe, MDD, fee rate and turnover, win rate (section 17.5) | Yes | Yes | Yes | Yes | Every result reads the same way on every device |
| 47 | The value under the pointer on every chart (section 17.4) | Yes | Yes | Yes, press and hold | Yes, press and hold | A chart that hides its values cannot be checked |
| 48 | Three top-level items and the system menu; an address for every view (sections 13.1 and 13.2) | Yes | Yes | Yes, three items | Yes, three items | One way to find things on every device; where each screen sits is pending the design round ([Q-30](24_DECISIONS_AND_OPEN_QUESTIONS.md)), and the app sends no page context (row 25) |
| 49 | Strategies: the list, a version's results, members and versions, where each version runs, compare two versions ([Spec 40](40_STRATEGIES.md)) | Yes | Yes | No | No | A strategy is read where it is built and assigned; the account and paper rows already tell a person away from the PC which version runs (row 52) |
| 50 | Strategy builder: candidates, correlation, combine, results, the look at the holdout, save; reproduce and refit | Yes | Yes | No | No | It runs a backtest per candidate and a walk-forward: heavy work that starts at the PC (row 5) |
| 51 | Switch an account's version, roll back, unassign, each with its gates | Yes | Yes | No | No | It changes what an account trades, and the phone only halts ([D-111](24_DECISIONS_AND_OPEN_QUESTIONS.md)); `strategies assign` is not in the `mobile` scope |
| 52 | The version an account or a paper session runs, on their rows | Yes | Yes | Yes | Yes | It comes inside `connectors accounts` and `paper status`, which the phone already reads: no new phone command |

### 12.3 PC only

Everything the table marks No for the tablet and the phone stays on the PC: writing alphas, starting
heavy work, changing data, the OHLCV store, profiles, starting paper trading, connector
setup, credentials and caps, resuming a halted account, order entry and live runs, editing bots and
schedules, page context, harness configuration, the jobs panel, plugins, export keys and acting,
pairing codes and device revocation, the tutorial, generating examples, setting up a book, building,
saving and assigning strategies, and the workspace tools of section 14. Setup is in the desktop app
only (12.4).

### 12.4 Desktop app only

Desktop and web are the same UI. The desktop app adds only what a browser cannot do:

| Feature | Why only desktop | State |
|---|---|---|
| Runs `vth` directly, with no server port and no browser | The app spawns the allow-listed argv ([Spec 28](28_CLI_CORE_AND_CLIENTS.md) section 5) | Built |
| Setup: choose the `vth` program and the home (`/setup`) | Only the app starts `vth` itself (`app_status`, `app_set_config` in `web/src/api/desktop.ts`) | Built |
| Native open and save dialogs for alpha files, profile YAML and exports | A browser can only upload and download; the app already depends on `tauri-plugin-dialog` | Planned |
| A system notification for each new alert of severity `warning` or `critical` (section 18.34), such as a halted live account, a paper session ended by an error or a failed run | A browser tab may be closed or asleep; the web shows the same alert as an in-page toast | Planned |

## 13. Information architecture

### 13.1 Top-level navigation

Top-level navigation has three items on every platform: **Home**, **Research** (research and data
together) and **Bots** ([D-121](24_DECISIONS_AND_OPEN_QUESTIONS.md)). System items sit in one menu at
the bottom left of the PC window. Every screen of 13.3 sits under one of the three items, in the system
menu or outside the shell. The design round of 2026-12-07 placed them
([D-127](24_DECISIONS_AND_OPEN_QUESTIONS.md); [Q-30](24_DECISIONS_AND_OPEN_QUESTIONS.md) answered).
A screen keeps its address wherever it sits (13.2).

| Under | Screens, in this order |
|---|---|
| Home | Overview (S-03), Paper (S-17), Accounts: the account center (S-18) with the account detail (S-19) and the order ticket (S-20), Alerts (S-37), Generate examples (S-35) |
| Research | Alphas: the library (S-04) with the detail (S-05), the pool (S-06) and Alpha Studio (S-07); Runs (S-08) with the detail (S-09), Compare (S-10) and the book backtest (S-36); Optimize (S-11); Data: the datasets (S-12), the explorer (S-13) and the download form (S-14); Profiles (S-16) |
| Bots | Bots (S-21) with the bot detail (S-22), Chat (S-24), Schedules (S-23) |
| System menu | Settings with its data section (S-31, S-38), Devices (S-29), Connections (S-28), Plugins (S-27), Tutorial (S-33), Command palette (S-34), Theme (Auto, Light, Dark), Update (shown when one is available; it opens Settings) |
| Outside the shell | Setup (S-32, `/setup`, the first run on the PC), Pair (S-30, the phone and the tablet) |

- **Strategies has no place yet.** The next design round places Strategies (S-39 to S-42). Until then
  its screens open from their addresses (13.2) and from the command palette.
- **Halt stays in the top bar, on Home and on the account.** All three send `connectors halt KEY`
  after the confirmation sheet of 18.19 ([D-111](24_DECISIONS_AND_OPEN_QUESTIONS.md)), and each offers
  Halt for an account that is not halted yet (`can_halt`, 18.19): the top bar for every account in
  status `live`, the Home's live card and the account detail for every account they show.
- **The shell** (section 14): a top bar, a left sidebar with the three items and the bots, the main
  view and the Bot Dock. The jobs list, the alerts bell and Halt are in the top bar. The bottom panel
  and the status bar are gone.
- Profiles (S-16) is the screen of the market profiles, "for backtesting"; it is not a bot's profile.
- The tablet and the phone show the same three items and the menu, with the screens the app has
  (section 15): Optimize and Profiles are PC only, and Accounts appears once an account exists.
- The names of the design's data contract are settled in 13.4.

> The six groups of the earlier plan (Home, Research, Data, Trading, Bots, System; D-106) are replaced
> by these three items and the menu.

### 13.2 Addresses

Opening a view changes the address, its path and its query string; it never opens a tab
([D-121](24_DECISIONS_AND_OPEN_QUESTIONS.md)). The address is the whole state of the view: reloading
it, opening it in another window or coming back to it shows the same view. Back and forward move
through the addresses visited: the browser's history, and the same history in the desktop app.

- **Path**: the screen and the object, as in 13.3, such as `/datasets/majors_60m` and
  `/runs/r_67341871`. A path does not name its top-level item: the item comes from the table of 13.1,
  so a screen keeps its address wherever the design round places it, and no link, bookmark or
  page-context route changes with the placement. Every address of today stays or redirects (below).
- **Query string**: the state of the view: its view key, filters, sort, page, period, symbol and SQL
  text. A screen with several views names the one shown with `view` (`/alphas?view=pool`,
  `/datasets/<id>?view=sql`). Keys are lowercase; a list is comma-separated; a filter is
  `filter=<column>:<op>:<value>`, one key per filter, with the operators of
  [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 5. A sort is `sort=<column>`, smallest
  first, and `dir=desc` turns it. These keys are the ones the page context reads
  ([Spec 39](39_BOT_DOCK.md) section 9.8): a screen uses them and no other name for the same state
  (13.4).
- **Nothing secret in an address.** The one private key today is `account`
  (`/connectors?account=<connector>:<account>`, S-19): it stays in the address and is removed before the
  address goes to the chat.
- **Length**: at most 8,000 characters. A view whose state would be longer keeps the rest in the page
  and leaves it out of the address. The SQL box's 2,000 characters fit.
- **To the chat**: the address goes with a message as its page context
  ([Spec 39](39_BOT_DOCK.md) section 9.8).
- New addresses of the earlier plan stay: `/alerts`, `/devices`, `/settings`, `/runs/book` and
  `/connectors?account=<connector>:<account>`. Generate examples gets `/examples` (S-35).

The dataset addresses (Research, S-12 to S-14):

| Address | View |
|---|---|
| `/datasets` | the list (18.12); query: `state`, `venue`, `interval`, `kind`, `q` (search), `sort` |
| `/datasets/<id>` | the Table view (18.13); query: `symbols`, `from`, `to`, `columns`, `filter`, `sort`, `page` |
| `/datasets/<id>?view=chart` | the Chart view; query: `symbol`, `from`, `to` |
| `/datasets/<id>?view=sql` | the SQL view; query: `sql`, `page` |
| `/datasets/download` | the download form (S-14); query: `source`, `market`, `interval` from a row not downloaded |

For example, `/datasets/majors_60m?view=sql&sql=SELECT%20symbol%2C%20count(*)%20FROM%20data%20GROUP%20BY%20symbol`.
`/ohlcv` redirects to `/datasets?state=downloaded` ([D-122](24_DECISIONS_AND_OPEN_QUESTIONS.md)).

The strategy addresses (planned, [Spec 40](40_STRATEGIES.md), S-39 to S-42):

| Address | View |
|---|---|
| `/strategies` | the list (18.36); query: `q`, `sort` |
| `/strategies/new` | the builder (18.37); query: `step` (`candidates`, `correlation`, `combine`, `results`), `dataset`, `profile`, `candidates`, `fit` (the fit run of the results step) |
| `/strategies/<name>` | the detail (18.38); query: `version` (the newest when absent), `view` (`results`, `members`, `versions`, `runs`), `compare` (the other version of Compare) |
| `assign` on an account detail or on a strategy's `runs` view | the switch dialog (18.39) over that view: `assign=crypto_core%403`, `assign=rollback` or `assign=none` (unassign) |

The builder's settings stay in the page: the address keeps the step, the dataset, the profile, the
candidates and the fit run, and the fit run holds the rest. A switch dialog over a strategy names its
account with the `account` key, which stays private as above.

### 13.3 Screen list

D desktop, W web, T tablet, P phone. The data column names the section that holds the screen's data.

| Id | Screen | PC address | App route (tablet, phone) | Platforms | Data |
|---|---|---|---|---|---|
| S-01 | Workspace shell: the top bar, the sidebar with the three items and the bots, the system menu, the main view | every address except `/setup` | - | D W | 18.1 |
| S-02 | App shell: the three items and the menu (tab bar or rail), connection banner | - | `/(tabs)` | T P | 18.2 |
| S-03 | Overview (PC) and Home (app) | `/` | `/(tabs)/index` | D W T P | 18.3 |
| S-04 | Alpha library | `/alphas` | `/alphas` | D W T P | 18.4 |
| S-05 | Alpha detail | the dialog of `/alphas` | `/alphas/[name]` | D W T P | 18.5 |
| S-06 | Alpha pool | `/alphas?view=pool` | - | D W | 18.6 |
| S-07 | Alpha Studio and New alpha | `/alphas/:name`, `/alphas/new` | - | D W | 18.7 |
| S-08 | Runs | `/runs` | `/(tabs)/runs` | D W T P | 18.8 |
| S-09 | Run detail | `/runs/:id` | `/(tabs)/runs/[id]` | D W T P | 18.9 |
| S-10 | Compare runs | the Compare dialog of `/runs` | `/(tabs)/runs/compare` | D W T P | 18.10 |
| S-11 | Optimize | `/optimize`, `/optimize/:id` | - | D W | 18.11 |
| S-12 | Datasets: one list, downloaded or not | `/datasets` | `/datasets` | D W T P | 18.12 |
| S-13 | Dataset detail: Table, Chart and SQL views (SQL on the PC only) | `/datasets/:id` | `/datasets/[id]` | D W T P | 18.13 |
| S-14 | Download data | `/datasets/download` | - | D W | 18.14 |
| S-15 | OHLCV store: removed ([D-122](24_DECISIONS_AND_OPEN_QUESTIONS.md)); its venues are rows of S-12 | - | - | - | 18.15 |
| S-16 | Profiles | `/profiles` | - | D W | 18.16 |
| S-17 | Paper | `/paper` | `/(tabs)/paper` | D W T P | 18.17 |
| S-18 | Account center: venues in two groups, Connected or Not connected, their connectors and accounts | `/connectors` | `/(tabs)/connectors` | D W T P | 18.18 |
| S-19 | Account detail with halt | `/connectors?account=<key>` | the account pane of `/(tabs)/connectors` | D W T P | 18.19 |
| S-20 | Order ticket | a pane of `/connectors?account=<key>` | - | D W | 18.20 |
| S-21 | Bots | `/bots` | `/(tabs)/bots` | D W T P | 18.21 |
| S-22 | Bot workspace (PC) and bot view (app) | `/bots/:id` | `/(tabs)/bots/[id]` | D W T P | 18.22 |
| S-23 | Schedules | `/bots/schedules` | `/(tabs)/bots/[id]/schedules` | D W T P | 18.23 |
| S-24 | Chat | `/chat` | `/(tabs)/chat`, `/(tabs)/chat/[session]` | D W T P | 18.24 |
| S-25 | Bot Dock | the right panel | the chat side panel (tablet, 1 100 pt and up) | D W T | [Spec 39](39_BOT_DOCK.md) section 9 |
| S-26 | Jobs list | the list under Jobs in the top bar | - | D W | 18.25 |
| S-27 | Plugins | `/plugins` | - | D W | 18.26 |
| S-28 | Connections (export keys, acting) | `/connections` | - | D W | 18.27 |
| S-29 | Devices | `/devices` | - | D W | [Spec 30](30_MOBILE_REMOTE.md) section 12.7 |
| S-30 | Pair | - | `/pair` | T P | [Spec 30](30_MOBILE_REMOTE.md) section 12.8 |
| S-31 | Settings and update | `/settings` | `/(tabs)/settings` | D W T P | 18.28 |
| S-32 | Setup | `/setup` | - | D | 18.29 |
| S-33 | Tutorial | `/tutorial` | - | D W | 18.30 |
| S-34 | Command palette | an overlay over every view | - | D W | 18.31 |
| S-35 | Generate examples: the action, its confirmation and its progress | `/examples`, from the Overview empty state and the palette | - (the app's Home says "On the PC") | D W | 18.32 |
| S-36 | Book backtest form | `/runs/book` | - | D W | 18.33 |
| S-37 | Alerts: the list, the top bar's bell and the Overview card | `/alerts` | `/alerts`, from the bell on Home (phone) or at the top of the rail (tablet) | D W T P | 18.34 |
| S-38 | Data settings and cache: memory used, the budget, the entries, the SQL limits | `/settings?section=data` | - | D W | 18.35 |
| S-39 | Strategies: every strategy, its newest version and where its versions run | `/strategies` | - | D W | 18.36 |
| S-40 | Strategy builder: candidates, correlation, combine, results, save | `/strategies/new` | - | D W | 18.37 |
| S-41 | Strategy detail and versions | `/strategies/:name` | - | D W | 18.38 |
| S-42 | Switch an account's version | a dialog over S-19 or S-41 (`assign` in the query) | - | D W | 18.39 |

### 13.4 Names settled after the design round

The design round of 2026-12-07 drew its screens on a data contract of its own and marked each field
no spec had. Each one is settled here against the specs ([D-127](24_DECISIONS_AND_OPEN_QUESTIONS.md)):
**added** (the spec gains it, under the name given), **renamed** (the spec's name replaces the
design's), **rejected** (not served; the row says what the screen does instead) or **holds** (the spec
has it already, under that name). The name in the third column wins. A gap of the design's contract
that this table does not list is read the same way: the schema of section 18 wins, and a field it
lacks is not served until a spec adds it.

| Area | The design assumed | The spec's name, which wins | Outcome | Where |
|---|---|---|---|---|
| Datasets | a `catalog` beside `items` (`CatalogEntry`) | one list: rows of `items` in state `not_downloaded`, id `<source>:<market>:<bar size>`, with `download {source, market, interval}` (`data list --all`) | renamed | 18.12, Spec 27 section 14.1 |
| Datasets | a catalog entry's estimates: `symbols`, `start`, `end`, `rows`, `size_bytes`, `columns`, `description` | none: `data list --all` reads no network, so these are null or empty on a row not downloaded; the download form asks the source for its symbols (`sources symbols`), and every dataset has the seven columns of Spec 27 section 10.2 | rejected | 18.12, 18.14 |
| Datasets | a detail page of a row not downloaded (`DatasetPage` with `downloaded: false`) | none: Download opens the form, `/datasets/download?source=...&market=...&interval=...` | rejected | 18.14 |
| Datasets | `update_available` | none: the list reads no network; a row shows its last bar (`end`) and Refresh when `refreshable` | rejected | 18.12 |
| Datasets | `failure` | `error`, with the state `failed` | renamed | 18.12 |
| Datasets | `job` of a catalog entry | `job` of the row, as on a downloaded row | holds | 18.12 |
| Datasets | `MemoryEstimate {columns, bytes}`, rows x columns x 8 | `memory_bytes`, by the rule of Spec 27 section 12.4: `rows x (8 x (1 + numeric columns) + 64)`, 112 bytes a row for the seven columns; `columns` is not served | renamed | 18.12, 18.13 |
| Datasets | the memory on the detail | `memory_bytes` and `cached` on `data show`, as on a list row | added | 18.13, Spec 27 section 14.1 |
| Datasets | filters, a sort and `matched` on `data preview` (`PreviewQuery`, `PreviewPage`) | `data query` of the Table view: `--filters JSON --sort C [--desc] --offset O --limit 50`; `matched` is `total` (the rows that hold every filter, before paging); the dataset's own `total` is `rows` of `data show`; `columns` (`ColumnInfo[]`) is `columns` (names) and `dtypes` | renamed | 18.13 |
| Datasets | the filter operators `gte`, `lte`, `from`, `to`; `sort.asc` | `ge`, `le`; the period as `--from` and `--to`, and `between` on any other column; `sort.desc` | renamed | 18.13, Spec 27 section 5 |
| Datasets | `SqlRequest {sql, limit}` with 500 rows, over a table named by the dataset id | `data sql ID TEXT --offset O --limit 100` over the table `data`, at most 1,000 rows a call (`limits.max_rows`) | renamed | 18.13, Spec 27 section 13 |
| Datasets | `SqlResult {columns, rows, truncated, elapsed_ms}`, a column with `dtype` | `vt.data.sql.v1`: `columns` with `name` and `type`, `rows`, `more` for `truncated`, `elapsed_ms`, and `offset`, `limit`, `truncated_cells`, `limits` | renamed | Spec 27 section 13.4 |
| Datasets | the codes `SQL_READ_ONLY` and `SQL_ERROR`, with a problem on `line` | one code, `SQL_ERROR`, with `details.reason`: `not_select` for a write, `syntax` (the engine's first line), `forbidden`, `timeout`, `memory`, `too_long`; no line field | renamed; the line rejected | Spec 27 section 13.4 |
| Datasets | `MergeRequest {inputs, mode, prefer, rename_map, name}` | `datasets`, `mode`, `prefer`, `rename_map`, `save_as` (`data merge A B --mode --prefer --rename DATASET:PREFIX_ --save-as`) | renamed | 18.13, Spec 27 section 5 |
| Datasets | `MergePreview {name, rows, symbols, first, last}` | `vt.data.merge.v1`: `columns`, `dtypes`, `rows`, `total`, `summary {rows, columns, symbols, start, end}`, `conflicts`, `saved` (null on a preview); `first` and `last` are `summary.start` and `summary.end` | renamed | 18.13 |
| Datasets | the refusal of a union of two venues | `CONFIG_ERROR` with the sentence of Spec 27 section 10.4 | holds | 18.13 |
| Datasets | `remove(ids)`, all or none, answering `{removed, removed_bytes}` | `data delete ID` answering `{deleted}`, one dataset a call: the screen deletes the ticked rows one by one, then lists those deleted and the first error; `removed_bytes` is not served | renamed; the batch rejected | 18.12 |
| Datasets | the bars of a deleted dataset | "Also remove its bars from the store", off by default: `ohlcv delete` for its source, market and symbols | holds | Spec 27 section 14.3 |
| Datasets | `ImportRequest {file, name, source, market}`, answering a list row | `data import FILE --id ID [--source S] [--market M]`, or `-` with `--filename` and `--base64` from a browser; `name` is `--id`; the answer is the dataset's facts (`vt.data.import.v1`), and the list loads again | renamed | 18.14, Spec 27 section 10.4 |
| Datasets | `PanelRequest {inputs, interval, align_to, tolerance_hours, rename_map, name}` (Combine) | `ohlcv panel --selection JSON [--save-as NAME]`: `inputs` becomes the `instruments`, `sources` and `markets` of the picked `venue` datasets, with `interval`, `align_to` and `tolerance_hours`; `name` is `save_as`. An import, a sample or a panel cannot be picked: its bars are not in the store under its venue | renamed | 18.12, Spec 27 section 6a |
| Datasets | `rename_map` on a panel | none: the store refuses one name from two venues in a panel; Merge renames | rejected | Spec 27 sections 6a and 10.4 |
| Datasets | `PanelPreview {name, interval, align_to, rows, first, last, instruments}`, an instrument with `dataset`, `stored`, `how`, `rows`, `oldest_age_s` | `vt.ohlcv.panel.v1`: `columns`, `dtypes`, `rows`, `total` (the panel's rows), `interval`, `instruments`, `saved`; an instrument has `instrument`, `source`, `market`, `read_at` (for `stored`), `rows`, `first`, `last`, `panel_rows` (for its `rows`) and `clock`, `resampled`, `stamped` (for `how`). `dataset` is the picked dataset of that source and market; `oldest_age_s` is not served (each row has `age_s`) | renamed | 18.12 |
| Memory | `MemoryInfo.budget_mb` | `cache_budget_mb` in the settings (`data cache set --budget-mb N`), `budget_bytes` in the status | renamed | 18.35, Spec 27 section 12.7 |
| Memory | `default_mb`, `min_mb`, `max_mb`, and a range of 64 MB to 16 GB | none: the default is 500 MB and the range 0 to 65,536 MB, fixed, where 0 turns the cache off; `budget_from` says whether the value is the default, and a refusal carries `min` and `max` in `details` | rejected; the spec's range wins | Spec 27 sections 12.5 and 12.7 |
| Memory | `total_mb`, the PC's memory | `machine_bytes`: the machine's memory as the operating system reports it, else null (the figure behind the warning of Spec 27 section 12.5); `total_bytes` stays the sum of the caches | added | 18.35, Spec 27 section 12.7 |
| Memory | `held`, least recently used first | `processes[].entries`, one list per process, most recently used first; the screen reverses it to show the order of eviction | renamed | 18.35 |
| Memory | `too_big`, a list | `too_large`, a count per process; a dataset larger than the budget is one whose `memory_bytes` (18.12) is above `budget_bytes`, and its run's notice names it | renamed; the list rejected | 18.35, Spec 27 section 12.5 |
| Memory | `CachedDataset {dataset_id, rows, columns, bytes, last_used_at}` | `CacheEntry {dataset, fingerprint, symbols, rows, bytes, first, last, hits, last_used}`; `columns` is not served | renamed | Spec 27 section 12.7 |
| Memory | `setMemoryBudget(mb)` | `data cache set --budget-mb N`; a lower budget evicts at once | renamed | Spec 27 section 12.7 |
| Memory | `dropCached(id)`, or all with null | `data cache clear`, the whole cache of the process that answers; one dataset is not dropped by hand: it leaves when the budget needs room or when its file changes | renamed; one dataset rejected | Spec 27 sections 12.3 and 12.7 |
| Memory | the memory on the phone and the tablet, read only | none: S-38 is PC only, and no `data cache` command is in the phone's allow-list | rejected | 13.3, Spec 27 section 12.7 |
| Memory | 1 MB is 1,000,000 bytes | the same | holds | Spec 27 section 12.4 |
| Profiles | `kind` | `kind`: `spot`, `stock` or `future`, default `spot` (planned); `profiles list` and `show` also gain `profile_hash` | holds | 18.16, Spec 07 section 10.2 |
| Profiles | `settlement_days`, read as 0 when absent | `settlement_days`, for `stock` only (0 to 5, required there); null for `spot` and `future`, shown as "-", never as 0 | holds; the 0 rejected | 18.16, Spec 07 section 10.2 |
| Profiles | `slippage_bps` on a profile | none: slippage is a backtest setting (`slippage_bps`, default 5.0); the worked round-trip cost uses it and says "backtest slippage, 5 bps" | rejected | 18.16, Spec 10 section 3 |
| Metrics | `fee_rate`, `turnover`, `win_rate` and `round_trips` on run rows, books, legs, optimization steps and Compare | the same keys of `metrics`; `fee_rate` is fees paid over the starting cash | holds | 17.5 |
| Metrics | the paper session's figures | `metrics` in `paper status`: a `MetricsLine` over the session so far, or null | added | 18.17 |
| Metrics | the Home's equity line | `paper.curve`, the newest 60 rows of `paper table equity`, oldest first | added | 18.3 |
| Chat | `ChatWork`, a turn's time and steps | none: nothing stores what a turn did; while a turn streams, the client counts its time from `start` to `result` and shows the result's `usage` | rejected | 18.24, Spec 29 section 6 |
| Chat | `ChatNote`, a memory note written or a task handed on | none: the stream has no such event; a bot's writes are in `bots audit` | rejected | Spec 31 |
| Chat | whether a bot's chat takes a harness and a model | yes: `chat send --harness --model --reasoning`; a bot's new session takes them, else the bot's own (Spec 31), and an existing one changes as Spec 29 section 5.3 says; the PC shows the pickers on every session, the phone shows none | holds | 18.24 |
| Chat, shell | `workstation`, the PC's name | `server_name`: `server.name` of `remote status` (`serve --remote --name`, by default the host name); null while the remote server is off, and then the name is not shown | renamed | 18.1, 18.24 |
| Chat | `ChatAttachment`, things to attach | page context: the picked run's or dataset's address, sent with `--context-url`, one a message, on the PC only; the list is the newest rows of `runs list` and `data list` | renamed | 18.24, Spec 29 section 6.3 |
| Shell | `SidebarBot.running`, a turn runs | none as a field: no command says so; the sidebar marks a bot busy while this window streams a turn of it, as the dock does (`busy`) | rejected | 18.1, Spec 39 section 9.4 |
| Shell | `SidebarBot.activity`, what a bot is on | none: no command says it | rejected | 18.1 |
| Shell | `SidebarBot.automations` | `schedules`, from `bots schedules list` | renamed | 18.1 |
| Shell | `accounts` in the shell | `accounts`: key, environment and status of each row of `connectors accounts`, which the shell reads already | added | 18.1 |
| Shell | `onHalted`, an event when an account halts | none: the shell reads `connectors accounts` every 30 s and the alerts every 15 s; a halt sent from this window takes the account from its answer | rejected | 18.1 |
| Shell | the palette action `show_jobs`, in place of `toggle_panel` | `show_jobs`: the bottom panel is gone | renamed: the design's name wins | 18.31 |
| Shell | the palette actions `toggle_sidebar` and `halt_account` | the same; `halt_account` asks with the sheet of 18.19 | added | 18.31 |
| Shell | a palette entry's `id`, `group`, `keys`, `account`, `confirm`, and a list of recent entries | the same, kept by the client; the recent ids are kept in `vt-workspace` | added | 18.31 |
| Shell, Home | "can be halted" read from `status === "live"` | `can_halt`: an account that is not halted yet, whatever its status (a halt only stops orders, D-111) | renamed | 13.1, 18.19 |
| Home | `venues[].datasets`, in place of `series` | `datasets`: the downloaded datasets of each venue, from `data list`; `ohlcv catalog` stays for `counts.bars` | added: the design's name wins | 18.3 |
| Home | `paper.alpha` | `alpha`, from `session.alpha` of `paper status` | added | 18.3 |
| Addresses | `mode=sql`, `tab=pool`, `f=`, `status=` on the dataset list, `order=` | `view=sql`, `view=pool`, `filter=`, `state=`, `dir=` | renamed | 13.2 |

The OHLCV screen (S-15) is removed ([D-122](24_DECISIONS_AND_OPEN_QUESTIONS.md)); its parts go here:

| It had | Now | Where |
|---|---|---|
| its address, `/ohlcv` | redirects to `/datasets?state=downloaded`, not to the bare list | 13.2 |
| the store's totals | the list header: datasets downloaded, datasets not downloaded, and the size on disk (the sum of `size_bytes`), from `data list --all` | 18.12 |
| Sync a market | Refresh on a venue dataset (`data refresh ID`); `ohlcv sync` stays for the terminal and the bots | 18.12 |
| a panel built from series | Combine on the dataset list (`ohlcv panel`, above) | 18.12 |
| Delete series | Delete datasets, with "Also remove its bars from the store" | 18.12, Spec 27 section 14.3 |
| the coverage bar and the table of series | gone; `ohlcv catalog` stays for the Home's bar count, the terminal and the bots | 18.15 |

## 14. Layout rules (PC)

### 14.1 Regions

```
+-------------+-------------------------------------------------------------------+
| sidebar     | top bar: item's views . Jobs . paper . live, Halt . bell . Dock   |
|             +-------------------------------------------------+-----------------+
| Home        | the main view: one address                      | Bot Dock        |
| Research    |                                                 | (Spec 39        |
| Bots        |                                                 |  section 9)     |
|  a bot      |                                                 |                 |
|   chats     |                                                 |                 |
|   schedules |                                                 |                 |
| menu        |                                                 |                 |
+-------------+-------------------------------------------------+-----------------+
```

The drawing shows the regions only; how they look is the design round's
([D-127](24_DECISIONS_AND_OPEN_QUESTIONS.md)).

1. **The base is the Bot Dock layout** ([D-106](24_DECISIONS_AND_OPEN_QUESTIONS.md)): the sidebar on
   the left, the main area, the dock on the right ([Spec 26](26_PYTHON_API_AND_VITE_UI.md) section 9.2.2,
   [Spec 39](39_BOT_DOCK.md) section 9). The top bar and the main view live inside the main area;
   nothing moves the dock or the sidebar.
2. **The top bar** shows, left to right: the views of the current item as links (under Home:
   Overview, Paper, Accounts, Alerts), "Offline" while the server does not answer, **Jobs** with the
   number of running and queued jobs, which opens the jobs list (14.5), the paper state, each account
   in status `live` with **Halt** (13.1), the alerts bell with the unread count in the colour of the
   worst unread severity (18.34), and the Bot Dock button, with a dot while a turn runs in a hidden
   dock. An item opens its screen; its data is in section 18.1.
3. The view's address has a copy button in the top bar, because the desktop app shows no address
   otherwise. The design round of 2026-12-07 did not draw it; the next one does.

### 14.2 Navigation

- **The sidebar** holds the product's name, the three items of 13.1, the bots and, at the bottom,
  the system menu. It is 256 px wide and drags from 208 to 400 px; its button or Ctrl+B hides it.
  Its width, whether it shows and which groups are open are kept per device in `vt-sidebar` (14.7).
- A click on an item opens the last address visited under it (`vt-workspace`, section 18.1), or its
  first view: `/` for Home, `/alphas` for Research, `/bots` for Bots.
- Under Bots: each bot with its chats (the Home chat first, then the newest) and its schedules, each
  group folding away; a search over the bots, their chats and their schedules; and "+ New bot from
  template" ([Spec 39](39_BOT_DOCK.md) section 8.2).
- **The system menu** opens from the bottom left. Its header names the PC and the version
  ("workstation, vth 0.3.0"); its button carries a mark while an update or a pairing code waits.

### 14.3 Views, not tabs

> [D-121](24_DECISIONS_AND_OPEN_QUESTIONS.md) replaces the tabs of the earlier plan: a link or an item
> changes the address of the main view (13.2).

- A link opens in the main view. Ctrl-click or a middle click opens the address in a new browser
  window (web) or does nothing more than a click (desktop).
- Leaving Alpha Studio with unsaved code asks "Discard changes to `<alpha>`?".
- A view whose object no longer exists (a deleted run) shows the empty state of its screen with
  "This `<kind>` no longer exists", never an error page.

### 14.4 One main view

> [D-121](24_DECISIONS_AND_OPEN_QUESTIONS.md) replaces the two panes of the earlier plan.

- The main area shows one view. A screen with two parts lays them out inside its view (a list and its
  detail, a table and its chart, the SQL box and its result) and keeps their state in the query string.
- **The dock's page context is the address of the main view.**

### 14.5 The jobs list

- **Jobs** in the top bar opens the jobs list under it (18.25): each job with its label, state and
  progress, Cancel on a queued or running job, and Open when it has a link. Ctrl+J opens and closes
  it. Alpha Studio keeps its own Problems, Output and Result panel inside its view, as built
  ([Spec 26](26_PYTHON_API_AND_VITE_UI.md) section 9.3).
- **The status bar and the bottom panel are gone** ([D-127](24_DECISIONS_AND_OPEN_QUESTIONS.md)).
  Their items moved: the server state to "Offline" in the top bar; jobs to Jobs; paper, live accounts
  and alerts to the top bar; data in memory to the data section of Settings (S-38) only; paired
  devices to Devices in the system menu, marked while a pairing code is shown; update and theme to
  the system menu; language to Settings (S-31). The clock is gone, and so is a job's Output tab: a
  run's events show on its detail (S-09).

### 14.6 Narrow windows

| Main area width | Layout |
|---|---|
| 900 px and up | the sidebar, the main view, and the dock beside it |
| below 900 px | the sidebar is hidden until its button opens it over the page; the dock is a full-width sheet (as built); the top bar's items show their short form; a view with two parts shows one above the other |

The feature set never changes with the width (12.1).

### 14.7 Sessions

Two things are called sessions, and they are kept apart:

- **The workspace session**: the last address under each of the three items, and the palette's
  recent entries. Stored in `localStorage` key `vt-workspace` (section 18.1), read and written in
  try/catch like `vt-sidebar` and `vt-dock`, restored on load. It holds addresses and ids only, never
  data. `vt-sidebar` keeps the sidebar of 14.2 for this device.
- **Bot sessions**: the chat sessions of a bot in the dock (Home first), as built
  ([Spec 26](26_PYTHON_API_AND_VITE_UI.md) section 9.2.2, [Spec 39](39_BOT_DOCK.md) section 9).

### 14.8 Command palette and keys

| Keys (Ctrl on Windows and Linux, Cmd on macOS) | Action |
|---|---|
| Ctrl+K | Command palette (section 18.31) |
| Ctrl+J | Open or close the jobs list (14.5) |
| Ctrl+B | Show or hide the sidebar (14.2) |
| Alt+Left, Alt+Right (Cmd+[ and Cmd+] on macOS) | Back and forward: the browser's own keys, added to the desktop app |
| Ctrl+Enter | Run the query in the SQL view (18.13) |
| Ctrl+Shift+D | Show or hide the dock |

The keys are the same in the desktop app and the browser. None is a key the browser keeps for itself
(Ctrl+N, Ctrl+T, Ctrl+W, Ctrl+Tab and their Shift forms): a page cannot take those. The keys of the
earlier plan for tabs and panes (`Ctrl+\`, `Alt+W`, `Ctrl+1` to `Ctrl+9`) went with them
([D-121](24_DECISIONS_AND_OPEN_QUESTIONS.md)). A shortcut is matched on the physical key
(`KeyboardEvent.code`), so the macOS Option keys work although they type a character.

Every action also has a visible control; no feature is reachable by keys only. A workspace shortcut
never fires while the focus is in the code editor (its own keys of [Spec 26](26_PYTHON_API_AND_VITE_UI.md)
section 9.3 and its Ctrl+K chords win), a text field or the dock composer.

## 15. Layout rules (tablet and phone)

The app keeps its routes ([Spec 30](30_MOBILE_REMOTE.md) section 6.10). The width class decides the
layout; the feature set is the same on both (12.1).

| Width class | Width | Navigation | Content |
|---|---|---|---|
| Phone | below 700 pt | bottom tab bar (Home, Runs, Paper, Connectors when an account exists, Bots, Chat, Settings), as built | one column; a detail opens as a stacked screen |
| Tablet | 700 to 1 099 pt | a side rail with the same destinations replaces the tab bar | list and detail side by side (list 40 %); a list without detail shows two columns, as built |
| Tablet, wide | 1 100 pt and up | the side rail | list, detail, and the chat side panel on the right when it is open (Spec 39 section 9.3) |

- The current width decides, not the device: a phone turned to landscape 700 points wide or more
  gets the side rail and list and detail, with the same features. Rotating keeps the selected item
  and the scroll position.
- Touch targets are at least 44 by 44 points; no action needs hover; pull to refresh on every list.
- Paper stop, stop and flatten, and live halt ask for confirmation in a sheet that names the session or
  the account.
- Alerts open from a bell with the unread count: in the Home header on a phone, with the same badge
  on the Home tab, and at the top of the side rail on a tablet ([Spec 30](30_MOBILE_REMOTE.md) section
  14.9).
- A screen the phone may not open (a PC-only feature) is not shown; a link to one shows "Open this on
  the PC".
- **Three items** ([D-121](24_DECISIONS_AND_OPEN_QUESTIONS.md), placed by
  [D-127](24_DECISIONS_AND_OPEN_QUESTIONS.md)): the tab bar and the side rail become Home, Research and
  Bots, with a menu. Each item holds the screens of 13.1 that the app has: Paper, Accounts (once an
  account exists) and Alerts under Home; Alphas, Runs and Data under Research; Bots, Chat and Schedules
  under Bots; Settings and Theme, and Update when one is available, in the menu. The destinations of
  the table above stay until this is built.

## 16. Light and dark

- Three choices on every platform: **Auto** (follows the system, the default), **Light** and
  **Dark**. PC: `useThemePref` (as built); app: AsyncStorage `vt.theme` (as built).
- **One set of tokens for every platform** ([D-108](24_DECISIONS_AND_OPEN_QUESTIONS.md)). The names and
  values are those of `web/src/styles.css`; the app's `src/theme/tokens.ts` maps its names to the
  same values when the app's look is next changed, so the four platforms read as one product.

| Token | Use | Dark | Light |
|---|---|---|---|
| `bg` | window background | `#0b0e13` | `#f4f6fa` |
| `panel` | rail, dock, cards | `#11151c` | `#ffffff` |
| `panel-2` | nested surfaces, view header | `#171c26` | `#f0f3f8` |
| `hover` | hover and pressed rows | `#1b2230` | `#eaeff7` |
| `border` | lines | `#222a38` | `#dde3ee` |
| `text` | main text | `#e7eaf0` | `#151a24` |
| `muted` | secondary text | `#8c96a8` | `#5d6779` |
| `faint` | hints, disabled | `#5d6678` | `#8b95a8` |
| `accent` | focus, selection, links | `#6b9bff` | `#2e62d8` |
| `good` | gains, success, ready | `#34c47c` | `#0e9a58` |
| `bad` | losses, errors, halted | `#f26466` | `#d63c3f` |
| `warn` | warnings, needs attention | `#e9b350` | `#b9780b` |

- No colour literal in a component; charts read the tokens and are re-created when the theme changes
  (as built).
- A state is never shown by colour alone: a word or an icon goes with it (halted, live, failed).
- Text meets WCAG 2.1 AA contrast (4.5:1, large text and controls 3:1) in both themes; a new token
  pair is checked before it is used.
- Every screen is designed and reviewed in both themes, and the end-to-end screenshots run once per
  theme.

## 17. Screen states and the data contract

### 17.1 The four states

Every data screen is in exactly one state:

| State | When | Shows |
|---|---|---|
| `loading` | the first fetch runs and nothing is cached | a skeleton of the full layout (never a blank area); after 10 s, "Still working..." |
| `empty` | the command succeeded with no items | the screen's empty text and, on the PC, one primary action |
| `error` | the command failed | the error's `message` and `problems` verbatim and a Retry button; on the app, a refused command shows "Not available from the phone" ([Spec 30](30_MOBILE_REMOTE.md) section 6.8) |
| `full` | data to show | the screen |

A refresh never blanks data already shown: the old data stays, marked stale, until the new data
arrives (the rule of [Spec 30](30_MOBILE_REMOTE.md) section 6.8, now for the PC too). The app also
keeps its `offline` and `unreachable` banners (Spec 30 section 6.6).

### 17.2 Shared types

```ts
type ScreenStatus = "loading" | "empty" | "error" | "full";

interface ScreenState<T> {
  status: ScreenStatus;
  data: T | null;              // null while loading and in error without earlier data
  error: ErrorView | null;
  stale: boolean;              // a refresh is running or failed while old data is shown
  fetched_at: string | null;   // UTC ISO time of the data shown
}

interface ErrorView {
  code: string;                // the envelope's error.code, or the HTTP kind
  message: string;             // shown verbatim
  problems: { field: string; message: string }[];
  retryable: boolean;          // true for NETWORK, TIMEOUT, CONNECTOR_RATE_LIMITED and 5xx
  command: string | null;      // the command path, never its values ("runs show")
}
```

`ErrorView` comes from the envelope `{"ok": false, "schema": "vt.error.v1", "error": {"code",
"message", "details"}}` of [Spec 13](13_CLI.md), with `problems` from `details.problems` when
present, or from the HTTP error body of [Spec 26](26_PYTHON_API_AND_VITE_UI.md) section 7.

```json
{"status": "error", "data": null, "stale": false, "fetched_at": null,
 "error": {"code": "NOT_FOUND", "message": "run r_00000000 not found", "problems": [],
           "retryable": false, "command": "runs show"}}
```

### 17.3 How to read section 18

Each screen gives its **source** (the argv it sends and the schema of the answer), its **data** (the
fields the screen uses, as TypeScript; a field the screen does not use is not listed), a **full
example** (mock data for design, with numbers that are illustrative), its **empty text** and anything
special about its states. The empty example of a screen is its full example with every list empty;
its error example is an `ErrorView`. Where [Spec 30](30_MOBILE_REMOTE.md) section 6.10 already gives
the real output and type of a phone screen, the section points to it instead of copying it.

### 17.4 The value under the pointer

Every chart shows the values at the pointer ([D-123](24_DECISIONS_AND_OPEN_QUESTIONS.md)): equity and
drawdown, compared runs, price bars and volume, optimization steps, the statistics charts of a
dataset, a book's legs and paper equity, on every platform.

- **What shows**: a vertical line at the nearest point and a label with the point's time and, for
  every series drawn at that time, its name, its value and its unit, in the format of its axis and of
  17.5. A price bar shows open, high, low, close and volume.
- **Time**: the viewer's local time with its zone, and the UTC time on a second line ("10 Dec 2026
  15:00 ICT / 08:00 UTC"); the data is UTC ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 1.3).
- **A thinned series** (`runs series --max-points`, `data bars`): one point stands for a bucket of bars.
  The label shows the bucket's first and last time and "N bars", and for price bars the bucket's
  first open, highest high, lowest low, last close and summed volume, as `data bars` builds them.
- **A missing value** shows "-", with the reason when it is known ("no bar").
- **Pointer**: hover on the PC. Touch: press and hold; the label follows the finger and stays 2 s
  after it lifts. Keyboard: with the chart focused, Left and Right move one point, Home and End go to
  the ends, Escape hides the label. The label is also an `aria-live="polite"` text.
- **States**: a chart that is loading, empty or in error shows no pointer.

```ts
interface PointerValue {             // built by the client from the series it drew
  t: string;                         // the point's time, UTC: YYYY-MM-DDTHH:MM:SSZ
  t_last: string | null;             // the last time of a thinned bucket, else null
  bars: number | null;               // how many bars the bucket holds, else null
  values: { series: string; label: string; value: number | null;
            unit: "fraction" | "price" | "quantity" | "currency" | "ratio" | "count";
            currency: string | null }[];
}
```

```json
{"t": "2024-02-12T08:00:00Z", "t_last": "2024-02-12T15:00:00Z", "bars": 8,
 "values": [{"series": "r_67341871", "label": "mom_demo, lookback 24", "value": 11210.4, "unit": "currency", "currency": "USDT"},
            {"series": "r_5d1c2b3a", "label": "mom_demo, lookback 48", "value": 10874.9, "unit": "currency", "currency": "USDT"}]}
```

### 17.5 The metrics line

A result shows five items on one line, in this order, with one definition each
([D-123](24_DECISIONS_AND_OPEN_QUESTIONS.md)). The definitions are those of
[Spec 10](10_BACKTEST_ENGINE.md) section 5, and nowhere else; the tooltip of each item says it in
these words.

| Item | Keys of `metrics` | Definition | Shown as |
|---|---|---|---|
| Return | `total_return` | equity at the end over the starting cash, minus 1 | `+18.3 %` |
| Sharpe | `sharpe_ratio` | the mean daily return above the risk-free rate, over its standard deviation, times the square root of the profile's trading days per year | `1.42` |
| MDD | `max_drawdown` | the largest fall of equity from its running peak, as a negative fraction | `-9.1 %` |
| Fee rate / Turnover | `fee_rate`, `turnover` | fees paid over the starting cash; traded value per year over twice the mean equity | `0.42 % / 12.3x` |
| Win rate | `win_rate`, `round_trips` | the share of round trips whose realized PnL after fees is above zero | `54 % of 132` |

- **Where**: a row of Runs (S-08), the header of a run (S-09), each run of Compare (S-10), each step of
  Optimize (S-11; a train line and a test line), the newest run of an alpha (S-04, S-05), Overview's
  recent runs (S-03), a book and each of its legs (S-09), and the paper session so far (S-17, from
  `paper status`, planned). The same keys on every platform.
- **On a narrow phone** the line scrolls sideways; it never drops, shortens or renames an item.
- **A value that is `null`** shows "-", and the tooltip gives the reason: "Too short: fewer than 20
  daily returns" (Spec 10 section 5), "No trades", or "No round trips".
- **A pool is not a run.** The pool (S-06) computes its Sharpe on a 252-day year (Spec 10 section 5);
  it shows "Pool Sharpe (252-day year)" in its own block, never on this line.
- `runs list` and `runs show` carry the seven keys in every row's `metrics`; the build adds any that a
  row lacks today.

```ts
interface MetricsLine {              // read from run.metrics
  total_return: number | null;
  sharpe_ratio: number | null;
  max_drawdown: number | null;
  fee_rate: number | null;
  turnover: number | null;
  win_rate: number | null;
  round_trips: number | null;
}
```

```json
{"total_return": 0.1834, "sharpe_ratio": 1.42, "max_drawdown": -0.0912, "fee_rate": 0.0042,
 "turnover": 12.3, "win_rate": 0.54, "round_trips": 132}
```

```json
{"total_return": 0.0, "sharpe_ratio": null, "max_drawdown": 0.0, "fee_rate": 0.0,
 "turnover": 0.0, "win_rate": null, "round_trips": 0}
```

The second example is a run of 12 days with no trade: Sharpe shows "-" (too short), and the win rate
shows "-" (no round trips).

## 18. Screen data

### 18.1 Workspace shell (S-01)

Sources: `["version"]` (`vt.version.v1`, every 15 s, as built), the jobs list (section 18.25),
`["paper", "status"]` (every 15 s), `["connectors", "accounts"]` (every 30 s),
`["alerts", "list", "--limit", "0"]` (every 15 s; section 18.34), `["remote", "status"]` (every
30 s; a gateway command after [Spec 30](30_MOBILE_REMOTE.md) section 12.5), `["update", "check"]`
(as built); for the sidebar's bots `["bots", "list"]`, `["chat", "sessions", "list", "--limit", "100"]`
and `["bots", "schedules", "list"]` (every 30 s while the sidebar shows, and after a change made from
this window); and `localStorage` `vt-workspace`, `vt-sidebar`, `vt-dock`.

```ts
interface ShellView {
  server: { ok: boolean; version: string | null };
  server_name: string | null;         // server.name of remote status; null while the remote server is off
  jobs: { running: number; queued: number };
  paper: { state: "none" | "running" | "paused" | "stopped"; session_id: string | null };
  live: { live: number; halted: number; needs_auth: number };   // counts of accounts by status
  accounts: { key: string; environment: "SANDBOX" | "LIVE";
              status: "needs_auth" | "ready" | "halted" | "live" }[];   // connectors accounts: Halt in the top bar
  alerts: { unread: number; worst: "info" | "warning" | "critical" | null; newest: string | null };
  remote: { running: boolean; devices_active: number; pending_codes: number };
  update: { current: string; latest: string | null; available: boolean } | null;
  locale: "en" | "vi";
  theme: "auto" | "light" | "dark";
  // D-121: the three items and the system menu; D-127: what sits under each (13.1)
  nav: { item: "home" | "research" | "bots"; label: string; address: string }[];   // address: what a click opens
  system_menu: { id: string; label: string; address: string | null; badge: number | null }[];   // null: acts in place
  address: string;                    // the main view's address, path and query (13.2)
}

interface SidebarBot {                // the sidebar's bots, in the order of bots list
  id: string; name: string; enabled: boolean;
  chats: { id: string; title: string; home: boolean; updated_at: string }[];   // its Home chat first, then the newest
  schedules: { id: string; name: string;
               status: "active" | "paused" | "done" | "bot-disabled" | "scheduler-paused";
               next_run_at: string | null }[];
  busy: boolean;                      // this window streams a turn of this bot (Spec 39 section 9.4)
}

interface WorkspaceSession {          // localStorage "vt-workspace", version 2 (D-121)
  version: 2;
  last: { home: string; research: string; bots: string };   // the last address under each item
  recent: string[];                   // the palette's last entries, by id, newest first, at most 10 (18.31)
}

interface SidebarState {              // localStorage "vt-sidebar", per device (14.2)
  width: number;                      // 208 to 400 px; 256 by default
  hidden: boolean;
  section: boolean;                   // the Bots group is open
  bots: Record<string, boolean>;      // a bot's chats and schedules are open; a bot not named: the first one only
}
```

```json
{"server": {"ok": true, "version": "0.3.0"},
 "server_name": "workstation",
 "jobs": {"running": 1, "queued": 0},
 "paper": {"state": "running", "session_id": "p_406287ca"},
 "live": {"live": 1, "halted": 0, "needs_auth": 1},
 "accounts": [{"key": "binance:main", "environment": "LIVE", "status": "live"},
              {"key": "okx-sandbox:test", "environment": "SANDBOX", "status": "needs_auth"}],
 "alerts": {"unread": 5, "worst": "critical", "newest": "al_1047"},
 "remote": {"running": true, "devices_active": 1, "pending_codes": 0},
 "update": {"current": "0.3.0", "latest": "0.3.1", "available": true},
 "locale": "en", "theme": "auto",
 "nav": [{"item": "home", "label": "Home", "address": "/"},
         {"item": "research", "label": "Research", "address": "/datasets/majors_60m?view=sql"},
         {"item": "bots", "label": "Bots", "address": "/bots"}],
 "system_menu": [{"id": "settings", "label": "Settings", "address": "/settings", "badge": null},
                 {"id": "devices", "label": "Devices", "address": "/devices", "badge": null},
                 {"id": "connections", "label": "Connections", "address": "/connections", "badge": null},
                 {"id": "plugins", "label": "Plugins", "address": "/plugins", "badge": null},
                 {"id": "tutorial", "label": "Tutorial", "address": "/tutorial", "badge": null},
                 {"id": "palette", "label": "Command palette", "address": null, "badge": null},
                 {"id": "theme", "label": "Theme", "address": null, "badge": null},
                 {"id": "update", "label": "Update to 0.3.1", "address": "/settings", "badge": 1}],
 "address": "/datasets/majors_60m?view=sql"}
```

The menu lists its entries in this order. Update shows only while `update.available`, and opens
Settings, where the update runs; Devices carries `remote.pending_codes` as its badge while a pairing
code is shown; Theme offers Auto, Light and Dark. The menu's header is `server_name` and the version;
without a name it shows the version only.

```json
[{"id": "father", "name": "Chief of staff", "enabled": true,
  "chats": [{"id": "s_9a8b7c6d", "title": "Home", "home": true, "updated_at": "2026-12-06T08:00:00Z"},
            {"id": "s_1f2e3d4c", "title": "Morning check", "home": false, "updated_at": "2026-12-06T07:30:00Z"}],
  "schedules": [], "busy": false},
 {"id": "quant", "name": "Quant", "enabled": true, "chats": [],
  "schedules": [{"id": "daily-report", "name": "Daily report", "status": "active", "next_run_at": "2026-12-07T01:00:00Z"}],
  "busy": false}]
```

```json
{"version": 2,
 "last": {"home": "/", "research": "/datasets/majors_60m?view=sql", "bots": "/bots/father"},
 "recent": ["action:show_jobs", "dataset:majors_60m"]}
```

```json
{"width": 256, "hidden": false, "section": true, "bots": {"father": true, "quant": false}}
```

States: each top bar item has its own state; an item whose source fails shows `-` with the error as
its tooltip, and the shell never blocks on it. `paper.state` is `none` when `paper status` answers
that there is no session. The bell shows no count until its first answer, and feeds the notifications
of section 18.34. The sidebar's bots load on their own: a skeleton, then the bots, or "Bots did not
load" with Retry; with no bot but the Father it shows the Father alone. A missing or unreadable
`vt-workspace` opens Overview; one of version 1 (tabs and panes) is read once: the active tab of its
focused pane becomes the starting address, and it is written back as version 2; a version 2 that
still holds `panel` (the bottom panel) is read without it. A missing or unreadable `vt-sidebar` gives
the defaults above.

### 18.2 App shell (S-02)

Source: the connection machine of [Spec 30](30_MOBILE_REMOTE.md) section 6.6,
`["connectors", "accounts"]` (the Connectors destination appears only when an account exists, as
built), and `["alerts", "list", "--limit", "0"]` (when the app becomes active, then every 30 s;
Spec 30 section 14.9).

```ts
interface AppShellView {
  width_class: "phone" | "tablet" | "tablet_wide";
  connection: "checking" | "connected" | "reconnecting" | "unreachable" | "offline";
  server_name: string;
  destinations: ("home" | "runs" | "paper" | "connectors" | "bots" | "chat" | "settings")[];
  chat_panel_open: boolean;           // tablet_wide only
  // null while the PC answers FORBIDDEN_COMMAND for alerts list (a PC without alerts)
  alerts: { unread: number; worst: "info" | "warning" | "critical" | null } | null;
}
```

```json
{"width_class": "tablet_wide", "connection": "connected", "server_name": "workstation",
 "destinations": ["home", "runs", "paper", "connectors", "bots", "chat", "settings"],
 "chat_panel_open": true, "alerts": {"unread": 5, "worst": "critical"}}
```

States: `unpaired` shows the Pair screen (S-30) instead of the shell; the banners are those of Spec 30
section 6.6. `alerts` is null, and the bell hidden, while the PC answers `FORBIDDEN_COMMAND` for
`alerts list` (a PC without alerts).

With [D-121](24_DECISIONS_AND_OPEN_QUESTIONS.md) and [D-127](24_DECISIONS_AND_OPEN_QUESTIONS.md) the
destinations become `home`, `research` and `bots`, plus the menu, each holding the screens of section
15; `destinations` keeps its values until that is built. The menu's header is `server_name` and the
PC's version.

### 18.3 Overview and Home (S-03)

PC source: `["runs", "list", "--page-size", "8"]`, `["alphas", "library"]`, `["data", "list"]`,
`["ohlcv", "catalog"]` (for `counts.bars` only), `["paper", "status"]`,
`["paper", "table", "--limit", "60", "--", "equity"]`, `["connectors", "accounts"]`,
`["alerts", "list", "--unread", "--limit", "5"]`. App source: the cards of
[Spec 30](30_MOBILE_REMOTE.md) section 6.10.2, plus the live card below and the alerts bell of Spec 30
section 14.9.

```ts
interface OverviewView {
  counts: { alphas: number; alphas_with_runs: number; runs: number; datasets: number; bars: number };
  best: { name: string; sharpe_ratio: number | null; total_return: number | null; run_id: string }[];  // top 5 by Sharpe
  recent_runs: { id: string; kind: "backtest" | "optimization"; alpha: string; state: string;
                 created: string; total_return: number | null; sharpe_ratio: number | null }[];
  paper: { state: "none" | "running" | "paused" | "stopped"; session_id: string | null;
           alpha: string | null;             // session.alpha of paper status
           equity: number | null; drawdown: number | null; last_bar: string | null;
           curve: { t: string; v: number }[] | null };   // PC: paper table equity, the newest 60, oldest first
  live: { key: string; environment: "SANDBOX" | "LIVE";
          status: "needs_auth" | "ready" | "halted" | "live" }[];
  venues: { source: string; market: string; datasets: number }[];   // PC only: downloaded datasets per venue
  alerts: { unread: number;           // PC only: the card of the five newest unread alerts
            items: { id: string; severity: "info" | "warning" | "critical"; subject: string;
                     time: string; link: string }[] };
}
```

```json
{"counts": {"alphas": 7, "alphas_with_runs": 5, "runs": 42, "datasets": 3, "bars": 1003516},
 "best": [{"name": "mom_demo", "sharpe_ratio": 1.42, "total_return": 0.1834, "run_id": "r_67341871"}],
 "recent_runs": [{"id": "r_67341871", "kind": "backtest", "alpha": "mom_demo", "state": "succeeded",
                  "created": "2026-11-22T04:59:14Z", "total_return": 0.1834, "sharpe_ratio": 1.42}],
 "paper": {"state": "running", "session_id": "p_406287ca", "alpha": "mom_demo", "equity": 8578.57, "drawdown": -0.1709,
           "last_bar": "2024-03-03T12:00:00Z",
           "curve": [{"t": "2024-03-01T05:00:00Z", "v": 8702.11}, {"t": "2024-03-03T12:00:00Z", "v": 8578.57}]},
 "live": [{"key": "binance:main", "environment": "SANDBOX", "status": "ready"}],
 "venues": [{"source": "binance", "market": "spot-usdt", "datasets": 2}, {"source": "dnse", "market": "hose", "datasets": 1}],
 "alerts": {"unread": 5, "items": [
   {"id": "al_1047", "severity": "info", "subject": "Paper session p_406287ca stopped",
    "time": "2026-12-06T10:02:40Z", "link": "/paper"},
   {"id": "al_1046", "severity": "critical", "subject": "binance:main halted",
    "time": "2026-12-06T09:41:07Z", "link": "/connectors?account=binance:main"}]}}
```

Empty: on the PC, "Nothing here yet." with the primary action **Generate examples** (S-35, section
18.32) and the line "or run `vth data sample`, then a backtest from Alpha Studio"; on the app,
"Nothing here yet. On the PC, choose Generate examples." Each card has its own state; one failed card
never empties the others. The empty state is shown when `counts.alphas`, `counts.runs` and
`counts.datasets` are all 0 and `vth examples status` answers `generated: false`.

The alerts card (PC) lists the five newest unread alerts (the example shows two) with their severity
in words, Open and Mark all read (section 18.34); with none it reads "No unread alerts" and stays one
line high. The app's Home shows the bell instead ([Spec 30](30_MOBILE_REMOTE.md) section 14.9).

`venues` counts, for each venue, the downloaded datasets whose `venues` name it, from `data list`; a
panel counts once for each of its venues. `curve` is the `datetime` and `equity` columns of the paper
session's newest 60 rows, oldest first, and null without a session; the example cuts it to two points.
The live card offers Halt on each account that is not halted yet (13.1).

### 18.4 Alpha library (S-04)

Source: `["alphas", "library"]` (`vt.alphas.library.v1`, rows of type `LibraryRow`). Filters, sort and
the pool are in the address on the PC, as built ([Spec 26](26_PYTHON_API_AND_VITE_UI.md) section
9.2.1). The app shows the same rows ([Spec 30](30_MOBILE_REMOTE.md) section 6.10.6).

```ts
interface LibraryRow {
  name: string; description: string; file: string | null; error: string | null;
  runs: number; succeeded: number; best_sharpe: number | null;
  metrics: Record<string, number | null> | null;    // of the latest successful run
  metrics_run: string | null; datasets: string[]; profiles: string[];
  params: { name: string; type: string; default: unknown }[];
  data: Record<string, unknown> | null;              // the data recipe, when the alpha has one
}
```

```json
{"items": [
 {"name": "mom_demo", "description": "Cross-sectional momentum, 24-bar lookback", "file": "alphas/mom_demo.py",
  "error": null, "runs": 6, "succeeded": 6, "best_sharpe": 1.42,
  "metrics": {"sharpe_ratio": 1.42, "total_return": 0.1834, "cagr": 0.21, "max_drawdown": -0.0912, "turnover": 0.38, "trades": 214},
  "metrics_run": "r_67341871", "datasets": ["sample_panel"], "profiles": ["binance_spot"],
  "params": [{"name": "lookback", "type": "int", "default": 24}], "data": null},
 {"name": "broken_alpha", "description": "", "file": "alphas/broken_alpha.py", "error": "SyntaxError: line 12",
  "runs": 0, "succeeded": 0, "best_sharpe": null, "metrics": null, "metrics_run": null,
  "datasets": [], "profiles": [], "params": [], "data": null}]}
```

Empty: "No alphas. Create one with New alpha." (app: "No alphas on the PC."). A row with `error` shows
the error in place of its metrics, and the load errors are listed at the top (section 7.4).

### 18.5 Alpha detail (S-05)

Source: `["alphas", "show", NAME]` (`vt.alphas.show.v1`), `["alphas", "source", NAME]`
(`vt.alphas.source.v1`), `["runs", "list", "--alpha", NAME, "--page-size", "20"]`, and for the
chart `["runs", "series", RUN, "--what", "equity", "--max-points", "300"]`. The app: [Spec 30](30_MOBILE_REMOTE.md)
section 6.10.6.

```ts
interface AlphaDetailView {
  name: string; description: string; lookback: number | null; tags: string[];
  params: { name: string; type: string; default: unknown }[];
  source: { source: string; path: string; etag: string };   // `alphas source`
  latest: { run_id: string; metrics: Record<string, number | null> } | null;
  equity: { t: string; v: number }[];                  // of the latest run
  runs: { id: string; created: string; dataset: string; profile: string; state: string;
          sharpe_ratio: number | null; total_return: number | null }[];
}
```

```json
{"name": "mom_demo", "description": "Cross-sectional momentum, 24-bar lookback", "lookback": 24, "tags": ["momentum"],
 "params": [{"name": "lookback", "type": "int", "default": 24}],
 "source": {"source": "@register_alpha(...)\ndef mom_demo(df, lookback=24):\n    ...", "path": "alphas/mom_demo.py", "etag": "96786eea6d99ed9c"},
 "latest": {"run_id": "r_67341871", "metrics": {"sharpe_ratio": 1.42, "total_return": 0.1834, "max_drawdown": -0.0912}},
 "equity": [{"t": "2024-01-01T00:00:00Z", "v": 10000.0}, {"t": "2024-03-03T12:00:00Z", "v": 11834.0}],
 "runs": [{"id": "r_67341871", "created": "2026-11-22T04:59:14Z", "dataset": "sample_panel", "profile": "binance_spot",
           "state": "succeeded", "sharpe_ratio": 1.42, "total_return": 0.1834}]}
```

Empty (no run yet): metrics and chart show "No backtest of this alpha yet" and, on the PC, "Open in
Studio". Buttons on the PC: Add to pool, Open in Studio; the app has none.

### 18.6 Alpha pool (S-06, PC)

Source: `["alphas", "pool", ALPHA, ...]` (`vt.alphas.pool.v1`, the `PoolResult` of
`web/openapi.json`), as built ([Spec 26](26_PYTHON_API_AND_VITE_UI.md) section 9.2.1).

```ts
interface PoolView {
  alphas: string[];                                  // the order of the matrix rows and columns
  dates: string[];
  matrix: (number | null)[][];                       // correlations
  curves: Record<string, (number | null)[]>;         // compounded return of each member, on `dates`
  pool: { sharpe: number | null; annual_return: number | null; total_return: number; mdd: number;
          days: number; start: string | null; end: string | null; curve: (number | null)[] };
  members: { alpha: string; run: string; sharpe: number | null; total_return: number; days: number;
             mean_abs_corr: number | null }[];
  suggestions: { alpha: string; run: string; sharpe: number | null; total_return: number;
                 pool_corr: number | null; mean_abs_corr: number | null; max_corr: number | null }[];
}
```

```json
{"alphas": ["mom_demo", "rev_demo"], "dates": ["2024-01-01", "2024-03-03"],
 "matrix": [[1.0, -0.22], [-0.22, 1.0]],
 "curves": {"mom_demo": [0.0, 0.1834], "rev_demo": [0.0, 0.0921]},
 "pool": {"sharpe": 1.61, "annual_return": 0.19, "total_return": 0.152, "mdd": -0.071, "days": 63,
          "start": "2024-01-01", "end": "2024-03-03", "curve": [0.0, 0.152]},
 "members": [{"alpha": "mom_demo", "run": "r_67341871", "sharpe": 1.42, "total_return": 0.1834, "days": 63, "mean_abs_corr": 0.22},
             {"alpha": "rev_demo", "run": "r_5a0b9c12", "sharpe": 0.88, "total_return": 0.0921, "days": 63, "mean_abs_corr": 0.22}],
 "suggestions": [{"alpha": "carry_demo", "run": "r_77aa01bc", "sharpe": 0.95, "total_return": 0.071,
                  "pool_corr": 0.04, "mean_abs_corr": 0.06, "max_corr": 0.11}]}
```

Empty: "The pool is empty. Tick alphas in the Library to add them." Fewer than two members shows the
figures of the one member and no heat map.

### 18.7 Alpha Studio and New alpha (S-07, PC)

As built ([Spec 26](26_PYTHON_API_AND_VITE_UI.md) section 9.3 and 9.2 `/alphas/new`). Sources:
`["alphas", "show"]`, `["alphas", "source"]`, `["alphas", "save", ...]`, `["alphas", "lint", ...]`,
the `editor` commands, `["data", "list"]`, `["profiles", "list"]`, and the streamed `backtest`.

```ts
interface StudioView {
  alpha: string; code: string; dirty: boolean; source_hash: string | null;
  dataset: string | null; profile: string; capital: number; currency: string;
  params: Record<string, unknown>;
  problems: { line: number; column: number; severity: "error" | "warning"; message: string }[];
  run: { state: "idle" | "running" | "succeeded" | "failed" | "cancelled"; percent: number;
         run_id: string | null; metrics: Record<string, number | null> | null } ;
}
```

```json
{"alpha": "mom_demo", "code": "@register_alpha(...)\ndef mom_demo(df, lookback=24):\n    ...", "dirty": true,
 "source_hash": "96786eea6d99ed9c", "dataset": "sample_panel", "profile": "binance_spot", "capital": 10000, "currency": "USDT",
 "params": {"lookback": 24},
 "problems": [{"line": 7, "column": 5, "severity": "warning", "message": "unused variable 'x'"}],
 "run": {"state": "succeeded", "percent": 100, "run_id": "r_67341871",
         "metrics": {"sharpe_ratio": 1.42, "total_return": 0.1834, "max_drawdown": -0.0912}}}
```

States: loading shows the editor frame; a lint `error` blocks Run and lists the line; a failed run
shows the CLI error under the editor and keeps the code.

### 18.8 Runs (S-08)

Source: `["runs", "list", "--page", P, "--page-size", N, filters...]` (`vt.runs.list.v1`). Real
output and the `Run` and `RunsPage` types: [Spec 30](30_MOBILE_REMOTE.md) section 6.10.3. The PC adds
sort, multi-select (up to 6 for Compare) and delete with confirmation; the app keeps its infinite list.

```ts
interface RunsView {
  page: RunsPage;                       // Spec 30 section 6.10.3
  filters: { alpha: string | null; dataset: string | null; profile: string | null;
             kind: "backtest" | "optimization" | null; state: string | null };
  sort: { key: string; asc: boolean };
  selected: string[];                   // PC only, at most 6
}
```

```json
{"page": {"total": 42, "page": 1, "page_size": 20, "items": [
   {"id": "r_67341871", "kind": "backtest", "alpha": "mom_demo", "source_hash": "96786eea6d99ed9c", "dataset": "sample_panel",
    "profile": "binance_spot", "state": "succeeded", "created": "2026-11-22T04:59:14Z", "duration_ms": 160, "error": null,
    "dataset_fingerprint": "0c632e6881ecf70c", "request": {}, "metrics": {"total_return": 0.1834, "sharpe_ratio": 1.42,
    "max_drawdown": -0.0912, "trades": 214}, "diagnostics": null, "events": null}]},
 "filters": {"alpha": null, "dataset": null, "profile": null, "kind": null, "state": null},
 "sort": {"key": "created", "asc": false}, "selected": ["r_67341871"]}
```

Empty: "No runs yet. Start a backtest from Alpha Studio." With filters: "No runs match these filters."
A `running` row shows a progress bar and refreshes every 10 s.

### 18.9 Run detail (S-09)

Source: `["runs", "show", ID]` (`vt.runs.show.v1`), `["runs", "series", ID, "--what", W,
"--max-points", "600"]` for equity and drawdown, `["runs", "steps", ID, ...]` for an optimization.
Real output, types and the optimization branch: [Spec 30](30_MOBILE_REMOTE.md) section 6.10.4.

```ts
interface RunDetailView {
  run: Run;                                         // Spec 30 section 6.10.3
  equity: { t: string; v: number }[];
  drawdown: { t: string; v: number }[];
  steps: { page: number; total: number;             // optimization only
           items: { params: Record<string, unknown>; train_metrics: Record<string, number | null>;
                    test_metrics: Record<string, number | null> | null }[] } | null;
  trades: { page: number; total: number } | null;   // PC only, loaded on demand
}
```

```json
{"run": {"id": "r_67341871", "kind": "backtest", "alpha": "mom_demo", "source_hash": "96786eea6d99ed9c", "dataset": "sample_panel",
         "profile": "binance_spot", "state": "succeeded", "created": "2026-11-22T04:59:14Z", "duration_ms": 160, "error": null,
         "dataset_fingerprint": "0c632e6881ecf70c", "request": {"params": {"lookback": 24}},
         "metrics": {"total_return": 0.1834, "cagr": 0.21, "sharpe_ratio": 1.42, "max_drawdown": -0.0912, "trades": 214},
         "diagnostics": {"bars": 1500, "symbols": 5, "interval": "60m", "fill_at": "NEXT_OPEN"}, "events": []},
 "equity": [{"t": "2024-01-01T00:00:00Z", "v": 10000.0}, {"t": "2024-03-03T12:00:00Z", "v": 11834.0}],
 "drawdown": [{"t": "2024-01-01T00:00:00Z", "v": 0.0}, {"t": "2024-03-03T12:00:00Z", "v": -0.012}],
 "steps": null, "trades": {"page": 1, "total": 214}}
```

States: `running` shows the progress and refreshes; `failed` shows `error` in place of the metrics and
keeps the request; an optimization with the split off shows "in-sample only" (section 9 rule).

**A book run** (planned, [Spec 10](10_BACKTEST_ENGINE.md) section 13) adds `book` to the view: the
`BookResult` of Spec 10 section 13.6 as `runs show` returns it, and the series of each leg from
`["runs", "series", ID, "--what", "equity", "--leg", LEG, "--max-points", "600"]`.

```ts
interface BookRunView {
  book: BookResult;                                              // Spec 10 section 13.6
  leg_equity: Record<string, { t: string; v: number }[]>;      // by leg id
}
```

The detail shows the book's metrics and curve first, then one column per leg (PC) or one card per
leg (app) with its profile, kind, metrics, rejections and events; a hedge leg adds its realized hedge
ratio (target, mean, min, max). The assumptions are listed under the metrics. States: a leg whose
series fails shows its error in its own card; the book stays.

### 18.10 Compare runs (S-10)

Source: `["runs", "compare", ID, ID, ..., "--max-points", "600"]` (`vt.runs.compare.v1`); the app:
[Spec 30](30_MOBILE_REMOTE.md) section 6.10.5.

```ts
interface CompareView {
  runs: { id: string; alpha: string; metrics: Record<string, number | null> }[];   // 2 to 6 (phone: 3)
  curves: { id: string; points: { t: string; v: number }[] }[];                    // equity, rebased to 1
}
```

```json
{"runs": [{"id": "r_67341871", "alpha": "mom_demo", "metrics": {"sharpe_ratio": 1.42, "total_return": 0.1834}},
          {"id": "r_5a0b9c12", "alpha": "rev_demo", "metrics": {"sharpe_ratio": 0.88, "total_return": 0.0921}}],
 "curves": [{"id": "r_67341871", "points": [{"t": "2024-01-01T00:00:00Z", "v": 1.0}, {"t": "2024-03-03T12:00:00Z", "v": 1.1834}]},
            {"id": "r_5a0b9c12", "points": [{"t": "2024-01-01T00:00:00Z", "v": 1.0}, {"t": "2024-03-03T12:00:00Z", "v": 1.0921}]}]}
```

Empty: fewer than two runs selected shows "Pick two runs to compare."

### 18.11 Optimize (S-11, PC)

As built ([Spec 26](26_PYTHON_API_AND_VITE_UI.md) section 9.2 and section 7.2 here). Sources:
`["optimize", "preview", ...]` (`vt.optimize.preview.v1`, the combination count), the streamed
`optimize` (`vt.optimize.v1`), then `runs show` and `runs steps` of the result.

```ts
interface OptimizeView {
  alpha: string; dataset: string; profile: string; objective: string;
  grid: { param: string; mode: "fixed" | "list" | "range"; values: unknown[] }[];
  constraint: string | null; split: { mode: "fraction" | "date" | "off"; value: string | number | null };
  combinations: number | null;
  progress: { done: number; total: number; best: Record<string, unknown> | null } | null;
  result: { run_id: string; best_params: Record<string, unknown> | null } | null;
}
```

```json
{"alpha": "mom_demo", "dataset": "sample_panel", "profile": "binance_spot", "objective": "sharpe_ratio",
 "grid": [{"param": "lookback", "mode": "range", "values": [12, 48, 12]}], "constraint": null,
 "split": {"mode": "fraction", "value": 0.7}, "combinations": 4,
 "progress": {"done": 4, "total": 4, "best": {"lookback": 24}},
 "result": {"run_id": "r_9e1f2a33", "best_params": {"lookback": 24}}}
```

States: the result never shows training metrics without the test columns unless the split is off,
and then "in-sample only" is visible (section 9).

### 18.12 Datasets (S-12)

Source: `["data", "list"]` (`vt.data.list.v1`); the app: [Spec 30](30_MOBILE_REMOTE.md) section
6.10.7. The PC adds Refresh (when `refreshable`) and "Download new data".

**One list, downloaded or not** (planned, [D-122](24_DECISIONS_AND_OPEN_QUESTIONS.md)): the PC sends
`["data", "list", "--all"]` and shows every dataset file and every venue that has no dataset yet, in
one list ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 14.1). The app keeps `data list`
without `--all`. The list's filters and sort are in the address (13.2).

Every row shows its venue and its bar size, because a dataset is one venue at one bar size, or a
panel that names its venues ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 10.4, planned). The same
symbols from two venues are two rows, never one. The PC list filters by venue and by bar size.

```ts
interface DatasetRow extends Dataset {                              // Dataset: Spec 30 section 6.10.7
  kind: "venue" | "panel" | "import" | "sample";                  // planned: Spec 27 section 10.6
  venues: { source: string; market: string }[];                   // [] for a sample or an unknown venue
  job: { id: string; percent: number; label: string } | null;     // PC: a running data job of this id
  // planned, D-122 and D-120 (Spec 27 sections 14.1 and 12.4); the app ignores them
  state: "downloaded" | "not_downloaded" | "downloading" | "failed";
  memory_bytes: number | null;        // the memory estimate of the whole dataset; null when not downloaded
  cached: boolean;                    // held by the data cache of the process that answered
  download: { source: string; market: string; interval: string } | null;   // a row not downloaded
  error: string | null;               // the message of a failed download
}
```

A row not downloaded has `file`, `size_bytes`, `modified`, `fingerprint`, `rows`, `start` and `end`
null, `symbols` empty and `valid` true. Its actions: **Download**, which opens S-14 with `download`
filled. A `downloaded` row: Open, Refresh (when `refreshable`), Export and Delete. A `downloading` row:
its progress and Cancel. A `failed` row: the error and Download again. The **Memory** column shows
`memory_bytes` in MB, with a dot when `cached`.

**The header, Combine and Delete** (planned, [D-122](24_DECISIONS_AND_OPEN_QUESTIONS.md) and
[D-127](24_DECISIONS_AND_OPEN_QUESTIONS.md)). The header shows how many datasets are downloaded and how
many are not, and their size on disk (the sum of `size_bytes`), all from the same list. Ticking two or
more rows offers **Combine into one dataset**, three ways: **On one clock**, a panel of the picked
`venue` datasets through `["ohlcv", "panel", "--selection", JSON]` with their `instruments`, `sources`
and `markets`, the bar size, `align_to` and `tolerance_hours`
([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 6a); **Stack rows** and **Add columns**, the
union and the join of `data merge` (18.13). Each shows a preview that writes nothing, then saves with
`--save-as`. The panel's preview lists each instrument with how it reaches the bar size: as stored,
resampled (`resampled`) or stamped on the clock (`stamped`). Ticked rows also offer **Delete**: one
confirmation for all of them, with "Also remove its bars from the store" off by default, then
`data delete ID` for each in turn; the screen lists those deleted and the first error. The names of
these answers are settled in 13.4.

The venue label of a row: a `venue` row shows "binance spot-usdt"; a `panel` row shows "Panel:" and
its venues ("Panel: dnse index, dnse futures"), or "Panel: 3 venues" when there are more than two; a
`sample` row shows "Generated sample"; a row with no venue shows "Unknown venue".

```json
{"items": [{"id": "sample_panel", "file": "sample_panel.parquet", "size_bytes": 293390, "modified": "2026-11-22T04:59:09Z",
            "fingerprint": "vt1:5d2f1c0b9a8e7d6c5b4a39281706f5e4d3c2b1a09f8e7d6c5b4a392817065f4e",
            "rows": 7500, "valid": true, "problems": [],
            "symbols": ["BNBUSDT", "BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT"], "interval": "60m",
            "start": "2024-01-01T01:00:00Z", "end": "2024-03-03T12:00:00Z", "source": null, "market": null,
            "refreshable": false, "live": false, "kind": "sample", "venues": [], "job": null},
           {"id": "majors_60m", "file": "majors_60m.parquet", "size_bytes": 1840221, "modified": "2026-12-06T09:00:00Z",
            "fingerprint": "vt1:0c632e6881ecf70c5d1e0b7a4f3c2b19e8d7c6b5a4938271605f4e3d2c1b0a99",
            "rows": 8736, "valid": true, "problems": [], "symbols": ["BTCUSDT", "ETHUSDT"],
            "interval": "60m", "start": "2024-01-01T01:00:00Z", "end": "2024-06-30T00:00:00Z", "source": "binance",
            "market": "spot-usdt", "refreshable": true, "live": false, "kind": "venue",
            "venues": [{"source": "binance", "market": "spot-usdt"}],
            "job": {"id": "j_4c2d", "percent": 37, "label": "ETHUSDT"}},
           {"id": "bybit_60m", "file": "bybit_60m.parquet", "size_bytes": 1838904, "modified": "2026-12-06T09:02:00Z",
            "fingerprint": "vt1:7e1d2c3b4a5968778695a4b3c2d1e0f9e8d7c6b5a49382716f5e4d3c2b1a0f9e",
            "rows": 8736, "valid": true, "problems": [], "symbols": ["BTCUSDT", "ETHUSDT"],
            "interval": "60m", "start": "2024-01-01T01:00:00Z", "end": "2024-06-30T00:00:00Z", "source": "bybit",
            "market": "spot-usdt", "refreshable": true, "live": false, "kind": "venue",
            "venues": [{"source": "bybit", "market": "spot-usdt"}], "job": null}]}
```

The PC's list with `--all` (planned):

```json
{"items": [{"id": "majors_60m", "file": "majors_60m.parquet", "size_bytes": 1840221, "modified": "2026-12-06T09:00:00Z",
            "fingerprint": "vt1:0c632e6881ecf70c5d1e0b7a4f3c2b19e8d7c6b5a4938271605f4e3d2c1b0a99",
            "rows": 8736, "valid": true, "problems": [], "symbols": ["BTCUSDT", "ETHUSDT"],
            "interval": "60m", "start": "2024-01-01T01:00:00Z", "end": "2024-06-30T00:00:00Z", "source": "binance",
            "market": "spot-usdt", "refreshable": true, "live": false, "kind": "venue",
            "venues": [{"source": "binance", "market": "spot-usdt"}], "job": null,
            "state": "downloaded", "memory_bytes": 978432, "cached": true, "download": null, "error": null},
           {"id": "okx:spot-usdt:1m", "file": null, "size_bytes": null, "modified": null, "fingerprint": null,
            "rows": null, "valid": true, "problems": [], "symbols": [], "interval": "1m", "start": null, "end": null,
            "source": "okx", "market": "spot-usdt", "refreshable": false, "live": false, "kind": "venue",
            "venues": [{"source": "okx", "market": "spot-usdt"}], "job": null,
            "state": "not_downloaded", "memory_bytes": null, "cached": false,
            "download": {"source": "okx", "market": "spot-usdt", "interval": "1m"}, "error": null},
           {"id": "dnse:hose:1d", "file": null, "size_bytes": null, "modified": null, "fingerprint": null,
            "rows": null, "valid": true, "problems": [], "symbols": [], "interval": "1d", "start": null, "end": null,
            "source": "dnse", "market": "hose", "refreshable": false, "live": false, "kind": "venue",
            "venues": [{"source": "dnse", "market": "hose"}], "job": null,
            "state": "failed", "memory_bytes": null, "cached": false,
            "download": {"source": "dnse", "market": "hose", "interval": "1d"},
            "error": "cannot reach api.dnse.com.vn: timed out. Check the network and retry."}]}
```

Empty: "No datasets. Download data or run `vth data sample`." (app: "No datasets on the PC."). With
`--all` the list is empty only when no source is installed; with the filter "Downloaded": "No dataset
is downloaded yet. Pick one below and Download it." Loading: skeleton rows. Error: the message and
Retry; the rows shown before stay, marked stale (17.1).

### 18.13 Dataset detail (S-13)

Source: `["data", "show", ID]` (`vt.data.show.v1`), `["data", "preview", ID, "--limit", "100"]`
(`vt.data.preview.v1`), `["data", "stats", ID]` (`vt.data.stats.v1`); the app: [Spec 30](30_MOBILE_REMOTE.md)
section 6.10.7.

The header names the venue and the bar size ("binance spot-usdt, 60m"), as the list does (18.12). A
**Venue** block lists the instruments: name, venue, vendor symbol, unit and scale. A panel lists
every venue it holds, and its header says "Panel" ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md)
section 10.4, planned). "How it was made" shows `recipe.origin`.

```ts
interface DatasetDetailView {
  dataset: DatasetShow & {                           // DatasetShow: Spec 30 section 6.10.7
    kind: "venue" | "panel" | "import" | "sample";   // planned: Spec 27 section 10.6
    venues: { source: string; market: string }[];
    instruments: { name: string; source: string | null; market: string | null;
                   vendor_symbol: string | null; unit: string | null; scale: number }[];
    recipe: DatasetMeta | null;                      // the vt.dataset.v2 sidecar: Spec 27 section 10.5
    memory_bytes: number; cached: boolean;           // planned, as on a list row (18.12; D-127)
  };
  preview: Preview & { symbol: string | null; page: number };
  stats: DataStats | null;                           // null until loaded; it can take 30 s
}
```

```json
{"dataset": {"id": "majors_60m", "file": "majors_60m.parquet", "size_bytes": 1840221, "modified": "2026-12-06T09:00:00Z",
             "fingerprint": "vt1:0c632e6881ecf70c5d1e0b7a4f3c2b19e8d7c6b5a4938271605f4e3d2c1b0a99",
             "rows": 8736, "valid": true, "problems": [], "symbols": ["BTCUSDT", "ETHUSDT"], "interval": "60m",
             "start": "2024-01-01T01:00:00Z", "end": "2024-06-30T00:00:00Z", "source": "binance", "market": "spot-usdt",
             "refreshable": true, "live": false, "kind": "venue", "venues": [{"source": "binance", "market": "spot-usdt"}],
             "memory_bytes": 978432, "cached": true,
             "instruments": [{"name": "BTCUSDT", "source": "binance", "market": "spot-usdt", "vendor_symbol": "BTCUSDT",
                              "unit": "USDT", "scale": 1},
                             {"name": "ETHUSDT", "source": "binance", "market": "spot-usdt", "vendor_symbol": "ETHUSDT",
                              "unit": "USDT", "scale": 1}],
             "columns": [{"name": "datetime", "dtype": "Datetime(time_unit='ns', time_zone='UTC')"},
                         {"name": "close", "dtype": "Float64"}],
             "recipe": {"schema": "vt.dataset.v2", "id": "majors_60m", "kind": "venue", "source": "binance",
                        "market": "spot-usdt", "interval": "60m", "timezone": "UTC", "unit": "USDT",
                        "instruments": [{"name": "BTCUSDT", "source": "binance", "market": "spot-usdt",
                                         "vendor_symbol": "BTCUSDT", "unit": "USDT", "scale": 1},
                                        {"name": "ETHUSDT", "source": "binance", "market": "spot-usdt",
                                         "vendor_symbol": "ETHUSDT", "unit": "USDT", "scale": 1}],
                        "columns": [{"name": "datetime", "type": "Datetime(time_unit='ns', time_zone='UTC')", "from": null},
                                    {"name": "close", "type": "Float64", "from": null}],
                        "rows": 8736, "first": "2024-01-01T01:00:00Z", "last": "2024-06-30T00:00:00Z",
                        "fingerprint": "vt1:0c632e6881ecf70c5d1e0b7a4f3c2b19e8d7c6b5a4938271605f4e3d2c1b0a99",
                        "origin": {"type": "download",
                                   "request": {"start": "2024-01-01T00:00:00Z", "end": "2024-06-30T00:00:00Z",
                                               "symbols": ["BTCUSDT", "ETHUSDT"]},
                                   "legs": [{"source": "binance", "market": "spot-usdt", "symbols": ["BTCUSDT", "ETHUSDT"],
                                             "symbol_map": {}, "scale": null, "start": null}],
                                   "skipped": [], "live": false},
                        "created": "2026-12-06T08:40:00Z", "updated": "2026-12-06T09:00:00Z", "engine": "0.9.0"}},
 "preview": {"columns": ["datetime", "symbol", "close"], "rows": [["2024-01-01T01:00:00Z", "BTCUSDT", 42283.58]],
             "total": 8736, "symbol": null, "page": 1},
 "stats": {"dataset": "majors_60m", "rows": 8736,
           "columns": [{"name": "close", "dtype": "Float64", "nulls": 0, "mean": 29561.2, "std": 26681.9, "min": 2196.4,
                        "max": 73577.4}],
           "per_symbol": [{"symbol": "BTCUSDT", "rows": 4368, "start": "2024-01-01T01:00:00Z", "end": "2024-06-30T00:00:00Z",
                           "first_close": 42283.58, "last_close": 62678.0, "min_close": 38706.3, "max_close": 73577.4,
                           "mean_volume": 1530.2, "avg_value_traded": 85680000.0, "zero_volume_bars": 0,
                           "volatility_per_bar": 0.0062, "max_drawdown": -0.2165, "gaps": 0, "largest_gap_seconds": 3600,
                           "total_return": 0.4823}]}}
```

The `columns` of the example are cut to two; a dataset has the seven of Spec 27 section 10.2.

States:
- An invalid dataset shows its `problems` above the preview.
- A symbol filter with no rows shows "No rows for `<symbol>`".
- A dataset with no venue shows "Unknown venue" in the header: an import made without a source and a
  market, or a file copied into the data folder by hand.
- The PC's Merge tab refuses, at the preview and before anything is written, a union that would join two
  venues into one series. It shows the refusal verbatim under its inputs ("BTCUSDT is in binance
  spot-usdt (majors_60m) and in bybit spot-usdt (bybit_60m). Give each a name with rename_map.") and opens
  one prefix field per dataset, filled with the venue (`BINANCE_`, `BYBIT_`), sent as `rename_map`.

**Explore: Table, Chart and SQL** (planned, [D-122](24_DECISIONS_AND_OPEN_QUESTIONS.md)). A dataset is
explored in three views of the same rows; the view and its inputs are in the address (13.2), so a
reload, a link or the chat sees the same view.

| View | Source | What the person does |
|---|---|---|
| Table (default) | `["data", "query", ID, "--symbols", S, "--from", F, "--to", T, "--filters", JSON, "--sort", C, "--offset", O, "--limit", "50"]` (`vt.data.query.v1`, as built) | picks columns and symbols, sets a period, adds a filter per column with the operators of [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 5, sorts by a header, pages |
| Chart | `["data", "bars", ID, SYMBOL, "--from", F, "--to", T]` (`vt.data.bars.v1`, as built) | one symbol's bars and volume, with the value under the pointer (17.4) |
| SQL (PC only) | `["data", "sql", ID, TEXT, "--offset", O, "--limit", "100"]` (`vt.data.sql.v1`, [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 13.4) | writes one SELECT over the table `data` and runs it with Run or Ctrl+Enter |

The SQL box says what it is above the text: "Read-only. One SELECT over the table data, this dataset
only. Up to 10 s and 256 MB." (the limits as the settings give them). The text enters the address when
it runs, not at each key. Its result is a table paged by 100 rows. A running query shows Cancel, which
cancels the call.

```ts
interface DatasetExploreView {
  view: "table" | "chart" | "sql";
  address: string;                   // the address that holds this state
  table: { columns: string[]; symbols: string[]; from: string | null; to: string | null;
           filters: { column: string; op: string; value: unknown }[];
           sort: { column: string; desc: boolean } | null; page: number;
           result: DataQuery | null } | null;                        // vt.data.query.v1, as built
  chart: { symbol: string; from: string | null; to: string | null; result: DataBars | null } | null;   // vt.data.bars.v1
  sql: { text: string; page: number; running: boolean;
         result: DataSql | null;                                     // vt.data.sql.v1
         error: { reason: string; message: string } | null } | null;
}
```

```json
{"view": "sql",
 "address": "/datasets/majors_60m?view=sql&sql=SELECT%20symbol%2C%20count(*)%20AS%20bars%2C%20avg(close)%20AS%20mean_close%20FROM%20data%20GROUP%20BY%20symbol%20ORDER%20BY%20symbol",
 "table": null, "chart": null,
 "sql": {"text": "SELECT symbol, count(*) AS bars, avg(close) AS mean_close FROM data GROUP BY symbol ORDER BY symbol",
         "page": 1, "running": false,
         "result": {"dataset": "majors_60m",
                    "sql": "SELECT symbol, count(*) AS bars, avg(close) AS mean_close FROM data GROUP BY symbol ORDER BY symbol",
                    "columns": [{"name": "symbol", "type": "VARCHAR"}, {"name": "bars", "type": "BIGINT"},
                                {"name": "mean_close", "type": "DOUBLE"}],
                    "rows": [["BTCUSDT", 4368, 56321.4], ["ETHUSDT", 4368, 3012.7]],
                    "offset": 0, "limit": 100, "more": false, "elapsed_ms": 18, "truncated_cells": 0,
                    "limits": {"timeout_s": 10, "memory_mb": 256, "max_rows": 1000}},
         "error": null}}
```

```json
{"view": "sql", "address": "/datasets/majors_60m?view=sql&sql=DELETE%20FROM%20data",
 "table": null, "chart": null,
 "sql": {"text": "DELETE FROM data", "page": 1, "running": false, "result": null,
         "error": {"reason": "not_select", "message": "Only one SELECT statement can run here."}}}
```

States of the views: loading shows a skeleton table or chart, and "Running..." with Cancel in SQL;
empty shows "No rows match these filters." (Table) or "No rows" with the columns (SQL); an error shows
its message under the filters or the box, which keep what the person wrote; a dataset not downloaded
opens on "Not downloaded yet" with Download and no views.

### 18.14 Download data (S-14, PC)

As built (section 7.5 here, [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md)). Sources:
`["sources", "list"]`, `["sources", "symbols", ...]`, the streamed `data download` (`vt.data.download.v1`).

```ts
interface DownloadView {
  source: string; market: string | null; symbols: string[]; interval: string;
  from: string; to: string; name: string;
  job: { id: string; state: "running" | "succeeded" | "failed" | "cancelled"; percent: number;
         symbol: string | null; message: string | null } | null;
}
```

```json
{"source": "binance", "market": "spot-usdt", "symbols": ["BTCUSDT", "ETHUSDT"], "interval": "60m",
 "from": "2024-01-01", "to": "2024-06-30", "name": "majors_60m",
 "job": {"id": "j_4c2d", "state": "running", "percent": 37, "symbol": "ETHUSDT", "message": null}}
```

States: the form validates with the rules of section 5.1 before it sends; a cancelled download leaves
the dataset as it was and says so.

Opened from a row not downloaded (planned, 18.12), the form starts from its `download` and names the
dataset `<source>_<market>_<bar size>` (`okx_spot-usdt_1m`), which the person may change; its address is
`/datasets/download?source=okx&market=spot-usdt&interval=1m`.

The import form of the Datasets page (planned, [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section
10.4) gains two optional fields, **Source** and **Market**, sent as `--source` and `--market`; left
empty, the dataset is listed with "Unknown venue".

### 18.15 OHLCV store (S-15, PC)

> Removed by [D-122](24_DECISIONS_AND_OPEN_QUESTIONS.md) when the list of 18.12 lands: data has one
> concept, the dataset ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 14.3). Where its parts
> go: the second table of 13.4. Until then:

As built. Source: `["ohlcv", "catalog"]` (`vt.ohlcv.catalog.v1`), `["ohlcv", "bars", ...]` for the
instrument dialog.

```ts
interface OhlcvView {                                // the OhlcvCatalog of web/openapi.json
  rows: number;
  markets: OhlcvCount[]; sources: OhlcvCount[]; intervals: OhlcvCount[];   // the filter pickers
  series: { market: string; source: string; symbol: string; instrument: string; interval: string;
            first: string; last: string; last_close: number | null; rows: number; scale: number | null }[];
}

interface OhlcvCount { value: string; rows: number; instruments: number }
```

```json
{"rows": 1003516,
 "markets": [{"value": "hose", "rows": 29400, "instruments": 30}, {"value": "spot-usdt", "rows": 974116, "instruments": 2}],
 "sources": [{"value": "binance", "rows": 974116, "instruments": 2}, {"value": "dnse", "rows": 29400, "instruments": 30}],
 "intervals": [{"value": "1d", "rows": 30076, "instruments": 32}, {"value": "1m", "rows": 973440, "instruments": 2}],
 "series": [{"market": "spot-usdt", "source": "binance", "symbol": "BTCUSDT", "instrument": "BTCUSDT", "interval": "1m",
             "first": "2026-01-01T00:01:00Z", "last": "2026-12-05T00:00:00Z", "last_close": 97350.1, "rows": 486720,
             "scale": null}]}
```

Empty: "The OHLCV store is empty. Sync a market from Datasets."

### 18.16 Profiles (S-16, PC)

As built. Source: `["profiles", "list"]` (`vt.profiles.list.v1`), `["profiles", "show", ID]`,
`["profiles", "validate", ...]`.

```ts
interface ProfileRow {
  id: string; builtin: boolean; file: string; valid: boolean; problems: unknown[];
  profile: { market_id: string; description: string | null; currency: string; timezone: string;
             allow_short: boolean; max_leverage: number; lot_size: number; min_qty: number;
             min_notional: number; tick_size: number | null; taker_fee_bps: number;
             maker_fee_bps: number } | null;    // null when the file does not load
  // planned (Spec 07 section 10.2; D-113): the kind, the hash of the merged profile, and T+n for stock
  kind: "spot" | "stock" | "future";
  profile_hash: string;
  settlement_days: number | null;     // stock only, 0 to 5; null for spot and future
}
```

```json
{"items": [{"id": "binance_spot", "builtin": true, "file": "binance_spot.yaml", "valid": true, "problems": [],
            "profile": {"market_id": "binance_spot", "description": "Binance spot", "currency": "USDT", "timezone": "UTC",
                        "allow_short": false, "max_leverage": 1.0, "lot_size": 0.00001, "min_qty": 0.00001, "min_notional": 5.0,
                        "tick_size": null, "taker_fee_bps": 10.0, "maker_fee_bps": 10.0}}]}
```

The card writes the rules in plain words from `profile` ("Orders below 5 USDT are dropped"), as
section 7.4 says. Empty: never (the built-in profiles always exist). The validator lists `problems`.

Until the kinds are built, a row has no `kind`, `profile_hash` or `settlement_days`, and the screen
reads it as `spot`. A null `settlement_days` shows "-", never 0. Slippage is not a profile field: the
worked round-trip cost uses the backtest's `slippage_bps` (5.0 by default,
[Spec 10](10_BACKTEST_ENGINE.md) section 3) and says so ("backtest slippage, 5 bps").

### 18.17 Paper (S-17)

Source: `["paper", "status"]` every 3 s on the app (Spec 30 section 6.10.8) and every 5 s on the PC,
`["paper", "table", "--limit", N, "--", T]`, and the controls `paper pause`, `resume`, `stop
[--flatten]`. Real output and the app's states: [Spec 30](30_MOBILE_REMOTE.md) section 6.10.8.

```ts
interface PaperView {
  status: {
    session: { id: string; started_at: string; alpha: string; profile: string; feed: string; interval: string;
               max_order_value: number | null; max_orders_per_bar: number | null } | null;
    control_state: "running" | "paused" | "stopped"; flatten_on_stop: boolean; stop_file: boolean;
    last_bar: string | null; equity: number | null; cash: number | null; drawdown: number | null;
    positions: { symbol: string; qty: number; avg_price: number; market_value: number | null }[];
    counts: { bars: number; fills: number; decisions: number };
    events: { at: string; code: string; details: Record<string, unknown> }[];
  };
  table: { name: "equity" | "fills" | "decisions" | "events"; columns: Record<string, (string | number | null)[]> } | null;
  pending_control: "pause" | "resume" | "stop" | "stop_flatten" | null;   // a sent control not yet seen in status
}
```

```json
{"status": {"session": {"id": "p_406287ca", "started_at": "2026-11-22T04:59:37Z", "alpha": "mom_demo", "profile": "binance_spot",
                        "feed": "dataset:sample_panel", "interval": "60m", "max_order_value": 2000.0, "max_orders_per_bar": 50},
            "control_state": "running", "flatten_on_stop": false, "stop_file": false, "last_bar": "2024-03-03T12:00:00Z",
            "equity": 8578.57, "cash": 16.96, "drawdown": -0.1709,
            "positions": [{"symbol": "ETHUSDT", "qty": 19.75983, "avg_price": 213.21, "market_value": 4294.62}],
            "counts": {"bars": 7500, "fills": 2673, "decisions": 1478},
            "events": [{"at": "2026-11-22T05:00:15Z", "code": "CONTROL_PAUSED", "details": {"flatten": false, "by": "cli"}}]},
 "table": {"name": "fills", "columns": {"datetime": ["2024-03-03T11:00:00Z"], "symbol": ["ETHUSDT"], "side": ["BUY"],
           "qty": [1.04288], "price": [213.74], "fee": [0.22], "pnl": [null], "reason": ["REBALANCE"]}},
 "pending_control": null}
```

Empty: "No paper session. Start one from Alpha Studio or with `vth paper start`." (app: "No paper
session on the PC."). `pending_control` shows "Stopping..." until `control_state` changes.

**The session's metrics** (planned, [D-127](24_DECISIONS_AND_OPEN_QUESTIONS.md)): `status` gains
`metrics: MetricsLine | null` (17.5) from `paper status`, over the session so far, by the definitions
of [Spec 10](10_BACKTEST_ENGINE.md) section 5 applied to the session's equity and fills; null before
its first bar. Every platform shows it as the metrics line, with "-" and the reason for a value too
short to compute.

**Strategy versions** (planned, [D-126](24_DECISIONS_AND_OPEN_QUESTIONS.md)): `status.session` gains
`strategy: { name: string; version: number } | null`, and `status` gains `members: { alpha: string;
weight: number; contribution: number | null }[]` and `residual: number | null`, from `paper status`
([Spec 40](40_STRATEGIES.md) sections 6 and 9.2); an alpha's session has `strategy` null and no
members. Every platform shows the version line ("crypto_core@3"); the PC also shows the members
with their weights and contributions and the line "Netting, costs and limits". A session of a version
starts with `paper start --strategy NAME@V`, at the PC (row 15).

### 18.18 Account center: connectors and accounts (S-18)

Source: `["connectors", "list"]` (`vt.connectors.list.v1`) and `["connectors", "accounts"]`
(`vt.connectors.accounts.v1`, `{"accounts": AccountView[]}`). The status badge is the one rule of
`web/src/api/connectors.ts` `accountStatus`: halted wins, then a missing session, then live, else
ready.

```ts
interface ConnectorsView {
  connectors: { id: string; name: string; description: string;
                capabilities: { environments: ("SANDBOX" | "LIVE")[]; order_types: ("MARKET" | "LIMIT")[] };
                halves: { environment: "SANDBOX" | "LIVE"; side: "core" | "external"; module: string;
                          version: string }[] }[];        // Spec 34 section 2.2
  accounts: {
    key: string; connector: string; account: string; environment: "SANDBOX" | "LIVE";
    status: "needs_auth" | "ready" | "halted" | "live";
    live_enabled: boolean; halted: boolean;
    caps_currency: string | null; max_order_value: string | null;
    max_orders_per_day: number | null; max_notional_per_day: string | null;
    session: { present: boolean; expires_at: string | null };
    authenticated_at: string | null; updated_at: string;
  }[];
}
```

```json
{"connectors": [{"id": "binance", "name": "Binance Spot", "description": "Spot orders on Binance",
                 "capabilities": {"environments": ["SANDBOX", "LIVE"], "order_types": ["MARKET", "LIMIT"]},
                 "halves": [{"environment": "SANDBOX", "side": "core",
                             "module": "vector_trading.connectors.venues.binance.sandbox", "version": "1.0.0"},
                            {"environment": "LIVE", "side": "external",
                             "module": "vector_trading_connectors.binance.live", "version": "0.4.0"}]}],
 "accounts": [{"key": "binance:main", "connector": "binance", "account": "main", "environment": "SANDBOX",
               "status": "ready", "live_enabled": false, "halted": false, "caps_currency": "USDT",
               "max_order_value": "50", "max_orders_per_day": 20, "max_notional_per_day": "500",
               "session": {"present": true, "expires_at": null},
               "authenticated_at": "2026-12-05T09:12:00Z", "updated_at": "2026-12-05T09:12:00Z"}]}
```

Empty: "No accounts yet. Add one on the PC: Accounts, Add account." (the app hides the tab when
there is none, as built; on the PC the account center below still lists every venue). Money values are strings (D5 of Spec 33) and are shown as given,
never re-rounded.

**Sandbox and live connectors** (planned, [Spec 34](34_SANDBOX_LIVE_SPLIT.md) section 12): each
connector row gains `kind: "sandbox" | "live" | "test"`, `venue: string`, `installed: boolean` and
`install: string | null`. The Add account dialog (PC) has two groups, **Sandbox (test money)** and
**Live (real money)**; a live connector that is not installed is shown disabled with "Install the
connector package at the PC's terminal". Every account row and the account detail carry a **Sandbox**
or **Live** badge, in words, never by colour alone. The add form has no environment choice: the
connector decides it. States: the dialog's list loads with the connectors; a failed `connectors add`
shows its `problems` under the fields.

**Account center** (planned, [D-116](24_DECISIONS_AND_OPEN_QUESTIONS.md), [Spec 33](33_LIVE_CONNECTORS.md)
section 15). The screen lists every venue in two groups, **Stock brokers** and then **Crypto
exchanges**, each venue as a card marked **Connected** or **Not connected**. It is built from the same
two commands:
- `connectors list`, with its additive `venues` array (Spec 33 section 15.5) and the connector fields
  `kind`, `venue`, `installed` and `install` ([Spec 34](34_SANDBOX_LIVE_SPLIT.md) section 12.3);
- `connectors accounts`, joined to a venue through its connector's `venue`.

No new command is sent, so the tablet and the phone read the account center too
([Spec 30](30_MOBILE_REMOTE.md) section 4.1).

```ts
type VenueGroup = "stock_brokers" | "crypto_exchanges";
type Capability = "yes" | "later" | "no";

interface AccountCenterView {
  groups: VenueGroupView[];          // always both groups, stock brokers first
  accounts: number;                  // accounts of every venue; 0 is the empty state
}

interface VenueGroupView {
  group: VenueGroup;
  label: string;                     // "Stock brokers", "Crypto exchanges"
  connected: number;                 // the group header shows "1 of 4 connected"
  venues: VenueCard[];               // connected first, then built, then planned; by name within each
}

interface VenueCard {
  venue: string;                     // "alpaca"
  name: string;                      // "Alpaca Markets"
  region: string;
  state: "connected" | "not_connected";
  reason: "planned" | "needs_auth" | "not_installed" | "no_account" | null;   // null when connected
  connected_env: ("SANDBOX" | "LIVE")[];   // the environments of its connected accounts
  sandbox: ConnectorSlot | null;     // null: the venue has no test environment
  live: ConnectorSlot;
  capabilities: { spot: Capability; perpetual: Capability; margin: Capability; short: Capability };
  market_data: { source: string | null; public: boolean };
  accounts: { key: string; account: string; environment: "SANDBOX" | "LIVE";
              status: "needs_auth" | "ready" | "halted" | "live" }[];   // the full rows: ConnectorsView
}

interface ConnectorSlot {
  id: string;                        // "alpaca-sandbox", "alpaca"
  environment: "SANDBOX" | "LIVE";
  built: boolean;                    // false while the venue is planned
  installed: boolean;                // false for a live connector whose package is missing
  install: string | null;            // what to install at the PC's terminal, when not installed
}
```

The state of a card:
- **Connected:** at least one account of the venue is `ready`, `live` or `halted`. A halted account
  keeps its venue connected and shows **Halted** on its row.
- **Not connected**, with the first reason that applies:
  - `planned`: the venue's connectors are not built. The card shows "Planned" and no add action.
  - `needs_auth`: the venue has accounts and every one needs a sign-in. The card shows "Sign in again",
    which opens the account on the PC.
  - `not_installed`: no account, no sandbox connector, and the live connector is not installed. The card
    shows "Install the connector package at the PC's terminal".
  - `no_account`: no account yet. The PC shows **Add account**, which opens the Add account dialog with
    this venue chosen; the tablet and the phone show "Add it on the PC".

A card shows its connected environments as **Sandbox** and **Live** badges and its capabilities as
words ("Spot", "Perpetuals later"; a `no` is left out), never by colour alone. Its market data line
names the vth source ("Market data: bitget") or says "No public market data in vth". A card with no
sandbox says "No test environment: live only". Opening a card lists its accounts; opening an account
opens S-19.

A full example (one card per reason; the screen lists all ten venues of Spec 33 section 15.1):

```json
{"accounts": 4,
 "groups": [
  {"group": "stock_brokers", "label": "Stock brokers", "connected": 1, "venues": [
    {"venue": "dnse", "name": "DNSE", "region": "Vietnam", "state": "connected", "reason": null, "connected_env": ["SANDBOX"],
     "sandbox": {"id": "dnse-sandbox", "environment": "SANDBOX", "built": true, "installed": true, "install": null},
     "live": {"id": "dnse", "environment": "LIVE", "built": true, "installed": false, "install": "vector-trading-connectors"},
     "capabilities": {"spot": "yes", "perpetual": "no", "margin": "later", "short": "later"},
     "market_data": {"source": "dnse", "public": true},
     "accounts": [{"key": "dnse-sandbox:main", "account": "main", "environment": "SANDBOX", "status": "ready"}]},
    {"venue": "ssi", "name": "SSI", "region": "Vietnam", "state": "not_connected", "reason": "not_installed", "connected_env": [],
     "sandbox": null,
     "live": {"id": "ssi", "environment": "LIVE", "built": true, "installed": false, "install": "vector-trading-connectors"},
     "capabilities": {"spot": "yes", "perpetual": "no", "margin": "later", "short": "later"},
     "market_data": {"source": "vietnam", "public": true}, "accounts": []},
    {"venue": "alpaca", "name": "Alpaca Markets", "region": "United States", "state": "not_connected", "reason": "planned",
     "connected_env": [],
     "sandbox": {"id": "alpaca-sandbox", "environment": "SANDBOX", "built": false, "installed": false, "install": null},
     "live": {"id": "alpaca", "environment": "LIVE", "built": false, "installed": false, "install": null},
     "capabilities": {"spot": "yes", "perpetual": "no", "margin": "later", "short": "later"},
     "market_data": {"source": null, "public": false}, "accounts": []}]},
  {"group": "crypto_exchanges", "label": "Crypto exchanges", "connected": 1, "venues": [
    {"venue": "binance", "name": "Binance", "region": "global", "state": "connected", "reason": null,
     "connected_env": ["SANDBOX", "LIVE"],
     "sandbox": {"id": "binance-sandbox", "environment": "SANDBOX", "built": true, "installed": true, "install": null},
     "live": {"id": "binance", "environment": "LIVE", "built": true, "installed": true, "install": null},
     "capabilities": {"spot": "yes", "perpetual": "later", "margin": "later", "short": "later"},
     "market_data": {"source": "binance", "public": true},
     "accounts": [{"key": "binance-sandbox:main", "account": "main", "environment": "SANDBOX", "status": "ready"},
                  {"key": "binance:main", "account": "main", "environment": "LIVE", "status": "halted"}]},
    {"venue": "bybit", "name": "Bybit", "region": "global", "state": "not_connected", "reason": "no_account", "connected_env": [],
     "sandbox": {"id": "bybit-sandbox", "environment": "SANDBOX", "built": true, "installed": true, "install": null},
     "live": {"id": "bybit", "environment": "LIVE", "built": true, "installed": true, "install": null},
     "capabilities": {"spot": "yes", "perpetual": "later", "margin": "later", "short": "later"},
     "market_data": {"source": "bybit", "public": true}, "accounts": []},
    {"venue": "okx", "name": "OKX", "region": "global", "state": "not_connected", "reason": "needs_auth", "connected_env": [],
     "sandbox": {"id": "okx-sandbox", "environment": "SANDBOX", "built": true, "installed": true, "install": null},
     "live": {"id": "okx", "environment": "LIVE", "built": true, "installed": true, "install": null},
     "capabilities": {"spot": "yes", "perpetual": "later", "margin": "later", "short": "later"},
     "market_data": {"source": "okx", "public": true},
     "accounts": [{"key": "okx-sandbox:demo", "account": "demo", "environment": "SANDBOX", "status": "needs_auth"}]},
    {"venue": "htx", "name": "HTX", "region": "global", "state": "not_connected", "reason": "planned", "connected_env": [],
     "sandbox": null,
     "live": {"id": "htx", "environment": "LIVE", "built": false, "installed": false, "install": null},
     "capabilities": {"spot": "yes", "perpetual": "later", "margin": "later", "short": "later"},
     "market_data": {"source": "htx", "public": true}, "accounts": []}]}]}
```

States of the account center:

| State | When | Shows |
|---|---|---|
| `loading` | the two commands run and nothing is cached | the two group headers and a skeleton card per venue of the last answer (ten the first time) |
| `empty` | both commands succeeded and `accounts` is 0 | every venue card, all Not connected, under the text "No accounts yet. Add one on the PC: Accounts, Add account." The PC's one primary action is **Add account**. The app keeps hiding the tab when there is no account (as built), so it never shows this state |
| `error` | either command failed | the `ErrorView` of section 17.2; when only `connectors accounts` failed, the cards stay with no state and the error sits above them |
| `full` | at least one account | the example above |

The Connected and Not connected words come from the two answers on every refresh. A venue that was
connected and is now `needs_auth` changes its words; the screen adds no notice of its own, and the PC
records a `needs_sign_in` alert for the account (section 18.34).

**The version an account runs** (planned, [D-126](24_DECISIONS_AND_OPEN_QUESTIONS.md),
[Spec 40](40_STRATEGIES.md) section 10): each row of `connectors accounts` gains

```ts
strategy: {
  active: { name: string; version: number; since: string; due: boolean } | null;
  pending: { name: string | null; version: number | null; effective_from: string } | null;   // null name: unassign
} | null;                            // null: the account never ran a version
```

```json
{"active": {"name": "crypto_core", "version": 2, "since": "2026-10-04T00:00:00Z", "due": true}, "pending": null}
```

An account row and its venue card show the version line ("crypto_core@2", "Refit due" when `due`,
and "@3 from 8 Dec 07:00" while a change is pending). The tablet and the phone show the same line,
because they already read `connectors accounts`.

### 18.19 Account detail with halt (S-19)

Source: `["connectors", "account", KEY]` (`vt.connectors.account.v1`: balances and positions),
`["connectors", "orders", KEY, "--open"]`, `["connectors", "fills", KEY]`, `["connectors", "doctor",
KEY]`, `["live", "drift", KEY]` (`vt.live.drift.v1`), and the action `["connectors", "halt", KEY]`
(PC, tablet and phone; [D-111](24_DECISIONS_AND_OPEN_QUESTIONS.md)). Resume, enable and caps are PC
only.

```ts
interface AccountDetailView {
  key: string; status: "needs_auth" | "ready" | "halted" | "live"; environment: "SANDBOX" | "LIVE";
  snapshot: { currency: string; cash: string; equity: string; buying_power: string; at: string;
              positions: { symbol: string; qty: string; avg_price: string; market_price: string;
                           market_value: string }[] } | null;          // `connectors account`
  open_orders: { client_order_id: string; venue_order_id: string | null; symbol: string;
                 side: "BUY" | "SELL"; type: "MARKET" | "LIMIT"; qty: string; filled_qty: string;
                 limit_price: string | null; status: string; updated_at: string }[];
  fills: { fill_id: string; client_order_id: string; symbol: string; side: "BUY" | "SELL";
           qty: string; price: string; fee: string; fee_currency: string; at: string }[];
  doctor: { name: string; ok: boolean; detail: string; fix: string }[];
  drift: { alert: "ok" | "alert" | "unknown"; weighted_bps: number | null; fill_rate: number | null;
           orders: number; sent: number } | null;
  can_halt: boolean;        // false when already halted
}
```

```json
{"key": "binance:main", "status": "live", "environment": "LIVE",
 "snapshot": {"currency": "USDT", "cash": "412.50", "equity": "529.32", "buying_power": "412.50", "at": "2026-12-06T12:00:05Z",
              "positions": [{"symbol": "BTCUSDT", "qty": "0.00120", "avg_price": "97100.00", "market_price": "97350.10",
                             "market_value": "116.82"}]},
 "open_orders": [{"client_order_id": "binance-main-1733486400-BTCUSDT-0", "venue_order_id": "8812331", "symbol": "BTCUSDT",
                  "side": "BUY", "type": "LIMIT", "qty": "0.00050", "filled_qty": "0", "limit_price": "96000.00",
                  "status": "NEW", "updated_at": "2026-12-06T12:00:03Z"}],
 "fills": [{"fill_id": "f_8812", "client_order_id": "binance-main-1733400000-BTCUSDT-0", "symbol": "BTCUSDT", "side": "BUY",
            "qty": "0.00120", "price": "97100.00", "fee": "0.00000120", "fee_currency": "BTC", "at": "2026-12-05T12:00:04Z"}],
 "doctor": [{"name": "auth", "ok": true, "detail": "session valid", "fix": ""}],
 "drift": {"alert": "ok", "weighted_bps": 3.2, "fill_rate": 1.0, "orders": 4, "sent": 4},
 "can_halt": true}
```

States: each block (snapshot, orders, fills, doctor, drift) loads and fails on its own, because each
calls the venue or a journal separately. `needs_auth` shows "Sign in on the PC" in place of the venue
blocks. Halt: a confirmation sheet "Halt `binance:main`? New orders stop until someone resumes it on
the PC."; while sent, the button shows "Halting..."; after it, the status badge is `halted`. A drift
`null` value is shown as `-` with its reason, never as 0 (Spec 33 section 10.2).

**The version it runs** (planned, [D-126](24_DECISIONS_AND_OPEN_QUESTIONS.md)): `AccountDetailView`
gains the `strategy` of 18.18 and `history: AssignmentRow[]`, the account's last 10 changes from
`["strategies", "history", KEY, "--limit", "10"]` ([Spec 40](40_STRATEGIES.md) section 11.4). The PC
shows the version line, the history, and Switch version, Roll back and Unassign, each opening 18.39;
the tablet and the phone show the version line only. The history loads and fails on its own, like the
other blocks.

### 18.20 Order ticket (S-20, PC)

As built (the web order ticket over `connectors submit`, Spec 33 section 10). Sources:
`["connectors", "instruments", KEY, "--search", Q]`, then `["connectors", "submit", ...]`, which is a
dry run by default, and the same argv with `--live` only after the person confirms the dry run's
result.

```ts
interface OrderTicketView {
  key: string; symbol: string; side: "BUY" | "SELL"; type: "MARKET" | "LIMIT";
  qty: string; limit_price: string | null; client_order_id: string;
  instrument: { tick_size: string; step_size: string; min_qty: string; max_qty: string;
                min_notional: string; quote: string } | null;
  dry_run: { would_submit: boolean; problems: { field: string; message: string }[];
             risk: { ok: boolean; currency: string | null; cap: string | null; order_value: string | null;
                     price_source: "limit" | "bid" | "ask" | "reference_price" | null;
                     checks: { name: string; ok: boolean; detail: string }[] } } | null;
  result: { status: string; duplicate: boolean; venue_order_id: string | null } | null;   // the OrderAck
}
```

```json
{"key": "binance:main", "symbol": "BTCUSDT", "side": "BUY", "type": "LIMIT", "qty": "0.00050", "limit_price": "96000.00",
 "client_order_id": "ui-20261206-0001",
 "instrument": {"tick_size": "0.01", "step_size": "0.00001", "min_qty": "0.00001", "max_qty": "9000", "min_notional": "5", "quote": "USDT"},
 "dry_run": {"would_submit": true, "problems": [],
             "risk": {"ok": true, "currency": "USDT", "cap": "50", "order_value": "48.00", "price_source": "limit",
                      "checks": [{"name": "caps_currency", "ok": true, "detail": "USDT"},
                                 {"name": "max_order_value", "ok": true, "detail": "48.00 <= 50"}]}},
 "result": null}
```

States: Send is disabled until a dry run passed for exactly these values; any change clears the dry
run. A refusal shows the guard's code and `problems[0].field` (Spec 33 D8).

### 18.21 Bots (S-21)

Source: `["bots", "list"]` (`vt.bots.list.v1`, `{items: BotInfo[], total}`), `["departments",
"list"]`; the app: the Bots tab, as built.

```ts
interface BotsView {
  items: { id: string; name: string; description: string; kind: "father" | "bot"; enabled: boolean;
           department: string | null; is_head: boolean; harness: { name: string | null; model: string | null };
           latest_session: { id: string; title: string; updated_at: string } | null }[];
  departments: { id: string; name: string; head: string | null }[];
}
```

```json
{"items": [{"id": "father", "name": "Chief of staff", "description": "Runs the bots", "kind": "father", "enabled": true,
            "department": null, "is_head": false, "harness": {"name": "claude", "model": null},
            "latest_session": {"id": "s_1f2e3d4c", "title": "Morning check", "updated_at": "2026-12-06T07:30:00Z"}},
           {"id": "quant", "name": "Quant", "description": "Writes and tests alphas", "kind": "bot", "enabled": true,
            "department": "research", "is_head": true, "harness": {"name": "codex", "model": null},
            "latest_session": null}],
 "departments": [{"id": "research", "name": "Research", "head": "quant"}]}
```

Empty: never on the PC (the chief always exists). A disabled bot is muted and cannot be chatted with.

### 18.22 Bot workspace and bot view (S-22)

PC source: `["bots", "show", ID]`, `["bots", "profile", "show", ID]`, the files, memory and skills
commands, as built ([Spec 39](39_BOT_DOCK.md) section 8). App source: `bots show`, the memory list and
the bot's sessions, as built (`/(tabs)/bots/[id]`).

```ts
interface BotView {
  bot: { id: string; name: string; description: string; enabled: boolean; department: string | null;
         harness: { name: string | null; model: string | null; reasoning: string | null } };
  stats: { skills: number; memory_files: number; files: number; over_limit: boolean };
  sessions: { id: string; title: string; home: boolean; updated_at: string; message_count: number }[];
  memory: { name: string; bytes: number; updated_at: string }[];
}
```

```json
{"bot": {"id": "quant", "name": "Quant", "description": "Writes and tests alphas", "enabled": true, "department": "research",
         "harness": {"name": "codex", "model": null, "reasoning": "medium"}},
 "stats": {"skills": 3, "memory_files": 2, "files": 5, "over_limit": false},
 "sessions": [{"id": "s_9a8b7c6d", "title": "Home", "home": true, "updated_at": "2026-12-06T08:00:00Z", "message_count": 12}],
 "memory": [{"name": "MEMORY.md", "bytes": 1840, "updated_at": "2026-12-05T18:00:00Z"}]}
```

States: the app shows the bot read-only with a Chat button; the PC opens the editors of Spec 39
section 8.

### 18.23 Schedules (S-23)

Source: `["bots", "schedules", "list"]` (`{items: ScheduleInfo[], total, scheduler}`), `["bots",
"schedules", "runs", ...]`; actions pause, resume and run now on every platform; add, edit and delete
on the PC only.

```ts
interface SchedulesView {
  scheduler: { enabled: boolean; running: boolean };
  items: { bot_id: string; id: string; name: string; trigger_text: string; status:
           "active" | "paused" | "done" | "bot-disabled" | "scheduler-paused";
           next_run_at: string | null;
           last_run: { run_id: string; status: "running" | "ok" | "failed" | "timeout" | "skipped";
                       started_at: string; finished_at: string | null } | null }[];
}
```

```json
{"scheduler": {"enabled": true, "running": true},
 "items": [{"bot_id": "quant", "id": "daily-report", "name": "Daily report", "trigger_text": "every day at 08:00 Asia/Ho_Chi_Minh",
            "status": "active", "next_run_at": "2026-12-07T01:00:00Z",
            "last_run": {"run_id": "sr_51", "status": "ok", "started_at": "2026-12-06T01:00:00Z", "finished_at": "2026-12-06T01:02:10Z"}}]}
```

Empty: "No schedules. Add one on the PC from a bot's page." A stopped scheduler shows a banner
"Schedules are paused on the PC" above the list.

### 18.24 Chat (S-24)

Source: `["chat", "sessions", "list", "--limit", "100"]`, `["chat", "sessions", "show", ID]`, the
streamed `chat send` and `["chat", "harnesses", "list"]`. Types: `ChatSession` and `ChatMessage` of
`web/src/api/commands.ts`; the app: [Spec 30](30_MOBILE_REMOTE.md) sections 6.10.9 and 6.11.

```ts
interface ChatView {
  sessions: { id: string; title: string; harness: string; model: string; bot_id: string | null;
              updated_at: string; message_count: number }[];
  active: { session: { id: string; title: string; harness: string; model: string };
            messages: { id: string; role: "user" | "assistant"; content: string; created_at: string }[] } | null;
  turn: { state: "idle" | "sending" | "streaming" | "done" | "failed" | "cancelled";
          text: string; error: string | null } ;
  harness_ready: boolean;
  server_name: string | null;         // planned (D-127): the line under the composer; 18.1
}
```

```json
{"sessions": [{"id": "s_1f2e3d4c", "title": "Morning check", "harness": "claude", "model": "default", "bot_id": "father",
               "updated_at": "2026-12-06T07:30:00Z", "message_count": 6}],
 "active": {"session": {"id": "s_1f2e3d4c", "title": "Morning check", "harness": "claude", "model": "default"},
            "messages": [{"id": "m_1", "role": "user", "content": "How did paper do overnight?", "created_at": "2026-12-06T07:29:40Z"},
                         {"id": "m_2", "role": "assistant", "content": "Equity 8,578.57, drawdown 17.1 %...", "created_at": "2026-12-06T07:30:00Z"}]},
 "turn": {"state": "idle", "text": "", "error": null}, "harness_ready": true, "server_name": "workstation"}
```

Empty: "No conversations yet. Ask anything." A harness that is not ready shows its `login_hint`
(D-99) and disables Send.

**The composer** (planned, [D-127](24_DECISIONS_AND_OPEN_QUESTIONS.md)). The line under it names the
PC (`server_name`; hidden while null) and the session's harness and model. On the PC every session
has the harness and model pickers, a bot's included: `chat send --harness --model --reasoning`
([Spec 29](29_CHAT_HARNESSES.md) section 5.3; a bot's new session takes the bot's own when none is
given, [Spec 31](31_BOT_MODE.md)); the phone shows none. **Attach** lists the newest rows of
`runs list` and `data list`, and the one picked goes with the message as its page context: its
address, sent with `--context-url`, one a message, on the PC only (Spec 29 section 6.3). While a turn
streams, the client counts its time from `start` and shows the result's `usage` at the end; nothing
else of a turn is stored (13.4).

### 18.25 Jobs list (S-26, PC)

Source: the server job list as built (`web/src/api/jobs.ts`, `Job`). It opens under Jobs in the top
bar (14.5); the Output tab of the earlier bottom panel is gone.

```ts
interface JobRow {
  id: string; kind: string; label: string;
  state: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  progress: number;                 // 0 to 100
  started: string; finished: string | null;
  error: { kind: string; message: string } | null;
  link: string | null;              // the address the result opens, e.g. "/runs/r_67341871"
}
```

```json
{"items": [{"id": "j_4c2d", "kind": "data_fetch", "label": "majors_60m: ETHUSDT", "state": "running", "progress": 37,
            "started": "2026-12-06T09:00:00Z", "finished": null, "error": null, "link": null},
           {"id": "j_3b1a", "kind": "backtest", "label": "mom_demo on sample_panel", "state": "succeeded", "progress": 100,
            "started": "2026-12-06T08:58:00Z", "finished": "2026-12-06T08:58:01Z", "error": null, "link": "/runs/r_67341871"}]}
```

Empty: "No jobs." Cancel is shown on `queued` and `running` rows, and Open on a row with a `link`.

### 18.26 Plugins (S-27, PC)

As built ([Spec 37](37_PLUGIN_PACKAGES.md)). Source: `["plugins", "list"]` (`vt.plugins.list.v1`).

```ts
interface PluginsView {
  install_mode: string; changes: "terminal" | "by_hand" | "none"; cli: string;
  items: { name: string; kind: "connectors" | "execution"; package: string; installed: boolean;
           version: string | null; status: "ok" | "broken" | "not_installed"; error: string | null;
           provides: string[] }[];
}
```

```json
{"install_mode": "pip_wheel", "changes": "terminal", "cli": "vth",
 "items": [{"name": "connectors", "kind": "connectors", "package": "vector-trading-connectors", "installed": true,
            "version": "0.4.0", "status": "ok", "error": null, "provides": ["binance", "bybit", "dnse", "okx", "ssi"]},
           {"name": "execution", "kind": "execution", "package": "vector-trading-exec", "installed": false,
            "version": null, "status": "not_installed", "error": null, "provides": []}]}
```

States: a row never has an Install button; it shows the terminal command to run (D-101).

### 18.27 Connections (S-28, PC)

As built ([Spec 38](38_LIVE_EXPORT.md)). Source: `["export", "keys", "list"]` and the acting commands.

```ts
interface ExportKeyRow {
  id: string; name: string; hint: string; topics: string[]; origins: string[];
  created_at: string; expires_at: string | null; state: "active" | "revoked" | "expired";
  last_used_at: string | null; use_count: number;
}
```

```json
{"items": [{"id": "k_7f3a9c1e2b", "name": "dashboard", "hint": "9c1f", "topics": ["runs", "paper"], "origins": ["http://localhost:5173"],
            "created_at": "2026-12-01T10:00:00Z", "expires_at": null, "state": "active",
            "last_used_at": "2026-12-06T09:10:00Z", "use_count": 311}]}
```

Empty: "No export keys." The secret of a new key is shown once, in its own dialog, and never again.

### 18.28 Settings and update (S-31)

PC source: `useThemePref`, the locale, `["version"]`, `["update", "check"]`, the streamed `update
install`; on desktop also the app's own update status (`web/src/api/desktop.ts`). App source:
[Spec 30](30_MOBILE_REMOTE.md) section 6.10.10, plus the device's pairing data.

```ts
interface SettingsView {
  theme: "auto" | "light" | "dark"; locale: "en" | "vi";
  version: { version: string; engine: string; python: string };
  update: { current_version: string; latest_version: string | null; update_available: boolean;
            install_mode: "pip_wheel" | "editable_git" | "frozen_sidecar"; published_at: string | null;
            notes: string } | null;
  install: { state: "idle" | "running" | "done" | "failed"; message: string | null };
  device: { id: string; name: string; scope: "mobile"; paired_at: string;
            server_name: string; host: string; port: number;
            badge: "loopback" | "vpn" | "lan" | "name" | "public" | "encrypted_not_pinned" } | null;   // app only
}
```

```json
{"theme": "auto", "locale": "en",
 "version": {"version": "0.3.0", "engine": "0.3.0", "python": "3.12.3"},
 "update": {"current_version": "0.3.0", "latest_version": "0.3.1", "update_available": true, "install_mode": "pip_wheel",
            "published_at": "2026-12-04T10:00:00Z", "notes": "Fixes the drift report."},
 "install": {"state": "idle", "message": null},
 "device": {"id": "d_8f9a2b1c3d", "name": "Alex's phone", "scope": "mobile", "paired_at": "2026-11-22T04:30:00Z",
            "server_name": "workstation", "host": "100.101.102.103", "port": 8765, "badge": "vpn"}}
```

States: an update check that fails shows its error and keeps the installed version visible; a source
checkout shows "Updated with git, not from here" (`editable_git`).

### 18.29 Setup (S-32, PC)

Desktop only, as built. Source: `app_status` and `app_set_config` of the desktop app
(`web/src/api/desktop.ts`, `AppStatus`).

```ts
interface SetupView {
  cli: string | null;               // the vth program the app found or was given; null: none yet
  home: string;
  version: { version: string; engine: string; python: string } | null;   // null: the program did not answer
}
```

```json
{"cli": "/home/user/.local/bin/vth", "home": "/home/user/vt", "version": {"version": "0.3.0", "engine": "0.3.0", "python": "3.12.3"}}
```

States: `cli` null is the empty state ("Choose the vth program"); a `version` of null with a `cli` is
the error state ("This program did not answer"); Setup has no navigation, panel or dock.

### 18.30 Tutorial (S-33, PC)

Static content shipped with the web build. It sends no command, so it has no loading, empty or
error state.

### 18.31 Command palette (S-34, PC)

Source: the cached lists of sections 18.4, 18.8, 18.12, 18.21, the shell's accounts (18.1) and the
fixed actions; it sends no command of its own while typing.

```ts
interface PaletteItem {
  id: string;                     // stable: "alpha:mom_demo", "action:show_jobs"; the recent list keeps it
  kind: "screen" | "alpha" | "run" | "dataset" | "bot" | "action";
  group: "go" | "run" | "account" | "help";   // Go to, Run, Account, Help
  label: string; detail: string | null;
  address: string | null;         // opens this address in the main view
  action: "new_alpha" | "pair_phone" | "toggle_theme" | "show_jobs" | "toggle_sidebar" | "toggle_dock"
        | "halt_account" | null;
  keys: string[] | null;          // the shortcut that does the same: ["Ctrl", "J"]
  account: string | null;         // the account a halt_account item names
  confirm: { title: string; body: string; button: string } | null;   // asked before the action runs
}
```

```json
{"query": "mom", "items": [{"id": "alpha:mom_demo", "kind": "alpha", "group": "go", "label": "mom_demo", "detail": "Sharpe 1.42",
                            "address": "/alphas/mom_demo", "action": null, "keys": null, "account": null, "confirm": null},
                           {"id": "run:r_67341871", "kind": "run", "group": "go", "label": "r_67341871", "detail": "mom_demo, 2026-11-22",
                            "address": "/runs/r_67341871", "action": null, "keys": null, "account": null, "confirm": null}]}
```

The actions of [D-127](24_DECISIONS_AND_OPEN_QUESTIONS.md): `show_jobs` opens the jobs list (it
replaces `toggle_panel`), `toggle_sidebar` shows or hides the sidebar, and `halt_account` is one item
for each account of the shell that is not halted (`can_halt`, 18.19). It asks with the sheet of 18.19
before it sends `connectors halt KEY`, the one command the palette sends. With an empty query the
recent items come first: their ids, newest first and at most 10, are kept in `vt-workspace` (18.1).

Empty: "Nothing matches `<query>`." A list that is not cached yet is left out, not loaded.

### 18.32 Generate examples (S-35, PC)

Planned with [Spec 18](18_AGENT_SKILL_AND_SETUP.md) section 8. Source: `["examples", "status"]`
(`vt.examples.status.v1`); `["examples", "generate"]` streamed through `/api/v1/cli/stream`
(`vt.examples.step.v1` lines, then `vt.examples.generate.v1`); `["examples", "generate", "--force"]`
for "Run the failed steps again".

```ts
interface ExamplesView {
  phase: "offer" | "confirm" | "running" | "done" | "partial" | "error";
  status: { generated: boolean; at: string | null; done: number; failed: number; running: boolean } | null;
  steps: { index: number; total: number; label: string; state: "running" | "ok" | "failed" | "skipped";
           error: { code: string; message: string } | null }[];
  created: { alphas: string[]; datasets: string[]; runs: string[]; optimizations: string[];
             departments: string[]; bots: string[] } | null;
  error: ErrorView | null;          // the command could not start
}
```

```json
{"phase": "running",
 "status": {"generated": false, "at": null, "done": 0, "failed": 0, "running": true},
 "steps": [{"index": 1, "total": 14, "label": "copy the demo alphas", "state": "ok", "error": null},
           {"index": 2, "total": 14, "label": "download the simulated dataset example_sim", "state": "ok", "error": null},
           {"index": 3, "total": 14, "label": "backtest demo_momentum", "state": "running", "error": null}],
 "created": null, "error": null}
```

| Phase | Shows |
|---|---|
| loading | the Overview skeleton while `examples status` answers |
| `offer` (empty) | the Overview empty state with Generate examples (18.3) |
| `confirm` | a dialog that lists what it creates (Spec 18 section 8.2) and "Nothing leaves this PC; it takes a few minutes", with Generate and Cancel |
| `running` | a progress card on Overview, "Step 3 of 14: backtest demo_momentum", and the job in the jobs list; Generate is disabled |
| `done` (full) | Overview with its cards filled, and a notice "Examples ready" with Open the guide (`EXAMPLES.md`) and links to the runs and the bots |
| `partial` | "13 of 14 steps done", each failed step with its error, and Run the failed steps again |
| `error` | the command's message and Retry; `EXAMPLES_BUSY` reads "Examples are being generated already" |

### 18.33 Book backtest form (S-36, PC)

Planned with [Spec 10](10_BACKTEST_ENGINE.md) section 13. Sources: `["profiles", "list"]` (with
`kind`, [Spec 07](07_MARKET_PROFILES.md) section 10.4), `["data", "list"]` and `["alphas", "library"]`
fill the pickers. Check runs `["backtest", "--book-json", JSON, "--validate"]`, which answers
`vt.backtest.book_check.v1` (`{ok, problems}`) and computes nothing. Start runs
`["backtest", "--book-json", JSON]` as a job and opens the new run's address (S-09). `--book-json` takes
the mapping of Spec 10 section 13.2; the terminal's `--book <file>` reads the same mapping from a file.

```ts
interface BookFormView {
  choices: {
    profiles: { id: string; kind: "spot" | "stock" | "future"; currency: string; valid: boolean }[];
    datasets: { id: string; symbols: number; interval: string; start: string; end: string }[];
    alphas: { name: string }[];
  };
  book: {
    name: string; currency: string; initial_cash: number; start: string; end: string;
    fill_at: "NEXT_OPEN" | "NEXT_CLOSE";
    legs: { id: string; profile: string; dataset: string; alpha: string | null;
            params: Record<string, unknown>; hedge: { leg: string; ratio: number; symbol: string } | null;
            weight: number; risk: Record<string, unknown> }[];
    risk: { max_net_exposure: number | null; max_gross_leverage: number | null;
            max_drawdown_pct: number | null };
  };
  check: { ok: boolean; problems: { field: string; message: string }[] } | null;
}
```

```json
{"choices": {"profiles": [{"id": "vn_stock_example", "kind": "stock", "currency": "VND", "valid": true},
                          {"id": "vn30_future_roll_example", "kind": "future", "currency": "VND", "valid": true},
                          {"id": "binance_spot", "kind": "spot", "currency": "USDT", "valid": true}],
             "datasets": [{"id": "vn30_members_1d", "symbols": 30, "interval": "1d", "start": "2023-01-03", "end": "2025-12-31"}],
             "alphas": [{"name": "vn_momentum"}]},
 "book": {"name": "vn_hedged", "currency": "VND", "initial_cash": 1000000000, "start": "2024-01-02", "end": "2025-12-31",
          "fill_at": "NEXT_OPEN",
          "legs": [{"id": "stocks", "profile": "vn_stock_example", "dataset": "vn30_members_1d", "alpha": "vn_momentum",
                    "params": {"lookback": 20}, "hedge": null, "weight": 0.8, "risk": {"max_gross_leverage": 1.0}},
                   {"id": "hedge", "profile": "binance_spot", "dataset": "vn30_members_1d", "alpha": null, "params": {},
                    "hedge": {"leg": "stocks", "ratio": 1.0, "symbol": "VN30F1M"}, "weight": 0.2, "risk": {}}],
          "risk": {"max_net_exposure": 0.3, "max_gross_leverage": 2.0, "max_drawdown_pct": 0.25}},
 "check": {"ok": false, "problems": [
   {"field": "legs[1].currency", "message": "Leg 'hedge' trades in USDT; this book is in VND. Every leg uses the book currency in this version."},
   {"field": "legs[1].hedge.symbol", "message": "Symbol 'VN30F1M' is not in dataset 'vn30_members_1d'."}]}}
```

| State | Shows |
|---|---|
| loading | the form frame while the pickers load |
| empty | no dataset: "Download data first" with a link to Download (S-14); one leg is the minimum, a second is added with Add leg |
| checking | Check shows a spinner; the form stays editable |
| error | each problem under its field (by `field`), and a summary line at the top; Start stays disabled until Check passes for these values |
| full | the filled form with Check passed and Start enabled |

The profile picker shows each profile's kind and currency and never edits a profile. A second leg
offers Alpha or Hedge; Hedge picks the alpha leg, the ratio and one symbol of the leg's dataset.

### 18.34 Alerts (S-37)

Planned with [Spec 30](30_MOBILE_REMOTE.md) section 14 ([D-118](24_DECISIONS_AND_OPEN_QUESTIONS.md)),
which defines the alert, its kinds, the commands and the app's screens; this section is the PC's page
and the view every platform shares. Source: `["alerts", "list", "--limit", "50"]`, with `--unread`
for the Unread filter and `--before <next>` for the next page (`vt.alerts.list.v1`);
`["alerts", "read", "<id>"]` when an alert is opened, and
`["alerts", "read", "<newest id shown>", "--through"]` for Mark all read (`vt.alerts.read.v1`). The
`Alert` and `Severity` types are those of Spec 30 section 14.3.

```ts
interface AlertsView {
  filter: "all" | "unread";
  unread: number;
  total: number;
  worst: Severity | null;
  newest: string | null;
  items: Alert[];                  // newest first (Spec 30 section 14.6)
  next: string | null;             // the --before value of the next page
  selected: string | null;         // the alert in the detail: beside the list (PC) or the detail (tablet)
  notified: string | null;         // PC: the newest id this window has notified
}
```

```json
{"filter": "all", "unread": 5, "total": 8, "worst": "critical", "newest": "al_1047",
 "next": "al_1046", "selected": "al_1046", "notified": "al_1047",
 "items": [
  {"id": "al_1047", "kind": "paper_stopped", "severity": "info",
   "subject": "Paper session p_406287ca stopped",
   "message": "Stopped by its controls (cli) after 1204 bars; equity 8578.57.",
   "time": "2026-12-06T10:02:40Z", "read": false, "read_at": null, "count": 1,
   "ref": "p_406287ca", "link": "/paper",
   "details": {"session": "p_406287ca", "alpha": "mom_demo", "reason": "stopped", "by": "cli",
               "error": null, "equity": 8578.57, "bars": 1204}},
  {"id": "al_1046", "kind": "live_halted", "severity": "critical", "subject": "binance:main halted",
   "message": "New orders are refused until someone resumes the account on the PC. Reason: halted from work phone.",
   "time": "2026-12-06T09:41:07Z", "read": false, "read_at": null, "count": 1,
   "ref": "binance:main", "link": "/connectors?account=binance:main",
   "details": {"account": "binance:main", "environment": "LIVE", "reason": "halted from work phone"}}]}
```

| Platform | Where | What it shows |
|---|---|---|
| Desktop, web | the top bar's bell (the unread count, in the colour of `worst`), the Overview card (the five newest unread, 18.3), and `/alerts` | a table of severity (icon and word), time, subject and message, with unread rows in bold and Open on each row; All and Unread; Mark all read; the selected alert's detail beside the list when the view is wide enough (14.4) |
| Tablet | the bell at the top of the side rail; `/alerts` | a list and a detail ([Spec 30](30_MOBILE_REMOTE.md) section 14.9) |
| Phone | the bell in the Home header and the badge on the Home tab; `/alerts` | one list; a tap marks the alert read and opens its link (Spec 30 section 14.9) |

- Opening an alert, from its row, its Open or its notification, marks it read and opens its `link`
  in the main view.
- **Notifications.** The shell reads the counts every 15 s (18.1). When `newest` is a later id
  than the last one this window notified (the numbers after `al_` compare), the shell reads
  `["alerts", "list", "--unread", "--limit", "20"]` and notifies each new alert of severity
  `warning` or `critical`: a system notification on the desktop (12.4), an in-page toast on the web;
  at most three at once, then one line "and N more". An `info` alert changes only the badge. The
  first answer after a start only records `newest`, so an old alert never pops up.
- The PC holds no alert rule of its own: what an alert is, its severity and its words come from
  `vth` (section 2, rule 1).

| State | Desktop and web | Tablet and phone |
|---|---|---|
| `loading` | the table's skeleton; the top bar's bell shows no count | [Spec 30](30_MOBILE_REMOTE.md) section 14.10 |
| `empty` | "No alerts. The PC lists here when a live account halts, paper trading stops or pauses, an account needs a sign-in, a run ends, or the examples are ready."; with Unread, "No unread alerts."; no primary action | the same words |
| `error` | the `ErrorView` of 17.2 and Retry; the top bar's bell shows `-` with the error as its tooltip | Spec 30 section 14.10; a PC without alerts hides the bell |
| `full` | the example above | the same alerts, newest first |

### 18.35 Data settings and cache (S-38, PC)

The Data section of Settings (planned, [D-120](24_DECISIONS_AND_OPEN_QUESTIONS.md)). Source:
`["data", "cache", "status"]` (`vt.data.cache.status.v1`, every 10 s while it is open),
`["config", "show"]` for where each value comes from, `["data", "cache", "set", ...]` on Save and
`["data", "cache", "clear"]` ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 12.7).

It shows, from top to bottom:
- **Memory**: "Data in memory: 389 MB of 500 MB per process", a bar per process ("Server 243 MB",
  "Terminal, pid 43170: 146 MB"), and the counters of the answering process: hits, misses,
  evictions, too large.
- **Entries** of each process, most recently used first: dataset, symbols, rows, period, size, hits,
  last used (local time). A dataset opens from its row.
- **Budget**: a number field in MB (0 turns the cache off) and Save, with the PC's memory beside it
  in MB (`machine_bytes`, planned; nothing when it is null); "Clear" empties the answering process's
  cache after a confirmation.
- **SQL box**: the time limit (s) and the memory limit (MB) of [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md)
  section 13.3.

A value set by the environment is read-only here, with "Set by `VT_DATA_CACHE_MB`" (or the variable that
set it).

```ts
interface DataSettingsView {
  status: DataCacheStatus;           // Spec 27 section 12.7
  settings: { cache_budget_mb: number; sql_memory_mb: number; sql_timeout_s: number };
  from: { cache_budget_mb: "env" | "file" | "default"; sql_memory_mb: "env" | "file" | "default";
          sql_timeout_s: "env" | "file" | "default" };
  saving: boolean;
}
```

```json
{"status": {"budget_bytes": 500000000, "budget_from": "default", "machine_bytes": 17179869184, "total_bytes": 388718400,
            "processes": [{"pid": 41822, "kind": "server", "answering": true, "started": "2026-12-07T07:58:02Z",
                           "updated": "2026-12-07T09:41:10Z", "budget_bytes": 500000000, "used_bytes": 242760000,
                           "hits": 37, "misses": 3, "evictions": 1, "too_large": 0, "load_ms": 910,
                           "entries": [{"dataset": "majors_1m", "fingerprint": "vt1:4f0e2d1c3b5a69788796a5b4c3d2e1f00f1e2d3c4b5a69788796a5b4c3d2e1f0",
                                        "symbols": 50, "rows": 2160000, "bytes": 241920000, "first": "2026-01-01T00:01:00Z",
                                        "last": "2026-01-31T00:00:00Z", "hits": 31, "last_used": "2026-12-07T09:41:09Z"}]},
                          {"pid": 43170, "kind": "cli", "answering": false, "started": "2026-12-07T09:40:51Z",
                           "updated": "2026-12-07T09:41:02Z", "budget_bytes": 500000000, "used_bytes": 145958400,
                           "hits": 19, "misses": 1, "evictions": 0, "too_large": 0, "load_ms": 420, "entries": []}]},
 "settings": {"cache_budget_mb": 500, "sql_memory_mb": 256, "sql_timeout_s": 10},
 "from": {"cache_budget_mb": "default", "sql_memory_mb": "default", "sql_timeout_s": "default"},
 "saving": false}
```

The example cuts each process to one entry or none; [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md)
section 12.7 has the full status.

States: loading shows the skeleton; empty: "Nothing in memory. A dataset is kept here after a backtest
reads it."; an error shows the message and Retry; a budget out of range is refused with the message of
Spec 27 section 12.7 under the field. A run whose dataset was larger than the budget raised a notice in
its events (S-09) with a link here.

### 18.36 Strategies (S-39, PC)

Planned with [Spec 40](40_STRATEGIES.md) ([D-124](24_DECISIONS_AND_OPEN_QUESTIONS.md) to
[D-126](24_DECISIONS_AND_OPEN_QUESTIONS.md)). Source: `["strategies", "list"]`
(`vt.strategies.list.v1`, rows of `StrategyRow`, Spec 40 section 11.4), every 30 s while it is open.
The page filters and sorts the rows (`q` and `sort` in the address).

```ts
interface StrategiesView {
  items: StrategyRow[];              // Spec 40 section 11.4
}
```

```json
{"items": [
 {"name": "crypto_core", "created": "2026-06-02T09:14:05Z", "versions": 3,
  "newest": {"version": 3, "created": "2026-12-01T08:02:11Z", "dataset": "majors_1d", "interval": "1d",
             "profile": "binance_spot", "members": 5, "method": "risk_parity",
             "metrics": {"total_return": 1.002, "sharpe_ratio": 1.12, "annual_volatility": 0.142, "max_drawdown": -0.163,
                         "fee_rate": 0.031, "turnover": 9.8, "cost_drag": 0.012, "win_rate": 0.53, "round_trips": 1214},
             "warnings": 1, "due": false},
  "accounts": [{"account": "binance:main", "environment": "LIVE", "version": 2, "since": "2026-10-04T00:00:00Z"},
               {"account": "binance-sandbox:main", "environment": "SANDBOX", "version": 1, "since": "2026-09-11T00:00:00Z"}],
  "paper": [{"session": "p_7c3e91d2", "version": 3, "since": "2026-12-01T08:30:12Z"}]},
 {"name": "trend_only", "created": "2026-11-12T15:40:27Z", "versions": 1,
  "newest": {"version": 1, "created": "2026-11-12T15:40:27Z", "dataset": "majors_1d", "interval": "1d",
             "profile": "binance_spot", "members": 1, "method": "equal",
             "metrics": {"total_return": 1.488, "sharpe_ratio": 0.89, "annual_volatility": 0.26, "max_drawdown": -0.33,
                         "fee_rate": 0.051, "turnover": 14.0, "cost_drag": 0.021, "win_rate": 0.47, "round_trips": 598},
             "warnings": 1, "due": false},
  "accounts": [], "paper": []}]}
```

A row shows the name; the newest version with its members, method, dataset, bar size and profile
("@3: 5 members, risk parity, majors_1d 1d, binance_spot"); its out-of-sample metrics line under the
words "Out of sample" (section 17.5); its warnings in words ("1 warning"); "Refit due" when `due`; and
where its versions run: each account with its Sandbox or Live badge and version ("binance:main, Live,
@2") and each paper session with its version. A strategy of one alpha reads "1 member". **New
strategy** opens S-40.

Empty: "No strategies yet. Combine alphas into one with New strategy." Error: the `ErrorView` of
section 17.2.

### 18.37 Strategy builder (S-40, PC)

Planned with [Spec 40](40_STRATEGIES.md) section 2. One view in four steps, each in the address
(13.2): Candidates, Correlation, Combine and Results; Save ends it. Sources:

- Candidates: `["alphas", "library"]` (18.4), `["data", "list"]` and `["profiles", "list"]`.
- Correlation: `["strategies", "fit", "--request-json", JSON, "--until", "correlation"]`, a job
  (`vt.strategies.fit.v1` with `until` set).
- Combine: `["strategies", "fit", "--request-json", JSON]`, a job in the jobs panel; when it ends, the
  view moves to `/strategies/new?step=results&fit=<run>`.
- Results: `["runs", "show", RUN]` (the fit is the run's `metrics`) and `["runs", "series", RUN,
  "--what", W, "--max-points", N]`, with `W` one of `equity`, `equal_weight`, `weights` and
  `contributions` (Spec 40 section 9.1).
- Look at the holdout: `["strategies", "holdout", RUN]`, a job, after a confirmation.
- Save: `["strategies", "save", RUN, "--name", NAME, "--note", TEXT]`, which opens the version (S-41).

```ts
interface BuilderView {
  step: "candidates" | "correlation" | "combine" | "results";
  choices: {
    datasets: { id: string; interval: string; start: string; end: string;
                venue: { source: string; market: string } | null }[];
    profiles: { id: string; currency: string }[];
    library: LibraryRow[];                       // 18.4
  };
  request: StrategyFitRequest;                   // Spec 40 section 11.2: the form
  correlation: StrategyFit | null;               // the answer of --until correlation
  fit: StrategyFit | null;                       // Spec 40 section 11.3, at the results step
  holdout: StrategyHoldout | null;               // after a look (Spec 40 section 11.4)
  job: { id: string; label: string; percent: number | null } | null;   // a fit or a look running
  names: string[];                               // the strategies that exist, for Save
  problems: { field: string; message: string }[];   // of the last refused fit or save
}
```

The results step, cut: the library to one row, and the fit to the fields the step reads, with one
member and without the detail of its first warning (Spec 40 section 11.3 has the whole fit):

```json
{"step": "results",
 "choices": {"datasets": [{"id": "majors_1d", "interval": "1d", "start": "2021-01-01", "end": "2026-11-30",
                           "venue": {"source": "binance", "market": "spot-usdt"}}],
             "profiles": [{"id": "binance_spot", "currency": "USDT"}],
             "library": [{"name": "mom_demo", "description": "Cross-sectional momentum, 24-bar lookback", "file": "alphas/mom_demo.py",
                          "error": null, "runs": 6, "succeeded": 6, "best_sharpe": 1.42,
                          "metrics": {"sharpe_ratio": 1.42, "total_return": 0.1834, "cagr": 0.21, "max_drawdown": -0.0912, "turnover": 0.38, "trades": 214},
                          "metrics_run": "r_67341871", "datasets": ["sample_panel"], "profiles": ["binance_spot"],
                          "params": [{"name": "lookback", "type": "int", "default": 24}], "data": null}]},
 "request": {"dataset": "majors_1d", "profile": "binance_spot", "start": "2021-01-01", "end": "2026-11-30",
             "candidates": [{"alpha": "mom_demo", "params": {}}, {"alpha": "rev_demo", "params": {}},
                            {"alpha": "carry_demo", "params": {}}, {"alpha": "trend_atr", "params": {"atr_window": 14}},
                            {"alpha": "breakout_20", "params": {}}, {"alpha": "vol_target", "params": {}}],
             "correlation": {"threshold": 0.7, "window_days": 252, "min_days": 120, "unstable_gap": 0.2},
             "weights": {"method": "risk_parity", "cap": 0.35, "floor": 0.01, "max_change": 0.1},
             "walk_forward": {"mode": "rolling", "window_days": 252, "step_days": 63, "embargo_days": 0},
             "holdout_months": 6, "warn": {"oos_ratio": 0.5, "min_years": 2.0, "unstable_share": 0.5, "risk_share": 0.5},
             "backtest": {"initial_cash": 10000.0, "fill_at": "NEXT_OPEN", "slippage_bps": 5.0},
             "risk": {"max_gross_leverage": 1.0}},
 "correlation": null,
 "fit": {"run": "r_9c1e4a7b",
         "periods": {"unused": {"start": "2021-01-01", "end": "2021-01-24", "days": 24},
                     "oos": {"start": "2021-10-04", "end": "2026-05-31", "days": 1701},
                     "holdout": {"start": "2026-06-01", "end": "2026-11-30", "days": 183},
                     "next": {"start": "2026-03-24", "end": "2026-11-30", "days": 252}, "refit_due": "2027-02-01"},
         "metrics": {
          "out_of_sample": {"total_return": 1.002, "sharpe_ratio": 1.12, "annual_volatility": 0.142, "max_drawdown": -0.163,
                            "fee_rate": 0.031, "turnover": 9.8, "cost_drag": 0.012, "win_rate": 0.53, "round_trips": 1214},
          "in_sample": {"total_return": null, "sharpe_ratio": 1.71, "annual_volatility": 0.131, "max_drawdown": -0.084,
                        "fee_rate": null, "turnover": null, "cost_drag": null, "win_rate": null, "round_trips": null},
          "equal_weight": {"total_return": 0.93, "sharpe_ratio": 1.01, "annual_volatility": 0.151, "max_drawdown": -0.188,
                           "fee_rate": 0.034, "turnover": 10.6, "cost_drag": 0.013, "win_rate": 0.52, "round_trips": 1260}},
         "next": {"method_used": "risk_parity", "step": 1.0,
                  "members": [{"alpha": "carry_demo", "weight": 0.24, "risk_share": 0.2}, {"alpha": "mom_demo", "weight": 0.17, "risk_share": 0.2},
                              {"alpha": "rev_demo", "weight": 0.26, "risk_share": 0.2}, {"alpha": "trend_atr", "weight": 0.14, "risk_share": 0.2},
                              {"alpha": "vol_target", "weight": 0.19, "risk_share": 0.2}]},
         "members": [{"alpha": "carry_demo", "contribution": 0.228, "standalone_from": "2021-10-04",
                      "standalone": {"total_return": 0.843, "sharpe_ratio": 0.95, "annual_volatility": 0.15, "max_drawdown": -0.19,
                                     "fee_rate": 0.018, "turnover": 5.1, "cost_drag": 0.007, "win_rate": 0.56, "round_trips": 233}}],
         "residual": -0.065,
         "warnings": [{"code": "oos_before_design", "severity": "warning",
                       "message": "Every member was first saved after the out-of-sample period began, so its author could see those days: they test the selection and the weights, not the members. vol_target was also saved 105 days into the holdout.",
                       "detail": {}},
                      {"code": "unstable_correlation", "severity": "info",
                       "message": "trend_atr and vol_target: 0.57 over the last 252 days, 0.33 over the full history.",
                       "detail": {"unstable": [["trend_atr", "vol_target"]], "rank_gap": []}},
                      {"code": "variants", "severity": "info",
                       "message": "7 fits on majors_1d with a candidate in common, this one included. The best of several tries looks better than it is.",
                       "detail": {"variants": 7}}],
         "variants": 7, "holdout_looks": 0},
 "holdout": null, "job": null, "names": ["crypto_core", "trend_only"], "problems": []}
```

What each step shows:
- **Candidates**: the dataset and the profile first, then the library, filtered in the page, with a tick
  per alpha (1 to 40). A row shows the alpha's newest metrics line and the datasets it has run on ("on
  sample_panel"), because the fit runs every candidate again on the chosen dataset.
- **Correlation**: the heat map of `recent`, with a switch to `full`, in the order of `alphas`. An
  unknown cell says "unknown" and an unstable pair is marked, with both values, in words as well as
  colour. Beside it, each candidate's outcome: "Member", "Duplicate of trend_atr (0.81)", "Unknown: 100
  of 120 days", "No movement". The person unticks or adds candidates and runs the step again.
- **Combine**: the method, cap, floor, change cap, walk-forward, holdout, backtest settings and risk,
  each with its default and the words "default, not validated" (Spec 40 section 12). Under the cap, the
  members the correlation step kept and the smallest cap they allow ("5 members: a cap of 0.20 or
  more"); the fit checks every fold. **Fit** starts the job.
- **Results**: the warnings first, each with its severity in words; then three metric blocks side by
  side, **Out of sample** first and marked as the result, then **In sample** and **Equal weight**; the
  holdout as "Not looked at" with **Look at the holdout**, whose confirmation says "You can look once.
  The look is recorded, and a later fit whose holdout overlaps these days will say it was seen." The
  charts: out-of-sample equity with the equal-weight line and the fold starts marked; drawdown; each
  member's weight over time; each member's cumulative contribution and the line "Netting, costs and
  limits"; every chart with the value under the pointer (17.4). Then the members: weight, risk share,
  contribution and the standalone metrics line. **Save** asks for a name, new or one of `names`, and
  a note.

| State | Shows |
|---|---|
| loading | the frame while the library, the datasets and the profiles load |
| empty | no alpha: "No alphas yet. Create one with New alpha."; no dataset: "Download data first", with a link to Download (S-14) |
| running | a fit or a look in progress: the step with the job's percent and Cancel; the form is read-only |
| error | a refused fit or save: each problem under its field and a summary at the top; a failed job: its message and Retry |
| full | the step with its data |

### 18.38 Strategy detail and versions (S-41, PC)

Planned with [Spec 40](40_STRATEGIES.md) sections 8 and 10. Sources: `["strategies", "show", NAME,
"--version", V]` (`vt.strategies.show.v1`); `["runs", "show", RUN]` for the version's fit run and its
newest look; `["runs", "series", ...]` for the charts, as in 18.37; `["strategies", "diff", "NAME@A",
"NAME@B"]` (`vt.strategies.diff.v1`) for Compare. Actions: **Reproduce** (`["strategies", "reproduce",
"NAME@V"]`, a job), **Refit** (`["strategies", "fit", "--from-version", "NAME@V", "--end", DATE]`, a job
that opens the builder's results step), **Start paper** (the paper start form with the version
chosen) and **Switch an account** (18.39).

Four views, named by `view`: `results` (the default: the three blocks, the holdout, the warnings and
the charts of 18.37), `members` (the members and every candidate with its outcome and source hash),
`versions` (every version, newest first, and Compare) and `runs` (the accounts and paper sessions on
any version, and the stages of this one with what each still lacks).

```ts
interface StrategyDetailView {
  show: StrategyShow;                  // Spec 40 section 11.4
  fit: StrategyFit;                    // the version's fit run
  holdout: StrategyHoldout | null;     // its newest look
  diff: StrategyDiff | null;           // Compare
  job: { id: string; label: string; percent: number | null } | null;   // a reproduce or a refit
}
```

The example leaves out `fit` and `holdout` (18.37 and Spec 40 section 11.4) and cuts `version` to its
header (Spec 40 section 11.4 has it whole):

```json
{"show": {
  "version": {"strategy": "crypto_core", "version": 3, "created": "2026-12-01T08:02:11Z", "created_by": "web:trader",
              "note": "risk parity, vol_target added", "fit_run": "r_9c1e4a7b", "refit_of": null, "variants": 7,
              "looks": [{"run": "r_2f7d0c13", "by": "web:trader", "at": "2026-12-01T08:00:40Z"}]},
  "versions": [{"version": 3, "created": "2026-12-01T08:02:11Z", "refit_of": null, "members": 5, "method": "risk_parity",
                "sharpe_ratio": 1.12, "refit_due": "2027-02-01"},
               {"version": 2, "created": "2026-09-28T07:15:40Z", "refit_of": 1, "members": 4, "method": "inverse_vol",
                "sharpe_ratio": 0.98, "refit_due": "2026-11-29"},
               {"version": 1, "created": "2026-06-02T09:14:05Z", "refit_of": null, "members": 4, "method": "inverse_vol",
                "sharpe_ratio": 0.94, "refit_due": "2026-08-02"}],
  "stages": [{"kind": "paper", "ref": "p_7c3e91d2", "first": "2026-12-01T08:30:12Z", "last": null, "days": 6,
              "decisions": 6, "checked": 6, "matched": 6, "fills": 31, "errors": null, "meets": [],
              "missing": ["8 more days of paper (6 of 14)", "94 more decided bars for a live account (6 of 100)"]}],
  "accounts": [{"account": "binance:main", "environment": "LIVE", "version": 2, "state": "active", "since": "2026-10-04T00:00:00Z"},
               {"account": "binance-sandbox:main", "environment": "SANDBOX", "version": 1, "state": "active", "since": "2026-09-11T00:00:00Z"}],
  "paper": [{"session": "p_7c3e91d2", "version": 3, "since": "2026-12-01T08:30:12Z", "state": "running"}],
  "reproduced": {"run": "r_5b0e8d64", "at": "2026-12-01T08:41:55Z", "engine_version": "0.3.1", "ok": true},
  "due": false},
 "diff": {"a": "crypto_core@2", "b": "crypto_core@3",
          "members": [{"alpha": "carry_demo", "a": {"source_hash": "67be89ff90514f65", "weight": 0.29}, "b": {"source_hash": "67be89ff90514f65", "weight": 0.24}},
                      {"alpha": "mom_demo", "a": {"source_hash": "7171b01f192b2190", "weight": 0.21}, "b": {"source_hash": "7171b01f192b2190", "weight": 0.17}},
                      {"alpha": "rev_demo", "a": {"source_hash": "c3869a0bb759d702", "weight": 0.31}, "b": {"source_hash": "c3869a0bb759d702", "weight": 0.26}},
                      {"alpha": "trend_atr", "a": {"source_hash": "4deee1457f2d9077", "weight": 0.19}, "b": {"source_hash": "4deee1457f2d9077", "weight": 0.14}},
                      {"alpha": "vol_target", "a": null, "b": {"source_hash": "9bb60185a3a3b491", "weight": 0.19}}],
          "changes": [{"key": "settings.weights.method", "a": "inverse_vol", "b": "risk_parity"},
                      {"key": "data.as_of", "a": "2026-09-27", "b": "2026-11-30"},
                      {"key": "metrics.out_of_sample.sharpe_ratio", "a": 0.98, "b": 1.12}]},
 "job": null}
```

The header line reads "crypto_core@3: 5 members, risk parity, majors_1d (binance spot-usdt, 1d),
fitted to 30 Nov 2026, refit due 1 Feb 2027", with "Refit due" when `due`. A failed reproduce lists
its differences and offers **Refit on this engine**. A stage shows "running" until it ends, and what
it still lacks in words. Every account carries its Sandbox or Live badge in words.

States: loading shows the skeleton of the results view; an error shows its `ErrorView`, and
`STRATEGY_NOT_FOUND` adds a link to the list (S-39); it is never empty, since a strategy has at least
one version.

### 18.39 Switch an account's version (S-42, PC)

Planned with [Spec 40](40_STRATEGIES.md) section 10. A dialog over the account detail (S-19) or a
strategy's `runs` view (S-41), with `assign` in the address (13.2). Sources: the preview
`["strategies", "assign", KEY, "NAME@V"]` (or `"--rollback"` in place of the version, or
`["strategies", "unassign", KEY]`), answering `vt.strategies.assign.v1`; the confirm sends the same
argv with `"--confirm", PREVIEW_ID`.

```ts
interface SwitchView {
  preview: AssignPreview;              // Spec 40 section 11.5
  typed: string;                       // what the person typed: a live account is typed in full
  confirming: boolean;
}
```

Both examples leave out `results`: the target version's three metric blocks and its warnings, as in
its `StrategyVersion` (Spec 40 section 11.4). A switch that its gates stop:

```json
{"preview": {"preview_id": "ap_41cf831d3aab6cf0", "account": "binance:main", "environment": "LIVE", "action": "assign",
             "from": {"strategy": "crypto_core", "version": 2}, "to": {"strategy": "crypto_core", "version": 3},
             "effective_from": "2026-12-08T00:00:00Z",
             "gates": [{"gate": "reproducible", "ok": true, "detail": "r_5b0e8d64 on 0.3.1, 2026-12-01"},
                       {"gate": "results_shown", "ok": true, "detail": "1 warning, 2 notes"},
                       {"gate": "paper_stage", "ok": false, "detail": "6 of 14 days and 6 of 100 decided bars (session p_7c3e91d2)"},
                       {"gate": "sandbox_stage", "ok": false, "detail": "crypto_core@3 has not run on a sandbox account of binance"},
                       {"gate": "holdout_looked_at", "ok": true, "detail": "1 look, 2026-12-01, web:trader"},
                       {"gate": "trade_diff", "ok": true, "detail": "4 orders, about 0.18 USDT"},
                       {"gate": "limits", "ok": true, "detail": "largest order 41.80 USDT, under max_order_value 50"},
                       {"gate": "no_open_orders", "ok": true, "detail": "no open order"}],
             "trades": [{"symbol": "BTCUSDT", "side": "SELL", "qty": "0.00031", "value": "30.18", "est_cost": "0.0453"},
                        {"symbol": "ETHUSDT", "side": "BUY", "qty": "0.0112", "value": "41.80", "est_cost": "0.0627"},
                        {"symbol": "SOLUSDT", "side": "BUY", "qty": "0.137", "value": "31.72", "est_cost": "0.0476"},
                        {"symbol": "XRPUSDT", "side": "SELL", "qty": "7.2", "value": "17.35", "est_cost": "0.0260"}],
             "est_cost": "0.1816", "currency": "USDT", "confirmed": null, "ok": false},
 "typed": "", "confirming": false}
```

A roll back that passed and was confirmed:

```json
{"preview": {"preview_id": "ap_9a3c27e1b04d6f58", "account": "binance:main", "environment": "LIVE", "action": "rollback",
             "from": {"strategy": "crypto_core", "version": 2}, "to": {"strategy": "crypto_core", "version": 1},
             "effective_from": "2026-12-08T00:00:00Z",
             "gates": [{"gate": "reproducible", "ok": true, "detail": "r_0d4f6a92 on 0.3.1, 2026-11-20"},
                       {"gate": "results_shown", "ok": true, "detail": "2 warnings"},
                       {"gate": "trade_diff", "ok": true, "detail": "3 orders, about 0.11 USDT"},
                       {"gate": "limits", "ok": true, "detail": "largest order 28.36 USDT, under max_order_value 50"},
                       {"gate": "no_open_orders", "ok": true, "detail": "no open order"}],
             "trades": [{"symbol": "ETHUSDT", "side": "SELL", "qty": "0.0076", "value": "28.36", "est_cost": "0.0425"},
                        {"symbol": "SOLUSDT", "side": "SELL", "qty": "0.081", "value": "18.75", "est_cost": "0.0281"},
                        {"symbol": "BTCUSDT", "side": "BUY", "qty": "0.00027", "value": "26.28", "est_cost": "0.0394"}],
             "est_cost": "0.1100", "currency": "USDT",
             "confirmed": {"by": "web:trader", "at": "2026-12-07T15:12:09Z"}, "ok": true},
 "typed": "binance:main", "confirming": false}
```

The dialog shows, from top to bottom:
- From and to ("crypto_core@2 to crypto_core@3"), the account with its Sandbox or Live badge, and when
  the change takes effect, in local time and UTC ("the bar that closes at 08 Dec 2026 07:00 ICT /
  00:00 UTC").
- The gates of [Spec 40](40_STRATEGIES.md) section 10.3 for this account, each passed or not in words
  with its detail; a failed gate says what is missing.
- The orders of the switch: symbol, side, quantity, value and estimated cost, with the total; "No
  orders" when the targets already match. An unassign says that the positions stay as they are.
- The target version's results (`results`): the out-of-sample, in-sample and equal-weight blocks and
  every warning in words, which the gate `results_shown` requires.
- **Confirm**, enabled only when `ok` is true and, for a live account, once the account key is typed in
  full. While it runs: "Switching..."; after it: "binance:main runs crypto_core@1 from the bar that
  closes at 08 Dec 2026 07:00 ICT / 00:00 UTC."

| State | Shows |
|---|---|
| loading | "Checking the gates..." while the preview runs |
| blocked | `ok` is false: the gates, the orders and Confirm disabled, as the first example |
| error | the `ErrorView`; a `STRATEGY_GATE` on the confirm (the account changed since the preview) offers Preview again |
| full | `ok` is true: Confirm enabled under the rule above |

## 19. Code that changes

| Part | Files | Spec section |
|---|---|---|
| Shell | `web/src/components/Layout.tsx` (the sidebar with the three items and the bots, the system menu, the top bar with the jobs list, Halt and the bell), new `web/src/components/workspace/` (palette, `useWorkspace` with version 2, `vt-sidebar`, the address state of each view) | 13, 14, 18.1, 18.31 |
| New PC screens | `web/src/pages/Devices.tsx`, `web/src/pages/Settings.tsx`, routes in `web/src/main.tsx` | 13.3, 18.28, Spec 30 section 12.7 |
| Account halt | `web/src/pages/Connectors.tsx` and its components; `apps/mobile/src/features/connectors/AccountDetail.tsx` | 18.19 |
| Account center | `web/src/pages/Connectors.tsx` (the two venue groups, the cards, Add account with a venue chosen); `apps/mobile/app/(tabs)/connectors.tsx` and `apps/mobile/src/features/connectors/` (the same groups, read only) | 18.18 |
| Datasets by venue | `web/src/pages/Datasets.tsx` (venue label, filters, import fields), `web/src/pages/DatasetView.tsx` (venue block, merge refusal and prefixes); `apps/mobile/src/features/data/` (venue label) | 18.12, 18.13 |
| Alerts | `web/src/pages/Alerts.tsx` (new), the top bar's bell in `web/src/components/Layout.tsx`, the card in `web/src/pages/Overview.tsx`; the notification in `apps/desktop/src-tauri` (a notification plugin, a new dependency, granted only its own capability); `apps/mobile/app/alerts.tsx` (new), `apps/mobile/src/features/alerts/` (new: the list and the badge), the bell in `apps/mobile/src/features/home/` and in the rail of `apps/mobile/app/(tabs)/_layout.tsx` | 18.34, [Spec 30](30_MOBILE_REMOTE.md) section 14.9 |
| Tokens | `web/src/styles.css` (unchanged values), `apps/mobile/src/theme/tokens.ts` (mapped to the same values) | 16 |
| App layout | `apps/mobile/app/(tabs)/_layout.tsx` (rail at 700 pt), list and detail screens, the chat side panel | 15 |
| Pairing | Spec 30 section 12.9 | - |
| Datasets in one list, SQL, cache | `web/src/pages/Datasets.tsx` (the `--all` list, state, memory, Download), `web/src/pages/DatasetView.tsx` (Table, Chart and SQL views, their address), `web/src/pages/Settings.tsx` (the Data section); the OHLCV page and its route removed | 18.12 to 18.15, 18.35 |
| Metrics line, pointer values | one `MetricsLine` component used by every result screen; one pointer layer used by every chart (`web/src/components/charts/`, `apps/mobile/src/components/charts/`) | 17.4, 17.5 |
| Strategies | `web/src/pages/Strategies.tsx`, `web/src/pages/StrategyBuilder.tsx` and `web/src/pages/StrategyDetail.tsx` (new), the switch dialog in `web/src/components/strategies/` (new), the version line in `web/src/pages/Connectors.tsx` and `web/src/pages/Paper.tsx`; the version line in `apps/mobile/src/features/connectors/` and `apps/mobile/src/features/paper/` | 18.36 to 18.39, 18.17 to 18.19 |
| Tests | Vitest for the workspace state, the address of each view and the palette; Playwright for navigation by address (reload, back, forward), restore from `vt-workspace` version 1 and 2, the SQL view's refusal message, the pointer label and both themes; jest for the width classes, the halt sheet and the press-and-hold label | 20 |

## 20. Checklist

- [ ] Every screen of section 13.3 has its four states of section 17.1, and each state is tested with
  the example of section 18 as mock data (the empty and error variants made from it).
- [ ] The tablet and phone show no feature the table of section 12.2 marks No; a test walks the app's
  routes against the table.
- [ ] Desktop and web render the same build; the desktop-only items of section 12.4 are the only
  differences.
- [ ] Every view is one address: a reload, back and forward show the same view, and the panel and the
  last address of each item come back from `vt-workspace`; a broken value opens Overview without an
  error ([D-121](24_DECISIONS_AND_OPEN_QUESTIONS.md)).
- [ ] The dock's page context is the address of the main view, with the `account` key removed
  ([Spec 39](39_BOT_DOCK.md) section 9.8).
- [ ] The three items and the system menu hold every screen of 13.3, placed as the design round
  recorded in 13.1 ([Q-30](24_DECISIONS_AND_OPEN_QUESTIONS.md)).
- [ ] The dataset list shows every dataset, downloaded or not, with its state, memory estimate and
  action; Table, Chart and SQL are in the address; the SQL view shows the box's limits and its
  refusals verbatim (sections 18.12, 18.13).
- [ ] The metrics line shows the five items in the same order and words on every result screen of
  section 17.5, and every chart shows the value under the pointer (section 17.4).
- [ ] Below 900 px the dock is a sheet and the PC feature set is unchanged.
- [ ] Every screen passes WCAG 2.1 AA contrast in both themes; the Playwright screenshots run once per
  theme.
- [ ] The live halt asks for confirmation on every platform, and no tablet or phone screen offers
  resume, enable or caps.
- [ ] No component holds a colour literal or a formula for a metric, a fee or a quantity (section 9).
- [ ] Generate examples is offered only by the PC's empty Overview; the app's Home says to use the PC;
  a partial result lists each failed step with its error (section 18.32).
- [ ] The book form only picks profiles and never edits one; Start stays disabled until Check passes
  for the current values; a book run shows the book and each leg side by side on every platform
  (sections 18.9 and 18.33).
- [ ] Every account shows a Sandbox or Live badge in words; Add account groups the sandbox and the
  live connectors and disables a live connector that is not installed (section 18.18).
- [ ] The account center lists every venue of Spec 33 section 15.1 in two groups, stock brokers and
  crypto exchanges, each card Connected or Not connected with its reason in words; the tablet and
  the phone show it without an add action (section 18.18).
- [ ] Every dataset row and detail names its venue and bar size; two venues are never shown as one
  series, and the Merge tab shows the refusal of a union across venues with its prefix fields
  (sections 18.12 and 18.13).
- [ ] Alerts are one list on every platform: newest first, the four states of section 17.1, the
  severity in words; opening one marks it read; Mark all read marks only up to the newest alert
  shown; only `warning` and `critical` alerts notify on the desktop or toast on the web; no platform
  offers push (section 18.34, [Spec 30](30_MOBILE_REMOTE.md) section 14).
- [ ] The strategy screens put the out-of-sample block first and every warning in words; the
  builder's step and fit run are in the address; the switch dialog lists every gate with what is
  missing, and enables Confirm only when all pass and, for a live account, once the account is typed;
  the tablet and the phone show only the version line of an account or a paper session (sections
  18.36 to 18.39).
