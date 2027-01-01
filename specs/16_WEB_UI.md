# Spec 16: Web UI and the Workspace on Every Device

| | |
|---|---|
| **Status** | Sections 1 to 10: **Superseded by [Spec 26](26_PYTHON_API_AND_VITE_UI.md)** (decisions D-52 and D-53; status meanings in [Spec 00](00_INDEX.md) section 3): the UI is a Vite + React app served by the Python FastAPI server, which reaches the core through the gateway ([D-71](24_DECISIONS_AND_OPEN_QUESTIONS.md), [Spec 28](28_CLI_CORE_AND_CLIENTS.md) section 5.2), not a Next.js app. Kept for the page and input rules, which still apply. Sections 11 to 20: **Ready and built** ([D-106](24_DECISIONS_AND_OPEN_QUESTIONS.md) to [D-126](24_DECISIONS_AND_OPEN_QUESTIONS.md), issue #583; the open boxes of section 20 are what is left): one workspace UI for desktop, web, tablet and phone, with the data of every screen, including the book, example, account center, dataset and alerts screens. From 2026-12-07 ([D-121](24_DECISIONS_AND_OPEN_QUESTIONS.md) to [D-123](24_DECISIONS_AND_OPEN_QUESTIONS.md)): three top-level items and a system menu, an address instead of a tab for every view, one list of datasets with Table, Chart and SQL views, the data cache, one metrics line, and the value under the pointer on every chart. Also from 2026-12-07 ([D-124](24_DECISIONS_AND_OPEN_QUESTIONS.md) to [D-126](24_DECISIONS_AND_OPEN_QUESTIONS.md)): the strategy screens (S-39 to S-42) and the version an account or a paper session runs. The design round placed every screen ([D-127](24_DECISIONS_AND_OPEN_QUESTIONS.md)). From 2026-12-08 ([D-128](24_DECISIONS_AND_OPEN_QUESTIONS.md) to [D-131](24_DECISIONS_AND_OPEN_QUESTIONS.md)): a sidebar of five sections that open (Home, Research, Live trading, Bots, Schedules) and the system menu with the language; a simple Home; the PC views Live, Orders, Positions and Logs (S-43 to S-46); the schedules screens with the runs board (S-47); New bot without an id; datasets by broker market with a symbol list (S-48) and an alpha's universe. The tablet and the phone take the design's narrow layout, accepted on 2026-12-08 (D-134). |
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
| Font | Inter (variable), `@fontsource-variable/inter` at one pinned version | Part of the build, served by the app (section 16) |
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
  computer." It sends `vth alphas auto-eval on` or `off` and shows the answer. No page shows the
  evaluation of a turn: it is read at the terminal (`vth alphas evals --session ID`).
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
| Alerts | The app refreshes only what it shows while it is open, so a person learns of a halt, a stopped session or a finished run only by looking for it; the PC shows a job's end only in its jobs panel | An alerts list that the PC records and every client reads: a badge on the phone's Home and an Alerts screen; the top bar's bell, the Unread alerts figure on Home and an Alerts page on the PC; push later | [Spec 30](30_MOBILE_REMOTE.md) section 14, section 18.34 |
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

The welcome page and the PC's Settings, with the harnesses and the setup of the examples, need a window of 1024 px or
more. Below that the web has Chat, Agents and a Settings of its own (section 15, [D-155](24_DECISIONS_AND_OPEN_QUESTIONS.md)).
From that width the welcome page (`/welcome`) stands alone in the browser and the desktop app, as `/setup` does in the
desktop app: no sidebar, top bar or Bot Dock. Its ways out and the browser's Back work as on every page (FINAL-77).

### 12.2 Feature table

**Yes** is the full feature, **View** is reading only, **No** is absent. The tablet and phone columns
never grant more than the `mobile` scope allows ([Spec 30](30_MOBILE_REMOTE.md) section 4.1, with
the amendments of [Spec 31](31_BOT_MODE.md) section 9.1 and [Spec 32](32_BOT_ORGANIZATION_AND_SCHEDULES.md)
section 11.1); the new phone commands are the live halt of row 16
([D-111](24_DECISIONS_AND_OPEN_QUESTIONS.md)), the two alerts commands of row 42
([D-118](24_DECISIONS_AND_OPEN_QUESTIONS.md)), and the agent and schedule commands of rows 20, 21 and 23
([D-150](24_DECISIONS_AND_OPEN_QUESTIONS.md)).

The tablet and phone columns say what [D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md), [D-150](24_DECISIONS_AND_OPEN_QUESTIONS.md) and [D-151](24_DECISIONS_AND_OPEN_QUESTIONS.md) decided, and the
app is built so, but for Usage (row 58): its place says "Not available yet".

| # | Feature | Desktop | Web | Tablet | Phone | Reason |
|---|---|---|---|---|---|---|
| 1 | Home: the state at a glance. The PC shows four figures (live accounts, paper, jobs running, unread alerts), the live accounts with Halt, the five latest runs and shortcuts ([D-128](24_DECISIONS_AND_OPEN_QUESTIONS.md)). The tablet and the phone start on the Feed: six cards of at most three rows, Waiting for you, Alerts, Live accounts with Halt, Agents, Active chats and Computers ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md)) | Yes | Yes | Yes, the Feed | Yes, the Feed | Everyone needs the state at a glance; it only reads, and Halt is row 16 |
| 2 | Alpha library and alpha detail (metrics, parameters, source) | Yes | Yes | No | No | The app has no screen for it, and a link to one says "Open this on the PC" ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| 3 | Alpha pool (correlations of many alphas) | Yes | Yes | No | No | It computes over many runs; `alphas pool` is refused for the phone |
| 4 | Alpha Studio, new alpha, lint, validate | Yes | Yes | No | No | Writing code needs the editor, a keyboard and the PC's files; authoring is a phone non-goal |
| 5 | Start a backtest, compare, check or optimization | Yes | Yes | No | No | Heavy work starts where its cost is seen, at the PC |
| 6 | Runs list, run detail, equity and drawdown, optimization steps | Yes | Yes | No | No | The app has no screen for it, and a link to one says "Open this on the PC" ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| 7 | Compare runs on one chart | Yes, up to 6 | Yes, up to 6 | No | No | The app has no screen for it, and a link to one says "Open this on the PC" ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| 8 | Datasets: one list, downloaded or not, one dataset per broker market and bar size with what its symbol list holds and lacks ([D-131](24_DECISIONS_AND_OPEN_QUESTIONS.md)), and the detail with its Table and Chart views (SQL is row 44), each with its venue and bar size | Yes | Yes | No | No | Reads are small and explain a run; the venue says whose prices a run used; the app has no screen for it, and a link to one says "Open this on the PC" ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| 9 | Dataset download, refresh, import, export, merge, delete | Yes | Yes | No | No | They call vendors or change data at the PC |
| 10 | OHLCV store screen: removed ([D-122](24_DECISIONS_AND_OPEN_QUESTIONS.md)) | No | No | No | No | Data has one concept, the dataset ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 14.3); the `ohlcv` commands stay for panels, the alpha's data step and the bots |
| 11 | Profiles: list and rules in plain words | Yes | Yes | No | No | A profile matters when a run is set up, which is PC work; the run detail already names its profile, and the phone's two profile reads stay unused, as today ([Spec 30](30_MOBILE_REMOTE.md) section 4.3) |
| 12 | Profile editor and validator | Yes | Yes | No | No | `profiles validate` reads a path; editing needs the PC |
| 13 | Paper: status, equity, positions, fills, decisions, events | Yes | Yes | No | No | The app has no screen for it, and a link to one says "Open this on the PC" ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| 14 | Paper: pause, resume, stop, stop and flatten | Yes | Yes | No | No | The app has no screen for it, and a link to one says "Open this on the PC" ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| 15 | Paper: start | Yes | Yes | No | No | Starting needs the alpha, data and profile on the PC |
| 16 | Live: halt one account (emergency stop) | Yes | Yes | Yes | Yes | Stopping only lowers risk, and the person who must stop is often away from the PC; resume stays at the PC |
| 17 | Connectors: sandbox and live connectors, accounts with their Sandbox or Live badge, balances, orders, fills, doctor, drift report | Yes | Yes | View | View | A person away from the PC sees what a live account holds and did (the eight reads of CCR PHN-01), and whether an account is test money or real money |
| 18 | Connector add (a sandbox or a live connector, [Spec 34](34_SANDBOX_LIVE_SPLIT.md) section 12), auth, enable, caps, resume, remove | Yes | Yes | No | No | Secrets and money limits are entered only at the PC |
| 19 | Order ticket (submit, cancel), live run, executions | Yes | Yes | No | No | No order entry on a phone ([Spec 33](33_LIVE_CONNECTORS.md) section 1) |
| 20 | Bots: list, departments, profile; create, start from a template, edit, turn on and off, delete to the trash, picture, Home chat and its renewal | Yes | Yes | Yes; departments View, a picture by mark and colour only | Yes; departments View, a picture by mark and colour only | A person builds a team away from the PC ([D-150](24_DECISIONS_AND_OPEN_QUESTIONS.md)); deleting for good, moving a bot, platform access and harness arguments stay at the PC |
| 21 | Bot files, memory editing, skills, settings popup, soul, templates | Yes | Yes | Soul, skill switches, settings and templates Yes; the rest No | Soul, skill switches, settings and templates Yes; the rest No | [D-150](24_DECISIONS_AND_OPEN_QUESTIONS.md): the phone reads a skill and turns it on or off. `AGENTS.md`, files, memory writes, writing or deleting a skill and shared skills are edited at the PC, in the editor of [Spec 39](39_BOT_DOCK.md) section 8 |
| 22 | Schedules: list, runs, pause, resume, run now | Yes | Yes | Yes | Yes | Allowed for the phone by [Spec 32](32_BOT_ORGANIZATION_AND_SCHEDULES.md) section 11.1 |
| 23 | Schedules: add, edit, delete | Yes | Yes | Add only, an agent's task | Add only, an agent's task | [D-150](24_DECISIONS_AND_OPEN_QUESTIONS.md): planning work away from the PC; one that runs a command, a cron expression, a change and a delete stay at the PC |
| 24 | Chat with a bot (the Bot Dock) | Yes, dock | Yes, dock | Yes, the place Chats, with the list beside the chat | Yes, the place Chats: the list, then the chat | Asking is the app's main job; a chat's row says whether it works, waits, failed or is done ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md), 18.24) |
| 25 | Send the page as context with a message | Yes | Yes | No | No | The phone's `chat send` takes no `--context-url` |
| 26 | Chat sessions: new, rename, delete, search | Yes | Yes | Yes | Yes | Allowed for the phone |
| 27 | Harness configuration: the model and the enabled state of a harness | Yes | Yes | No | No | The Harnesses tab of Settings (18.28) turns each harness on or off and sets its default model with `chat harnesses set`; its program (`path`) and `extra_args` run code on the PC, so the tab shows them read only with the command to copy ([Spec 29](29_CHAT_HARNESSES.md) section 3 rule 5), and the phone never gets it (M-9 of Spec 30) |
| 28 | Jobs list: progress and cancel | Yes | Yes | No | No | Jobs are work the PC started; the phone starts none |
| 29 | Plugins list | Yes | Yes | No | No | Plugins change the code that places orders and are managed at the PC's terminal ([D-101](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| 30 | Export keys and acting over MCP (Connections) | Yes | Yes | No | No | A phone never creates or sees export keys ([Spec 38](38_LIVE_EXPORT.md) section 2.5) |
| 31 | Devices: pair a phone, list, revoke | Yes | Yes | No | No | Pairing starts at the PC the phone will trust ([Spec 30](30_MOBILE_REMOTE.md) section 12) |
| 32 | Pair with a PC, with several one after the other, each its own pairing; unpair from one | No | No | Yes | Yes | The app side of pairing ([D-151](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| 33 | Update the PC: check and install | Yes | Yes | Yes | Yes | The newest published release only (CCR PHN-01) |
| 34 | Settings: theme and language, English or Vietnamese, also in the PC's system menu (13.1); quant terms such as Sharpe ratio and win rate stay in English | Yes | Yes | Yes | Yes | Display choices belong to each device; the owner asked for the whole UI in both languages (2026-12-08). The app also sets its accent, text size, list density, the order of its places and the cards of the Feed ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md)); the web below 1024 px sets the theme, the language and the order of its places ([D-155](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| 35 | Setup: choose the `vth` program and the home | Yes | No | No | No | Only the desktop app starts `vth` itself; the web is served by a running `vth` |
| 36 | Jobs list, command palette, shortcuts (the tabs and panes were removed by [D-121](24_DECISIONS_AND_OPEN_QUESTIONS.md), the bottom panel by [D-127](24_DECISIONS_AND_OPEN_QUESTIONS.md)) | Yes | Yes | No | No | They need a pointer, a keyboard and width; the app uses list and detail instead (section 15) |
| 37 | Tutorial | Yes | Yes | No | No | It teaches the PC workflow |
| 38 | Generate examples: alphas, data, runs, an optimization and bots ([Spec 18](18_AGENT_SKILL_AND_SETUP.md) section 8) | Yes | Yes | No | No | It runs backtests and optimizations and creates bots on the PC, which is heavy work that starts at the PC |
| 39 | Book backtest: set up legs on several profiles and start it ([Spec 10](10_BACKTEST_ENGINE.md) section 13) | Yes | Yes | No | No | Choosing profiles, datasets, alphas and limits is authoring; the form picks profiles and never defines one |
| 40 | Book results: the book and each leg side by side, rolls and margin events, the realized hedge ratio | Yes | Yes | No | No | The app has no screen for it, and a link to one says "Open this on the PC" ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| 41 | Account center: every venue in two groups (stock brokers, crypto exchanges), each Connected or Not connected, with its sandbox and live connectors, its accounts, its capabilities and its market data | Yes | Yes | No | No | Adding an account stays at the PC (row 18); the app shows the accounts there are in Live (row 53); it has no screen for the center, and a link to it says "Open this on the PC" ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| 42 | Alerts: the list, the unread badge (PC), open and mark read. On the app they stand in the place Activity, together with what agents finished, failed or need | Yes | Yes | Yes | Yes | The PC records what happened; a person away from it learns it the next time they open the app, and marking read changes nothing else ([Spec 30](30_MOBILE_REMOTE.md) section 14). The app's bar and rail carry no badge ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| 43 | Push notifications of alerts to a closed app | No | No | No | No | Later ([D-118](24_DECISIONS_AND_OPEN_QUESTIONS.md)): a push needs a relay outside the PC. The desktop's system notification (12.4) is local and needs the app running |
| 44 | SQL over one dataset: the read-only box ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 13) | Yes | Yes | No | No | Writing SQL needs a keyboard; `data sql` is not in the `mobile` allow-list, and a query costs the PC's CPU and memory |
| 45 | Data cache: memory used, the budget, the entries; set the budget and the SQL limits; clear | Yes | Yes | No | No | It is the PC's memory, and a setting of the PC |
| 46 | One metrics line: return, Sharpe, MDD, fee rate and turnover, win rate (section 17.5) | Yes | Yes | Yes | Yes | Every result reads the same way on every device |
| 47 | The value under the pointer on every chart (section 17.4) | Yes | Yes | Yes, press and hold | Yes, press and hold | A chart that hides its values cannot be checked |
| 48 | Five sidebar sections that open (Home, Research, Live trading, Bots, Schedules) and the system menu; an address for every view (sections 13.1 and 13.2) | Yes | Yes | Yes, eight places on the side rail of section 15 | Yes, the bottom bar of section 15: the first four places and More | One way to find things on the PC ([D-128](24_DECISIONS_AND_OPEN_QUESTIONS.md)); the app has the eight places of [D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md), and it sends no page context (row 25); the web below 1024 px has three of them, Chat, Agents and Settings ([D-155](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| 49 | Strategies: the list, a version's results, members and versions, where each version runs, compare two versions ([Spec 40](40_STRATEGIES.md)) | Yes | Yes | No | No | A strategy is read where it is built and assigned; the account and paper rows already tell a person away from the PC which version runs (row 52) |
| 50 | Strategy builder: candidates, correlation, combine, results, the look at the holdout, save; reproduce and refit | Yes | Yes | No | No | It runs a backtest per candidate and a walk-forward: heavy work that starts at the PC (row 5) |
| 51 | Switch an account's version, roll back, unassign, each with its gates | Yes | Yes | No | No | It changes what an account trades, and the phone only halts ([D-111](24_DECISIONS_AND_OPEN_QUESTIONS.md)); `strategies assign` is not in the `mobile` scope |
| 52 | The version an account or a paper session runs, on their rows | Yes | Yes | Yes | Yes | It comes inside `connectors accounts` and `paper status`, which the phone already reads: no new phone command |
| 53 | Live trading views: Live (every account, its money and Halt), Orders (open and past, cancel), Positions and Logs (the account trail) (18.40 to 18.43) | Yes | Yes | Live only | Live only | The PC watches every account next to Halt ([D-128](24_DECISIONS_AND_OPEN_QUESTIONS.md)); on the tablet and the phone Live is one card an account, read only but for Halt, and Orders, Positions and Logs say "Open this on the PC" ([D-134](24_DECISIONS_AND_OPEN_QUESTIONS.md)); `connectors log` is not in the `mobile` scope |
| 54 | The schedules' runs board: every schedule's runs and fire times to come over 24 hours or 7 days, and a bot's latest runs (18.22, 18.23) | Yes | Yes | No | No | `bots schedules board` is refused for the phone ([Spec 32](32_BOT_ORGANIZATION_AND_SCHEDULES.md) section 11.1); the phone keeps each schedule's runs (row 22) |
| 55 | A broker market's symbol list: the default top 100, change it, reset it, find a symbol to add (18.44) | Yes | Yes | No | No | It changes what the PC downloads, and `data markets` is not in the `mobile` scope ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 15.6) |
| 56 | An alpha's universe: its symbols picked by filtering over several markets at one bar size (18.7) | Yes | Yes | No | No | It is part of creating an alpha (row 4) |
| 57 | Loading shown: a placeholder before the app's script runs, loading parts in the shape of the content, "Updating" on a second read and controls that show they are working (17.6) | Yes | Yes | Yes | Yes | The owner asked for loading feedback everywhere instead of a blank page ([D-135](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| 58 | Usage: stored turns, tokens and cost by harness, model or day; the limit of a harness when it is known | No screen: `vth usage summary`, or a page plugin ([Spec 41](41_EXTENSION_INTERFACES.md) section 8.6) | No screen, as on the desktop | Yes | Yes | What the agents used, read away from the PC. No harness is asked for its limits ([D-99](24_DECISIONS_AND_OPEN_QUESTIONS.md)), so the app says "The harness did not say how much is used" ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| 59 | Pickers for a chat and an agent: harness, model, reasoning level | Yes | Yes | Yes | Yes | A chat and an agent take all three on every platform ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md)); the harness's own configuration stays at the PC (row 27) |
| 60 | Permission level of a chat | No | No | No | No | Nothing at the PC enforces one: the app names it, says "Not available yet", and it cannot be pressed ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| 61 | Voice: speaking a message or hearing a reply | No | No | No | No | Nothing serves it; no button ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |

### 12.3 PC only

Everything the table marks No for the tablet and the phone stays on the PC: writing alphas, starting
heavy work, changing data, the OHLCV store, profiles, starting paper trading, connector
setup, credentials and caps, resuming a halted account, order entry and live runs, moving a bot, its
files, `AGENTS.md`, memory and own skills, editing and deleting schedules, page context, harness configuration (row 27), the jobs panel, plugins, export keys and acting,
pairing codes and device revocation, the tutorial, generating examples, setting up a book, building,
saving and assigning strategies, the live views Orders, Positions and Logs (Live is on every platform,
row 53), the schedules' runs board, the symbol lists, an alpha's universe, and the workspace tools of
section 14. With [D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md) reading runs, alphas, datasets and paper trading, controlling paper trading and
the account center are on the PC only too. Setup is in the desktop app only (12.4).

### 12.4 Desktop app only

Desktop and web are the same UI. The desktop app adds only what a browser cannot do:

| Feature | Why only desktop | State |
|---|---|---|
| Runs `vth` directly, with no server port and no browser | The app spawns the allow-listed argv ([Spec 28](28_CLI_CORE_AND_CLIENTS.md) section 5) | Built |
| Setup: choose the `vth` program and the home (`/setup`) | Only the app starts `vth` itself (`app_status`, `app_set_config` in `web/src/api/desktop.ts`) | Built |
| Native open and save dialogs for alpha files, profile YAML and exports | A browser can only upload and download; the app already depends on `tauri-plugin-dialog` | Save of an export: built (`apps/desktop/src-tauri/src/save.rs`, `saveFile` in `web/src/api/desktop.ts`); Setup's open dialogs for the `vth` program and the home: built; open of an alpha file or a profile YAML: planned |
| A system notification for each new alert of severity `warning` or `critical` (section 18.34), such as a halted live account, a paper session ended by an error or a failed run | A browser tab may be closed or asleep; the web shows the same alert as an in-page toast | Built (`tauri-plugin-notification`) |

## 13. Information architecture

### 13.1 Top-level navigation

The PC's sidebar has five sections, each opening into its views, and one system menu at its bottom
([D-128](24_DECISIONS_AND_OPEN_QUESTIONS.md), which replaces the three items of
[D-121](24_DECISIONS_AND_OPEN_QUESTIONS.md) and the placement of
[D-127](24_DECISIONS_AND_OPEN_QUESTIONS.md)). Every screen of 13.3 sits in one section, in the system
menu or outside the shell, and keeps its address wherever it sits (13.2).

| Section | Opens into, in this order |
|---|---|
| Home | Overview (S-03), with Generate examples (S-35) opening from it |
| Research | Alphas: the library (S-04) with the detail (S-05), the pool (S-06) and Alpha Studio (S-07); Strategies (S-39 to S-42); Runs (S-08) with the detail (S-09), Compare (S-10) and the book backtest (S-36); Optimize (S-11); Data: the datasets (S-12), the explorer (S-13), the download form (S-14) and a market's symbol list (S-48); Profiles (S-16) |
| Live trading | Live (S-43); Accounts: the account center (S-18) with the account detail (S-19) and the order ticket (S-20); Orders (S-44); Positions (S-45); Logs (S-46); Paper (S-17); Alerts (S-37) |
| Bots | All bots (S-21) with the bot page (S-22); Chat (S-24); then each bot with its chats and schedules |
| Schedules | Schedules (S-23) with the runs board (S-47): an entry of its own above the system menu |
| System menu | Settings (S-31; its data address opens the Storage panel of Datasets, S-38), Devices (S-29), Connections (S-28), Plugins (S-27), Tutorial (S-33), Command palette (S-34), Theme (Auto, Light, Dark), Language (English, Tiếng Việt), Update (shown when one is available; it opens Settings) |
| Outside the shell | Setup (S-32, `/setup`, the first run on the PC), the welcome page (`/welcome`, from 1024 px), Pair (S-30, the phone and the tablet) |

- **A section header only opens and closes**; it opens no view. Bots is open by default; Research and
  Live trading are open while the address is in them; a section the person opened or closed stays so,
  kept in `vt-sidebar.sections` (18.1). Home and Schedules have one view each, and their entry opens it.
- **The current view** is the entry whose address is the longest that starts the current path: the
  account detail marks Accounts, `/bots/schedules/runs` marks Schedules.
- **Halt stays in the top bar, on Home, on Live and on the account.** Each sends `connectors halt KEY`
  after the confirmation sheet of 18.19 ([D-111](24_DECISIONS_AND_OPEN_QUESTIONS.md)) and offers Halt
  for an account that is not halted yet (`can_halt`, 18.19): the top bar for every account in status
  `live`, and Home, Live and the account detail for every account they show.
- **The shell** (section 14): a top bar, the sidebar with the sections and the bots, the main view and
  the Bot Dock. The jobs list, the alerts bell and Halt are in the top bar, which no longer lists the
  views of a section. The bottom panel and the status bar are gone.
- **Language**: English or Vietnamese, in the system menu and in Settings (row 34); quant terms stay
  in English. Only the client's words change: no command or schema does.
- Profiles (S-16) is the screen of the market profiles, "for backtesting"; it is not a bot's profile.
- **The tablet and the phone** ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md)) have eight places, Feed, Agents, Chats, Live,
  Activity, Schedules, Usage and Settings (section 15, 18.2). Feed is always first; the person orders the others, and
  the order is kept on the device. There is no system menu: the computer the app is on stands under every title and
  opens the list of the paired ones ([D-151](24_DECISIONS_AND_OPEN_QUESTIONS.md)). Live is always there: without an account it says
  "No account yet". The app has no screen for Research and Paper, and an old address of one leads to a place. Optimize, Profiles, Strategies,
  Orders, Positions, Logs and the runs board stay PC only.
- The names of the design's data contract are settled in 13.4.

> The six groups of the earlier plan (Home, Research, Data, Trading, Bots, System; D-106) were replaced
> by three items (D-121), and those by these five sections and the menu (D-128).

### 13.2 Addresses

Opening a view changes the address, its path and its query string; it never opens a tab
([D-121](24_DECISIONS_AND_OPEN_QUESTIONS.md)). The address is the whole state of the view: reloading
it, opening it in another window or coming back to it shows the same view. Back and forward move
through the addresses visited: the browser's history, and the same history in the desktop app.

> As built (UX-08c, UX11-16), the web serves each view under the path of its section, and every
> address of this section opens its served address with its query kept
> (`web/src/screens/workspace/renamed.ts`): `/alphas`, `/strategies`, `/runs`, `/datasets`,
> `/profiles` and `/optimize` and their sub-paths open the same path under `/research`; `/trading`
> opens `/live`, `/connectors` opens `/live/accounts`, `/connections` opens `/live/connectors`;
> `/bots/schedules` and its runs open `/schedules`; other `/bots` paths open `/agents`; `/ohlcv`
> opens `/research/datasets?state=downloaded`; `/settings?section=data` opens
> `/research/datasets?panel=storage`. `/trading/orders`, `/trading/positions` and `/trading/logs`
> are served as written.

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
- **Nothing secret in an address.** The one private key is `account`
  (`/connectors?account=<connector>:<account>`, S-19; also the filter of `/trading/orders` and
  `/trading/logs`): it stays in the address and is removed before the address goes to the chat.
- **Length**: at most 8,000 characters. A view whose state would be longer keeps the rest in the page
  and leaves it out of the address. The SQL box's 2,000 characters fit.
- **To the chat**: the address goes with a message as its page context
  ([Spec 39](39_BOT_DOCK.md) section 9.8).
- New addresses of the earlier plan stay: `/alerts`, `/devices`, `/settings`, `/runs/book` and
  `/connectors?account=<connector>:<account>`. Generate examples gets `/examples` (S-35), and the chat
  opens one session from `/chat?session=<id>` (S-24).

The dataset addresses (Research, S-12 to S-14):

| Address | View |
|---|---|
| `/datasets` | the list (18.12); query: `state`, `venue`, `interval`, `kind`, `q` (search), `sort` |
| `/datasets/<id>` | the Table view (18.13); query: `symbols`, `from`, `to`, `columns`, `filter`, `sort`, `page` |
| `/datasets/<id>?view=chart` | the Chart view; query: `symbol`, `from`, `to` |
| `/datasets/<id>?view=sql` | the SQL view; query: `sql`, `page` |
| `/datasets/download` | the download form of a dataset with a symbol list (S-14); query: `dataset` |
| `/datasets/lists/<market>` | a broker market's symbol list (S-48, 18.44); query: `q` (a search of the list) |

For example, `/datasets/majors_60m?view=sql&sql=SELECT%20symbol%2C%20count(*)%20FROM%20data%20GROUP%20BY%20symbol`.
`/ohlcv` redirects to `/datasets?state=downloaded` ([D-122](24_DECISIONS_AND_OPEN_QUESTIONS.md)). A row
not downloaded is downloaded by its id, from the list (18.12) or through the form.

The live trading addresses ([D-128](24_DECISIONS_AND_OPEN_QUESTIONS.md), S-43 to S-46):

| Address | View |
|---|---|
| `/trading` | Live (18.40) |
| `/trading/orders` | Orders (18.41); query: `account`, `state` (`all`, the default, `open`, `filled`, `canceled`), `symbol` |
| `/trading/positions` | Positions (18.42) |
| `/trading/logs` | Logs (18.43); query: `account`, `kind` (one kind of 18.43) |

The schedules addresses ([D-129](24_DECISIONS_AND_OPEN_QUESTIONS.md), S-23 and S-47):

| Address | View |
|---|---|
| `/bots/schedules` | the list (18.23); query: `bot`, `status` (a schedule status, or `all`), `schedule` (the one open, `<bot>/<id>`) |
| `/bots/schedules/runs` | the runs board (18.23); query: `range` (`24h`, the default, or `7d`), `bot`, `status` (a run status) |

A filter at its default is left out of the address.

The strategy addresses ([Spec 40](40_STRATEGIES.md), S-39 to S-42):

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
The design numbers the screens of 2026-12-08 otherwise: its S-43 is the symbol list (S-48 here), its
S-44 to S-47 are Live, Orders, Positions and Logs (S-43 to S-46 here), and the runs board is part of its
schedules screen (S-47 here). The ids of this table are the ones the code and the tests use.

| Id | Screen | PC address | App route (tablet, phone) | Platforms | Data |
|---|---|---|---|---|---|
| S-01 | Workspace shell: the top bar, the sidebar with the five sections and the bots, the system menu, the main view | every address except `/setup` | - | D W | 18.1 |
| S-02 | App shell: the eight places in a bottom bar with More (phone) or a side rail (tablet), with the computer and its connection under each title | - | `/(tabs)` | T P | 18.2 |
| S-03 | Home: the figures, the live accounts with Halt, the latest runs and shortcuts (PC); the Feed: six cards of at most three rows (app) | `/` | `/(tabs)/index` | D W T P | 18.3 |
| S-04 | Alpha library | `/alphas` | - | D W | 18.4 |
| S-05 | Alpha detail | the dialog of `/alphas` | - | D W | 18.5 |
| S-06 | Alpha pool | `/alphas?view=pool` | - | D W | 18.6 |
| S-07 | Alpha Studio and New alpha | `/alphas/:name`, `/alphas/new` | - | D W | 18.7 |
| S-08 | Runs | `/runs` | - | D W | 18.8 |
| S-09 | Run detail | `/runs/:id` | - | D W | 18.9 |
| S-10 | Compare runs | the Compare dialog of `/runs` | - | D W | 18.10 |
| S-11 | Optimize | `/optimize`, `/optimize/:id` | - | D W | 18.11 |
| S-12 | Datasets: one list, downloaded or not, one row per broker market and bar size | `/datasets` | - | D W | 18.12 |
| S-13 | Dataset detail: Table, Chart and SQL views (SQL on the PC only) | `/datasets/:id` | - | D W | 18.13 |
| S-14 | Download data | `/datasets/download` | - | D W | 18.14 |
| S-15 | OHLCV store: removed ([D-122](24_DECISIONS_AND_OPEN_QUESTIONS.md)); its venues are rows of S-12 | - | - | - | 18.15 |
| S-16 | Profiles | `/profiles` | - | D W | 18.16 |
| S-17 | Paper | `/paper` | - | D W | 18.17 |
| S-18 | Account center: venues in two groups, Connected or Not connected, their connectors and accounts | `/connectors` | - | D W | 18.18 |
| S-19 | Account detail with halt | `/connectors?account=<key>` | `/(tabs)/live?account=<key>` | D W T P | 18.19 |
| S-20 | Order ticket | a pane of `/connectors?account=<key>` | - | D W | 18.20 |
| S-21 | Bots (PC), Agents (app) | `/bots` | `/(tabs)/agents` | D W T P | 18.21 |
| S-22 | Bot workspace (PC) and an agent's page (app) | `/bots/:id` | `/(tabs)/agents/[id]` | D W T P | 18.22 |
| S-23 | Schedules: the list, one schedule with its runs, the form | `/bots/schedules` | `/(tabs)/agents/schedules` | D W T P | 18.23 |
| S-24 | Chat | `/chat` | `/(tabs)/chat`, `/(tabs)/chat?new=1`, `/(tabs)/chat/[session]` | D W T P | 18.24 |
| S-25 | Bot Dock | the right panel | - | D W | [Spec 39](39_BOT_DOCK.md) section 9 |
| S-26 | Jobs list | the list under Jobs in the top bar | - | D W | 18.25 |
| S-27 | Plugins | `/plugins` | - | D W | 18.26 |
| S-28 | Connections (export keys, acting) | `/connections` | - | D W | 18.27 |
| S-29 | Devices | `/devices` | - | D W | [Spec 30](30_MOBILE_REMOTE.md) section 12.7 |
| S-30 | Pair | - | `/pair` | T P | [Spec 30](30_MOBILE_REMOTE.md) section 12.8 |
| S-31 | Settings and update | `/settings` | `/(tabs)/settings`, `/(tabs)/settings/[page]`, `/(tabs)/computers`, `/(tabs)/computers/[id]` | D W T P | 18.28 |
| S-32 | Setup | `/setup` | - | D | 18.29 |
| S-33 | Tutorial | `/tutorial` | - | D W | 18.30 |
| S-34 | Command palette | an overlay over every view | - | D W | 18.31 |
| S-35 | Generate examples: the action, its confirmation and its progress | `/examples`, from the Overview empty state and the palette | - | D W | 18.32 |
| S-36 | Book backtest form | `/runs/book` | - | D W | 18.33 |
| S-37 | Alerts: the list, the top bar's bell and Home's Unread alerts figure (PC); Activity: the alerts with what agents did or ask (app) | `/alerts` | `/(tabs)/activity` | D W T P | 18.34 |
| S-38 | Data settings and cache: memory used, the budget, the entries, the SQL limits | `/research/datasets?panel=storage` (`/settings?section=data` and `/settings?tab=data` open it) | - | D W | 18.35 |
| S-39 | Strategies: every strategy, its newest version and where its versions run | `/strategies` | - | D W | 18.36 |
| S-40 | Strategy builder: candidates, correlation, combine, results, save | `/strategies/new` | - | D W | 18.37 |
| S-41 | Strategy detail and versions | `/strategies/:name` | - | D W | 18.38 |
| S-42 | Switch an account's version | a dialog over S-19 or S-41 (`assign` in the query) | - | D W | 18.39 |
| S-43 | Live: every account with its money, orders, positions, last order and Halt; one row an account, read only but for Halt (app) | `/trading` | `/(tabs)/live` | D W T P | 18.40 |
| S-44 | Orders: the open and past orders of every account, with Cancel | `/trading/orders` | - | D W | 18.41 |
| S-45 | Positions of every account | `/trading/positions` | - | D W | 18.42 |
| S-46 | Logs: every account's orders and events, and who did each | `/trading/logs` | - | D W | 18.43 |
| S-47 | Schedule runs board: every schedule's runs and fire times over 24 hours or 7 days | `/bots/schedules/runs` | - | D W | 18.23 |
| S-48 | A broker market's symbol list | `/datasets/lists/:market` | - | D W | 18.44 |
| S-49 | Usage: it says "Not available yet" | - | `/(tabs)/usage` | T P | row 58 of 12.2 |

The app route of a screen the app had before ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md)) leads to the place that replaced it, and one without
a place to the Feed: `/bots/<id>` to the agent, `/bots/<id>/schedule/<schedule>` to the schedule, `/connectors` and `/paper` to
Live, `/alerts` to Activity. An alert about something that only the PC shows says "Open this on the PC".

### 13.4 Names settled after the design round

The design round of 2026-12-07 drew its screens on a data contract of its own and marked each field
no spec had. Each one is settled here against the specs ([D-127](24_DECISIONS_AND_OPEN_QUESTIONS.md)):
**added** (the spec gains it, under the name given), **renamed** (the spec's name replaces the
design's), **rejected** (not served; the row says what the screen does instead) or **holds** (the spec
has it already, under that name). The name in the third column wins. A gap of the design's contract
that this table does not list is read the same way: the schema of section 18 wins, and a field it
lacks is not served until a spec adds it. The rounds of 2026-12-07 (datasets) and 2026-12-08
(sidebar, live trading, Home, schedules) are settled the same way, and their rows name the decision
([D-128](24_DECISIONS_AND_OPEN_QUESTIONS.md) to [D-131](24_DECISIONS_AND_OPEN_QUESTIONS.md),
[D-133](24_DECISIONS_AND_OPEN_QUESTIONS.md)).

| Area | The design assumed | The spec's name, which wins | Outcome | Where |
|---|---|---|---|---|
| Datasets | a `catalog` beside `items` (`CatalogEntry`) | one list: rows of `items` in state `not_downloaded`, one per broker market and bar size, id `<market>_<bar>` (`data list --all`); [D-131](24_DECISIONS_AND_OPEN_QUESTIONS.md) replaced the rows per source market and their `download` field | renamed | 18.12, Spec 27 sections 14.1 and 15.5 |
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
| Datasets | the codes `SQL_READ_ONLY` and `SQL_ERROR`, with a problem on `line` | one code, `SQL_ERROR`, with `details.reason`: `not_select` for a write, `syntax` (the engine's first line), `forbidden`, `timeout`, `memory`, `too_long`, `unsupported` (Windows and macOS); no line field | renamed; the line rejected | Spec 27 section 13.4 |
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
| Profiles | `kind` | `kind`: `spot`, `stock` or `future`, default `spot`; `profiles list` and `show` also give `profile_hash` | holds | 18.16, Spec 07 section 10.2 |
| Profiles | `settlement_days`, read as 0 when absent | `settlement_days`, for `stock` only (0 to 5, required there); null for `spot` and `future`, shown as "-", never as 0 | holds; the 0 rejected | 18.16, Spec 07 section 10.2 |
| Profiles | `slippage_bps` on a profile | none: slippage is a backtest setting (`slippage_bps`, default 5.0); the worked round-trip cost uses it and says "backtest slippage, 5 bps" | rejected | 18.16, Spec 10 section 3 |
| Metrics | `fee_rate`, `turnover`, `win_rate` and `round_trips` on run rows, books, legs, optimization steps and Compare | the same keys of `metrics`; `fee_rate` is fees paid over the starting cash | holds | 17.5 |
| Metrics | the paper session's figures | `metrics` in `paper status`: a `MetricsLine` over the session so far, or null | added | 18.17 |
| Metrics | the Home's equity line | `paper.curve`, the newest 60 rows of `paper table equity`, oldest first | added, then removed with the PC's Home cards by [D-128](24_DECISIONS_AND_OPEN_QUESTIONS.md) | 18.3 |
| Chat | `ChatWork`, a turn's time and steps | `work` of a chat session: `state` (`working`, `waiting`, `failed` or `done`), `activity` (a word of a fixed list), `since` and `needs`; a turn's steps are its `items` ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md)) | renamed | 18.24, Spec 29 section 5.4 |
| Chat | `ChatNote`, a memory note written or a task handed on | none: the stream has no such event; a bot's writes are in `bots audit` | rejected | Spec 31 |
| Chat | whether a bot's chat takes a harness and a model | yes: `chat send --harness --model --reasoning`; a bot's new session takes them, else the bot's own (Spec 31), and an existing one changes as Spec 29 section 5.3 says; the PC shows the pickers on every session, and the app's New chat has them for every agent | holds | 18.24 |
| Chat, shell | `workstation`, the PC's name | `server_name`: `server.name` of `remote status` (`serve --remote --name`, by default the host name); null while the remote server is off, and then the name is not shown | renamed | 18.1, 18.24 |
| Chat | `ChatAttachment`, things to attach | page context: the picked run's or dataset's address, sent with `--context-url`, one a message, on the PC only; the list is the newest rows of `runs list` and `data list` | renamed | 18.24, Spec 29 section 6.3 |
| Shell | `SidebarBot.running`, a turn runs | none on a bot: a chat session has it, `work.state` is `working`; the PC's sidebar still marks a bot busy while this window streams a turn of it, as the dock does (`busy`) | renamed | 18.1, 18.24, Spec 39 section 9.4 |
| Shell | `SidebarBot.activity`, what a bot is on | none on a bot: `work.activity` of its chat session, a word of a fixed list, never a command line or a file path | renamed | 18.24, Spec 29 section 5.4 |
| Shell | `SidebarBot.automations` | `schedules`, from `bots schedules list` | renamed | 18.1 |
| Shell | `accounts` in the shell | `accounts`: key, environment and status of each row of `connectors accounts`, which the shell reads already | added | 18.1 |
| Shell | `onHalted`, an event when an account halts | none: the shell reads `connectors accounts` every 30 s and the alerts every 15 s; a halt sent from this window takes the account from its answer | rejected | 18.1 |
| Shell | the palette action `show_jobs`, in place of `toggle_panel` | `show_jobs`: the bottom panel is gone | renamed: the design's name wins | 18.31 |
| Shell | the palette actions `toggle_sidebar` and `halt_account` | the same; `halt_account` asks with the sheet of 18.19 | added | 18.31 |
| Shell | a palette entry's `id`, `group`, `keys`, `account`, `confirm`, and a list of recent entries | the same, kept by the client; the recent ids are kept in `vt-workspace` | added | 18.31 |
| Shell, Home | "can be halted" read from `status === "live"` | `can_halt`: an account that is not halted yet, whatever its status (a halt only stops orders, D-111) | renamed | 13.1, 18.19 |
| Home | `venues[].datasets`, in place of `series` | `datasets`: the downloaded datasets of each venue, from `data list`; `ohlcv catalog` stays for `counts.bars` | added: the design's name wins; then removed with the PC's Home cards by D-128 | 18.3 |
| Home | `paper.alpha` | `alpha`, from `session.alpha` of `paper status` | added | 18.3 |
| Addresses | `mode=sql`, `tab=pool`, `f=`, `status=` on the dataset list, `order=` | `view=sql`, `view=pool`, `filter=`, `state=`, `dir=` | renamed | 13.2 |
| Shell (D-128) | `nav`, the three items | `sections`: Home, Research, Live trading, Bots and Schedules with their views, a fixed list in the client (13.1) | renamed | 13.1, 18.1 |
| Shell (D-128) | `WorkspaceSession` version 3, without `last` | the same: `vt-workspace` keeps `recent` only | added: the design wins | 14.7, 18.1 |
| Shell (D-128) | `vt-sidebar.sections`, the sections open or closed | the same | added: the design wins | 14.2, 18.1 |
| Shell (D-128) | the top bar's links to the views of an item | none: the sections hold the views | removed | 14.1 |
| Shell | the language in the system menu | `locale`, `en` or `vi`, as in Settings | holds | 13.1, 18.28 |
| Home (D-128) | `best`, `venues`, the alerts card and `paper.curve` on the PC | none | removed: the design wins | 18.3 |
| Home (D-128) | `counts.alphas_with_runs` and `counts.bars` | none: the Home shows no count, and `counts` only tells an empty home | rejected | 18.3 |
| Home (D-128) | the four figures | live accounts from `live`, paper from `paper`, jobs running from the shell's `jobs`, unread alerts from `alerts list --limit 0` | holds | 18.3 |
| Home (D-128) | the metrics of each latest run | the keys of the metrics line (17.5) on each row of `runs list` | holds | 18.3 |
| Home (D-128) | the shortcuts ("Go to") | a fixed list in the client | added | 18.3 |
| Live (D-128) | `TradingBook`, one read of every account's orders, positions and logs | none: each account loads on its own, so one slow venue holds back only its own rows | rejected | 18.40 to 18.43 |
| Live (D-128) | `profit_today` and the total "Real profit today" | `day.total_pnl` of `connectors account KEY --day`, from the day's fills: no equity is stored at the start of a day. The total is only in the kept `trading-live` screen | renamed | 18.40 |
| Live (D-128) | a position's `profit` | `unrealized_pnl` of `connectors account`, null with its reason | renamed | 18.42 |
| Live (D-128) | a position's `weight` | none: a position's prices are in the instrument's quote currency, which nothing names or converts | rejected | 18.42 |
| Live (D-128) | `currency`, `equity`, `open_orders`, `positions`, and money totals over the live accounts | the same: from `connectors account` and `connectors orders --open`; a total adds amounts of one currency only | holds | 18.40 |
| Live (D-128) | `last_order` | the newest row of the order audit that was sent (`history` of `connectors orders KEY`) | renamed | 18.40 |
| Orders (D-128) | `TradingOrder.open` | the order is in `open_orders`; the other orders come from the audit's `history` | renamed | 18.41 |
| Orders (D-128) | `TradingOrder.price` | `avg_fill_price`, else `limit_price`, else the fills' `price` | renamed | 18.41 |
| Orders (D-128) | the state filter value `cancelled` | `canceled`, as the status `CANCELED` | renamed | 13.2, 18.41 |
| Logs (D-128) | `LogLine.who` | `actor` of `connectors log` | renamed | 18.43, Spec 33 section 14.6 |
| Logs (D-128) | `LogLine.file` | none: no raw file is shown | rejected | 18.43 |
| Logs (D-128) | the kind `switch` | the rows of `strategies history KEY` (`by`, `at`), merged by the client | renamed | 18.43 |
| Schedules (D-129) | `ScheduleItem.bot_name` and the `bots` lists of `SchedulesView` and `RunsBoard` | not in the answers of `bots schedules list` and `board`: the screen joins `bots list` for the names and the bot filter; `board`'s schedules and runs carry `bot_name` | rejected | 18.23 |
| Schedules (D-129) | a department filter | none on the screen; `--department` stays at the terminal | holds | 18.23 |
| Schedules (D-129) | the address keys `state=` and `open=` | `status=` and `schedule=` | renamed | 13.2 |
| Schedules (D-129) | `TriggerInput` with `weekdays` | the options `--repeat`, `--time`, `--days`, `--month-day` and `--tz`; `days` in place of `weekdays` | renamed | 18.23, Spec 32 section 10.6 |
| Schedules (D-130) | `ScheduleInput.id` | none: `add` makes the id from the name | rejected | 18.23 |
| Schedules (D-133) | no expression on the screens | a `cron` trigger is shown read only, with its words; the form offers once, every and repeats | holds | 18.23 |
| Chat (D-129) | `schedule_run` on a session | the session's `schedule_id`, the schedule's name from `bots schedules list`, and the start of its run from `bots schedules runs`, else the session's `created_at` | renamed | 18.24 |
| Chat (D-129) | the run's `trigger` on that line | the `trigger` of the run in `bots schedules runs` whose `session_id` is the session: "run by hand" or "run" | holds | 18.24 |
| Bot page (D-129) | the bot's runs | `bots schedules board --bot ID --range 7d`: the latest 10 runs, of a prompt (its session) or of a command (its log) | added | 18.22 |
| Bots (D-130) | an id made in the browser (`botIdOf`), and `BOT_EXISTS` on a name | none: `bots create` makes the id from the name, and names may repeat | rejected | 18.21 |
| Datasets (D-131) | the kind `broker` | `market` | renamed | 18.12, Spec 27 section 10.4 |
| Datasets (D-131) | `market_id`, `broker`, `broker_name`, `type`, `listed` on a row | the same, on `data list` and `data show` | added | 18.12, Spec 27 section 15.5 |
| Datasets (D-131) | `MarketSymbols` and `SymbolEntry` | the same, from `data markets list`; a `SymbolEntry` also has `source_market` | added | 18.44, Spec 27 section 15.3 |
| Datasets (D-131) | `value_per_day`, a mean over 30 days, never null | the traded value of the 24 hours read when the market was ranked; `null` where the source serves none | renamed | 18.44, Spec 27 section 15.3 |
| Datasets (D-131) | `category`, a sector or a coin group | `null` for every symbol: no source serves one, so the category filter shows none | holds; the values rejected | 18.7, 18.44 |
| Datasets (D-131) | `UniverseApi.markets`, `setList`, `resetList`, `find` | `data markets list`, `set`, `reset`, `find` | renamed | 18.44, Spec 27 section 15.6 |
| Alphas (D-131) | `Universe`, `UniverseFilter`, `instrumentKey` | the same, in the alpha's `data=` | added | 18.7, Spec 27 section 15.7 |
| Alphas (D-131) | `universe` on `LibraryRow`, `StudioView` and `NewAlphaRequest` | `universe` on `alphas list` and `show` (`null` for an alpha over `instruments`); `alphas new --data` | added | 18.4, 18.7 |
| Alphas (D-131) | `setUniverse`, answering `StudioSetup` | `alphas save NAME --data`, answering with the alpha, `profiles` and `currency`; `capital` stays the Studio's | renamed | 18.7 |
| Alphas (D-131) | `RunRequest.universe`, in place of `--dataset` | none: a run with no dataset reads the alpha's saved universe (`backtest --alpha NAME`); Studio saves the universe first | rejected | 18.7 |

The OHLCV screen (S-15) is removed ([D-122](24_DECISIONS_AND_OPEN_QUESTIONS.md)); its parts go here:

| It had | Now | Where |
|---|---|---|
| its address, `/ohlcv` | redirects to `/datasets?state=downloaded`, not to the bare list | 13.2 |
| the store's totals | the list header: datasets downloaded, datasets not downloaded, and the size on disk (the sum of `size_bytes`), from `data list --all` | 18.12 |
| Sync a market | Refresh on a venue dataset (`data refresh ID`); `ohlcv sync` stays for the terminal and the bots | 18.12 |
| a panel built from series | Combine on the dataset list (`ohlcv panel`, above) | 18.12 |
| Delete series | Delete datasets, with "Also remove its bars from the store" | 18.12, Spec 27 section 14.3 |
| the coverage bar and the table of series | gone; `ohlcv catalog` stays for the terminal and the bots (the Home's bar count went with D-128) | 18.15 |

## 14. Layout rules (PC)

### 14.1 Regions

```
+---------------+-----------------------------------------------------------------+
| sidebar       | top bar: Offline . Jobs . paper . live, Halt . bell . Dock      |
|               +-----------------------------------------------+-----------------+
| Home          | the main view: one address                    | Bot Dock        |
| Research    v |                                               | (Spec 39        |
|  Alphas ...   |                                               |  section 9)     |
| Live trading v|                                               |                 |
|  Live ...     |                                               |                 |
| Bots        v |                                               |                 |
|  All bots     |                                               |                 |
|  Chat         |                                               |                 |
|  a bot        |                                               |                 |
|   chats       |                                               |                 |
|   schedules   |                                               |                 |
| Schedules     |                                               |                 |
| menu          |                                               |                 |
+---------------+-----------------------------------------------+-----------------+
```

The drawing shows the regions only; how they look is the design round's
([D-127](24_DECISIONS_AND_OPEN_QUESTIONS.md), [D-128](24_DECISIONS_AND_OPEN_QUESTIONS.md)).

1. **The base is the Bot Dock layout** ([D-106](24_DECISIONS_AND_OPEN_QUESTIONS.md)): the sidebar on
   the left, the main area, the dock on the right ([Spec 26](26_PYTHON_API_AND_VITE_UI.md) section 9.2.2,
   [Spec 39](39_BOT_DOCK.md) section 9). The top bar and the main view live inside the main area;
   nothing moves the dock or the sidebar.
2. **The top bar** shows, left to right: "Offline" while the server does not answer, **Jobs** with the
   number of running and queued jobs, which opens the jobs list (14.5), the paper state, each account
   in status `live` with **Halt** (13.1), the alerts bell with the unread count in the colour of the
   worst unread severity (18.34), and the Bot Dock button, with a dot while a turn runs in a hidden
   dock. It lists no views: the sidebar's sections hold them
   ([D-128](24_DECISIONS_AND_OPEN_QUESTIONS.md)). An item opens its screen; its data is in section 18.1.
3. The view's address has a copy button in the top bar, because the desktop app shows no address
   otherwise. The design round of 2026-12-07 did not draw it; the next one does.

### 14.2 Navigation

- **The sidebar** holds the product's name, the five sections of 13.1 with their views, the bots and,
  at the bottom, the system menu. It is 256 px wide and drags from 208 to 400 px; its button or
  Ctrl+B hides it. Its width, whether it shows, which sections are open and which bots are open are
  kept per device in `vt-sidebar` (14.7).
- A click on a view opens its address (13.1). A section header opens and closes the section and opens
  no view; Home and Schedules, with one view each, open it ([D-128](24_DECISIONS_AND_OPEN_QUESTIONS.md)).
  When the address moves into a closed section, the section opens again.
- Under Bots, after All bots and Chat: each bot with its chats (the Home chat first, then the newest,
  five shown, then "N more") and its schedules, each group folding away; a search over the bots,
  their chats and their schedules, which opens the section; 50 bots shown, then "Show more"; and
  "+ New bot" ([Spec 39](39_BOT_DOCK.md) section 8.2).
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
  the system menu; language to the system menu and Settings (S-31). The clock is gone, and so is a
  job's Output tab: a run's events show on its detail (S-09).

### 14.6 Narrow windows

| Main area width | Layout |
|---|---|
| 900 px and up | the sidebar, the main view, and the dock beside it |
| below 900 px | the sidebar is hidden until its button opens it over the page; the dock is a full-width sheet (as built); the top bar's items show their short form; a view with two parts shows one above the other |

The feature set never changes with the width (12.1).

### 14.7 Sessions

Two things are called sessions, and they are kept apart:

- **The workspace session**: the palette's recent entries (version 3 keeps no last address per item:
  a view is one click away in its section, [D-128](24_DECISIONS_AND_OPEN_QUESTIONS.md)). Stored in
  `localStorage` key `vt-workspace` (section 18.1), read and written in try/catch like `vt-sidebar` and
  `vt-dock`, restored on load. It holds ids only, never data. `vt-sidebar` keeps the sidebar of 14.2
  for this device.
- **Bot sessions**: the chat sessions of a bot in the dock (Home first), as built
  ([Spec 26](26_PYTHON_API_AND_VITE_UI.md) section 9.2.2, [Spec 39](39_BOT_DOCK.md) section 9).
  **A renewed Home is followed.** A page that renewed the Home of an agent (the agent's page, the list
  of agents, Chat) tells it to the dock of the same window. An open dock that shows that Home reads
  again and shows the new one; the old one is under History. The draft stays. A turn that still runs
  goes on in the old Home, and the new Home takes messages meanwhile. A dock on another agent or
  another session does not change, and a hidden one reads when it is shown. A session that is deleted
  or renamed on another page is not told.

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

The app takes the accepted phone and tablet design ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md)). The width class decides the
layout; the feature set is the same on both (12.1).

| Width class | Width | Navigation | Content |
|---|---|---|---|
| Phone | below 700 pt | a bottom bar: the first four places and More, a sheet with every place and their order | one column; a page opened from a list is a stacked screen with Back |
| Tablet | 700 to 1 099 pt | a side rail with all eight places and Arrange at its foot | one column: an open chat replaces the list; Agents shows the list and the open agent side by side |
| Tablet, wide (in landscape) | 1 100 pt and up | the same side rail | the list and what is open in it side by side, in Chats, Agents, Live, Activity, Schedules, Settings and Computers; the Feed in two columns that read down and then across |

- The current width decides, not the device: a phone turned to landscape 700 points wide or more
  gets the side rail, with the same features. Rotating keeps what is open.
- Touch targets are at least 44 by 44 points; no action needs hover; pull to refresh on every list.
- The live halt asks for confirmation in a sheet that names the account, and with several computers paired the
  computer too ([D-151](24_DECISIONS_AND_OPEN_QUESTIONS.md)).
- Alerts are in the place Activity and, the newest unread ones, in a card of the Feed ([Spec 30](30_MOBILE_REMOTE.md)
  section 14.9). There is no bell, and no badge on the bar or the rail.
- A screen the phone may not open (a PC-only feature) is not shown; a link to one shows "Open this on
  the PC".
- **Edges and keyboard**: content starts below the status bar and ends above the home indicator, and keeps clear of both
  sides, also in the bar, More, every sheet and every question; a message box, its Send and the fields of a question
  stay above the keyboard. Every label fits at 320 to 411 points, in English and Vietnamese, at the largest text size.
  An amount is never cut: a long one takes a line of its own, and clear space stays between it and the figure beside it.
- **The look**: a screen opens with a large title and, under it, the name of the computer the app is on and its connection as a
  dot with a word, which leads to the computers. Lists are grouped rounded lists and a detail is grouped cards; a
  state is a dot with a word (16). A list that searches has a search bar floating above it, and its filters open in a
  bottom sheet. More, every picker and the question of Halt are bottom sheets, and Halt keeps its words, states and
  confirmation (18.19). The buttons at the foot of a sheet, and of a question on a phone, are as wide as the foot, one under
  the other; on a tablet a question stands in the middle with its buttons in a row. An add button floats where a screen adds something the phone may add (New chat, 18.24).
  Every empty list says so in the same way: a mark, a title and a line in the middle of the screen.
  The native window of a sheet, a question or a popup is drawn in one file, `window.tsx`. On iOS it opens and closes at once and
  the app slides the sheet in it: a window that the system still slides in when its page goes stays over the app, unseen, and
  takes every tap. With reduced motion or a screen reader nothing slides. Android keeps the motion of the system.
  What stands in such a window takes no tap until the window stands still at its place, on iOS and on Android: a button that
  is still moving can lie under a finger that means another one. The shade and the back button close it from the start. The
  button that changes something waits half a second more than the opening of the question, also where nothing slides, so
  that the second tap of a double tap neither halts nor deletes (HALT-R5 in `apps/mobile/src/logic/logic.json`).
  A page stays mounted under the one that opens over it, so only the page in front shows a sheet or a question of its own.
  A question of Halt ends when another page comes over it; a halt on its way goes on, and its failure is told on the page in front.
- **The person's own look**: a colour for links and marks, a text size and how close the rows are, kept on the device; a
  row is never under 44 points. Settings, Appearance sets them (18.28).
- **Left out of the app**, as no phone command gives their data ([Spec 30](30_MOBILE_REMOTE.md) section 4.1): the jobs
  (row 28), the runs board of Schedules (row 54), a market's symbol list (row 55), a search of runs by id (18.8), and
  voice and attached files in a message.
- **Loading** follows 17.6 on the app as on the PC: the launch screen and the shell's shape before
  the first screen, a loading part shaped like the content, "Updating" on a second read and busy
  controls.

**The web below 1024 px** ([D-155](24_DECISIONS_AND_OPEN_QUESTIONS.md)) is this shell with the three places that it serves: Chat, Agents and Settings, in
the person's own order and with none that is always first. Under 700 px they stand in a bottom bar with More; from 700 px in
a side rail with Arrange at its foot. It starts on `/chat`, whatever the order, and every address that it does not have is
replaced by `/chat` in the history. Nothing of it changes a window of 1024 px or more. One table,
`web/src/screens/app-shell/places.ts`, names the places for the bar, the rail, More, Settings and the addresses.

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

**Type** (FINAL-77). The web and the desktop app draw their text in Inter, the font of the design: the package
`@fontsource-variable/inter` at one pinned version. Its files are part of the build, so no request goes to another host
and the font is there offline. The body and every control take their family from `--font-family-sans`; code and numbers
keep `--font-family-mono`, and no other rule of `web/src` names a family. The body's size and line height are
`--font-size-md` and `--line-height-normal`. Before it draws, the page waits at most one second for the latin, latin-ext
and vietnamese subsets; a font that is not there by then never holds the page back, and until it arrives the next family
of the token is shown. The text of the font's licence (SIL OFL 1.1) is part of the built app, which the page names with
`<link rel="license">`. The phone app is not covered here.

## 17. Screen states and the data contract

### 17.1 The four states

Every data screen is in exactly one state:

| State | When | Shows |
|---|---|---|
| `loading` | the first fetch runs and nothing is cached | the loading parts of 17.6 in the shape of the content, never a blank area; after 10 s, "Still working..." |
| `empty` | the command succeeded with no items | the screen's empty text and, on the PC, one primary action |
| `error` | the command failed | the error's `message` and `problems` verbatim and a Retry button; on the app, a refused command shows "Not available from the phone" ([Spec 30](30_MOBILE_REMOTE.md) section 6.8) |
| `full` | data to show | the screen |

A refresh never blanks data already shown: the old data stays, marked stale and with "Updating"
(17.6), until the new data arrives (the rule of [Spec 30](30_MOBILE_REMOTE.md) section 6.8, now for
the PC too). The app also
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
  `paper status`). The same keys on every platform.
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

### 17.6 Loading, updating and busy

On every platform the page is never blank while an answer is on the way, and a control that started
something shows it ([D-135](24_DECISIONS_AND_OPEN_QUESTIONS.md)).

| Case | What shows |
|---|---|
| The app's script has not run yet | the first-load placeholder (below) |
| A first read, with nothing to show yet | loading parts in the shape of the content: the `loading` state of 17.1 |
| A second read with the data on the page: a refresh or a filter change | the data, marked stale, and an "Updating" mark at the top from 250 ms on, so a quick answer shows none |
| A timed re-read (Home, the jobs list, alerts, polling of Spec 30 section 6.8) | the data only: no mark |
| An action the person started | the control itself, busy |
| Work whose share done is known: a run, a download, an install, Generate examples | a progress bar with its figure |

**Loading parts.** One set, the design's `Skeleton` with a `shape`, a `label` that names what loads
and a number of `rows`, in `web/src/design/` and, rewritten for React Native, in
`apps/mobile/src/design/`; the same parts in both themes. On the tablet and the phone, `table` and
`rows` draw as `grouped`, so a screen names its shape once.

| Shape | Looks like | Used on |
|---|---|---|
| `figures` | labels over numbers side by side, two columns when narrow | run detail, alpha detail, alpha pool, paper, strategy detail |
| `table` | a heading line, then rows of cells with hairlines | runs, alphas, datasets, a dataset's rows and SQL, the symbol list, strategies and the builder, bots, bot files, schedules and their runs, alerts, Live, Orders, Positions, Logs, an account's orders and fills, the ticket's open orders, paper positions and fills, profiles, devices, a run's trades, Compare's metrics, Optimize's steps, pool members, the switch's gates, the jobs list |
| `grouped` | a rounded list: a dot, two lines and a short value at the end | Home and the shell on the tablet and the phone, and every `table` and `rows` there |
| `rows` | bars of different widths | the PC Home's cards, the sidebar's bots, filter lines, form pickers, connector venues, dialog fields, the data and update parts of Settings, a run's setup and checks |
| `cards` | boxes with a title bar and three lines | plugins, an account's balances and positions |
| `detail` | a name, a line under it, then label and value pairs | a bot, an account, a schedule, an alert, a dataset, the devices' server, Settings, Setup, Connections, an open profile, a strategy |
| `chart` | axis ticks, grid lines, the area under a curve, dates | run detail, a book's legs, Compare, alpha detail and pool, paper, a dataset's chart, a strategy and the builder |
| `text` | lines of a paragraph, the last one short | a bot's profile and memory files |
| `code` | line numbers and indented lines in a box | Alpha Studio's editor, New alpha's preview |
| `chat` | the question on the right, the reply's lines on the left | Chat and the Bot Dock |

- A number not read yet (Home's figures, Optimize's combination count) is one bar in its place
  (`FigureBar`).
- A screen reader hears "Loading" once, politely, for the first part of a load; the other parts
  carry their name and stay quiet. The light that moves over the bars stops under reduced motion.
  After 10 s a part adds "Still working..." (17.1).
- The Tutorial and the command palette read no data and have no loading part.
- Each part of a screen with several sources loads, and fails, on its own (18.3).

**Busy controls.** A button whose action is on the way shows a spinner, in place of its icon or
inside it, keeps its width, and ignores a second press until the answer. When its busy words are
longer ("Stop" to "Stopping..."), it keeps the old words on screen and reads the new ones out. A
switch whose change is on the way turns a ring on its thumb (the schedules' switch on the app).
Cancel and the buttons beside a busy one are disabled where leaving would lose the answer. Halt, Stop
and Stop and flatten keep their words and confirmations: Halt shows "Halting..." in its sheet
(18.19).

**The first load on the PC** (`web/index.html`, the same file in the browser and the desktop app):

- `index.html` draws the shape of the shell at once, from its own styles and with no request: the
  top bar and the sidebar from 1024 px; below that the side rail with its three places and Arrange at the foot, and under
  700 px the bottom bar with its three places and More (section 15). It follows the kept theme
  (`vt-theme`) or the system's, and the kept language (`vt-locale`), and says "Loading" to a screen
  reader. The app replaces it when it draws.
- The stylesheet does not hold back the first paint: the build turns the built
  `<link rel="stylesheet">` into a preload, and the app's script turns it into a stylesheet and
  draws once it has loaded. `index.html` has no `on...` attribute and no `style` attribute, only
  `<style>` and `<script>` elements, which the desktop app's build hashes into its content security
  policy (`script-src 'self'`), as it does the theme script today.
- If the script or the stylesheet fails to load, or the app throws before it draws, the placeholder
  says "The app did not load" with Reload; after 15 s without the app it adds "Still loading" with
  Reload.

**The first load on the app** (`apps/mobile`): the system's launch screen in the theme's `bg` (from
`app.json`, with no new dependency), then, while the connection is being checked (Spec 30 section
6.6), the shell's shape with `grouped` parts in place of today's spinner.

The design's "Slow answers" switch (its "Design review aid" menu) is a tool of the design's review,
not part of the product: no menu of the PC or the app has it.

## 18. Screen data

### 18.1 Workspace shell (S-01)

Sources: `["version"]` (`vt.version.v1`, every 15 s, as built), the jobs list (section 18.25),
`["paper", "status"]` (every 15 s), `["connectors", "accounts"]` (every 30 s),
`["alerts", "list", "--limit", "0"]` (every 15 s; section 18.34), `["remote", "status"]` (every
30 s; a gateway command after [Spec 30](30_MOBILE_REMOTE.md) section 12.5), `["update", "check"]`
(as built: once per page load, without `--force`, through `useUpdateCheck`; on desktop the app's own
check, `appCheckUpdate`); for the sidebar's bots `["bots", "list"]`,
`["chat", "sessions", "list", "--limit", "100"]`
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
  // D-128: the five sections and their views (13.1), a fixed list in the client
  sections: { id: "home" | "research" | "live" | "bots" | "schedules"; label: string;
              views: { id: string; label: string; address: string }[] }[];
  current: { section: string; view: string } | null;   // the entry the address falls under (13.1)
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

interface WorkspaceSession {          // localStorage "vt-workspace", version 3 (D-128)
  version: 3;
  recent: string[];                   // the palette's last entries, by id, newest first, at most 10 (18.31)
}

interface SidebarState {              // localStorage "vt-sidebar", per device (14.2)
  width: number;                      // 208 to 400 px; 256 by default
  hidden: boolean;
  sections: Partial<Record<"research" | "live" | "bots", boolean>>;   // what the person chose; a section
                                      // not named: Bots open, Research and Live trading open while the
                                      // address is in them (13.1)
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
 "sections": [{"id": "home", "label": "Home",
               "views": [{"id": "overview", "label": "Overview", "address": "/"}]},
              {"id": "research", "label": "Research",
               "views": [{"id": "alphas", "label": "Alphas", "address": "/alphas"},
                         {"id": "data", "label": "Data", "address": "/datasets"}]}],
 "current": {"section": "research", "view": "data"},
 "system_menu": [{"id": "settings", "label": "Settings", "address": "/settings", "badge": null},
                 {"id": "devices", "label": "Devices", "address": "/devices", "badge": null},
                 {"id": "connections", "label": "Connections", "address": "/connections", "badge": null},
                 {"id": "plugins", "label": "Plugins", "address": "/plugins", "badge": null},
                 {"id": "tutorial", "label": "Tutorial", "address": "/tutorial", "badge": null},
                 {"id": "palette", "label": "Command palette", "address": null, "badge": null},
                 {"id": "theme", "label": "Theme", "address": null, "badge": null},
                 {"id": "language", "label": "Language", "address": null, "badge": null},
                 {"id": "update", "label": "Update to 0.3.1", "address": "/settings", "badge": 1}],
 "address": "/datasets/majors_60m?view=sql"}
```

The example cuts `sections` to two of five and their views to two each; the full list is 13.1.
The menu lists its entries in this order. Update shows only while `update.available`, and opens
Settings, where the update runs; Devices carries `remote.pending_codes` as its badge while a pairing
code is shown; Theme offers Auto, Light and Dark; Language offers English and Tiếng Việt and sets
`locale` as Settings does. The menu's header is `server_name` and the version; without a name it
shows the version only.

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
{"version": 3, "recent": ["action:show_jobs", "dataset:majors_60m"]}
```

```json
{"width": 256, "hidden": false, "sections": {"live": false}, "bots": {"father": true, "quant": false}}
```

States: each top bar item has its own state; an item whose source fails shows `-` with the error as
its tooltip, and the shell never blocks on it. `paper.state` is `none` when `paper status` answers
that there is no session. The bell shows no count until its first answer, and feeds the notifications
of section 18.34. The sidebar's bots load on their own: a skeleton, then the bots, or "Bots did not
load" with Retry; with no bot but the Father it shows the Father alone. A missing or unreadable
`vt-workspace` opens Overview; one of version 1 (tabs and panes) or version 2 (`last` per item) is
read once for its `recent` and written back as version 3, and the window opens at the address it was
given, else Overview. A missing or unreadable `vt-sidebar` gives the defaults above; its old
`section` flag (the Bots group open) is read as `sections.bots`.

### 18.2 App shell (S-02)

Built ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md)). Source: the connection machine of [Spec 30](30_MOBILE_REMOTE.md) section 6.6, the
person's choices on the device, and `["alerts", "list", "--limit", "0"]` (when the app becomes active, then every
30 s; Spec 30 section 14.9), which tells the Feed and Activity that there is something to read.

```ts
type PlaceId = "feed" | "agents" | "chats" | "live" | "activity" | "schedules" | "usage" | "settings";

interface AppShellView {
  width_class: "phone" | "tablet" | "tabletWide";  // section 15
  connection: "checking" | "connected" | "reconnecting" | "unreachable" | "offline";
  computer: string;         // the name of the computer the app is on
  places: PlaceId[];        // all eight, each once, "feed" first; the first four are in the bar
}
```

```json
{"width_class": "phone", "connection": "connected", "computer": "workstation",
 "places": ["feed", "agents", "chats", "live", "activity", "schedules", "usage", "settings"]}
```

States: `unpaired` shows the Pair screen (S-30) instead of the shell; the banners are those of Spec 30
section 6.6. Until the first check of the connection has answered, the shell draws its own shape, the bar or the rail,
with `grouped` loading parts (17.6); a later `checking` keeps the open screen.

Under each large title stand `computer` and `connection` as a dot with a word ("Checking", "Connected", "Reconnecting",
"Not reachable", "Offline"), the words of the lists of computers. The line leads to the paired computers ([D-151](24_DECISIONS_AND_OPEN_QUESTIONS.md)).

**More and the order.** More on a phone, and Arrange at the foot of the rail, open the same sheet: every place in one list, with a line between
those of the bar and those under More. A name opens its place. A place is dragged by its handle, or moved with its
buttons up and down; Reset the order puts the first order back and Done closes. Feed has no buttons and nothing goes above it. The bar follows at once and the order is there after a restart. What was
stored before never loses or doubles a place (Spec 30 section 13.1).

**The web below 1024 px** ([D-155](24_DECISIONS_AND_OPEN_QUESTIONS.md)) has the places `chat`, `agents` and `settings`, and its source is the shell's reads of 18.1.
The name of the server and its state stand under a large title as a line, not a button: a browser has one server. The
banners are "Reconnecting", then "Cannot reach" with Retry, and "No network", on every place. More and Arrange are the sheet
above; "Under More" is written only when a place is under it. The order is in this browser's `localStorage` (`vt-app`) and
goes to no server. A stored order that is damaged, doubled or unknown gives each place once, and where storage is blocked a
change lasts until the page closes.

### 18.3 Overview and Home (S-03)

PC source, a simple dashboard ([D-128](24_DECISIONS_AND_OPEN_QUESTIONS.md)): `["connectors",
"accounts"]`, `["paper", "status"]`, the shell's `jobs` (18.1), `["alerts", "list", "--limit", "0"]`,
`["runs", "list", "--page-size", "5"]`, and, to tell an empty home, `["alphas", "library"]`,
`["data", "list"]` and `["examples", "status"]`. The app has the Feed instead, at the end of this section.

```ts
interface OverviewView {              // the PC's Home
  counts: { alphas: number; runs: number; datasets: number };   // only to tell an empty home
  recent_runs: { id: string; kind: "backtest" | "optimization"; alpha: string; state: string;
                 created: string; total_return: number | null; sharpe_ratio: number | null;
                 max_drawdown: number | null; fee_rate: number | null; turnover: number | null;
                 win_rate: number | null; round_trips: number | null }[];   // the metrics line (17.5)
  paper: { state: "none" | "running" | "paused" | "stopped"; session_id: string | null;
           alpha: string | null;      // session.alpha of paper status
           equity: number | null; drawdown: number | null; last_bar: string | null };
  live: { key: string; environment: "SANDBOX" | "LIVE";
          status: "needs_auth" | "ready" | "halted" | "live" }[];
}
```

```json
{"counts": {"alphas": 7, "runs": 42, "datasets": 3},
 "recent_runs": [{"id": "r_67341871", "kind": "backtest", "alpha": "mom_demo", "state": "succeeded",
                  "created": "2026-11-22T04:59:14Z", "total_return": 0.1834, "sharpe_ratio": 1.42,
                  "max_drawdown": -0.0912, "fee_rate": 0.0031, "turnover": 4.2, "win_rate": 0.54,
                  "round_trips": 118}],
 "paper": {"state": "running", "session_id": "p_406287ca", "alpha": "mom_demo", "equity": 8578.57,
           "drawdown": -0.1709, "last_bar": "2024-03-03T12:00:00Z"},
 "live": [{"key": "binance:main", "environment": "SANDBOX", "status": "ready"}]}
```

The PC's Home, top to bottom:

- **Four figures**, each a button: **Live accounts** (the number of `live`, with "N trading, N halted"
  under it, red while one is halted; opens Live, `/trading`), **Paper** (the state in words, with its
  equity and drawdown; opens `/paper`), **Jobs running** (the shell's `jobs.running`, with the queued
  count; opens the jobs list, 14.5) and **Unread alerts** (`unread`, with the worst severity; opens
  `/alerts`). The alerts figure is hidden while the PC answers `FORBIDDEN_COMMAND` for `alerts list`.
- **Live accounts**: each account of `live` with its status and its Sandbox or Live money badge, and
  Halt on each one not halted yet (13.1); Open goes to Accounts.
- **Latest runs**: the five newest runs with the metrics line; "All runs" opens `/runs`.
- **Go to**: shortcuts, a fixed list in the client: Alphas, Strategies, Runs, Data, Live trading,
  Orders, Positions, Bots, Chat, Schedules, New alpha and Download data, and the action Generate
  examples (S-35).

Loading (17.6): a `FigureBar` in each figure and `rows` in each card.

**The app's Feed** ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md)) took the place of the app's Home. Sources: `chat sessions list`,
`alerts list`, `connectors accounts` and `bots list` ([Spec 30](30_MOBILE_REMOTE.md) section 6.10.2). Six cards of at most
three rows, each with its count and See all:

- **Waiting for you**: the chats whose `work.state` is `waiting` (18.24).
- **Alerts**: the newest unread ones (18.34).
- **Live accounts**: each with its status, Sandbox or Live, and Halt (18.40), those that trade first.
- **Agents**: each with its mark and what it does or did last; those that work or wait come first, those that are off last.
- **Active chats**: `work.state` `working`.
- **Computers**: each paired one, and whether it answers.

A card whose data the PC does not send is left out, and a row opens what it names. No runs, no paper and no example
figure. A bar "Search or start new" floats over the cards: it finds chats and agents, and starts a chat with the words as
its draft. States: `ready`, `loading`, `empty` (a first day), `error` (nothing answered), `slow`, `large`, `realtime`,
`quiet`, `card-error`, `halt-confirm`, `halting`, `halt-failed`, `halted`, `cards-changed`, `cards-hidden`, `start`,
`start-search`, `start-none`.

Empty: on the PC, "Nothing here yet." with the primary action **Generate examples** (S-35, section
18.32) and the line "or run `vth data sample`, then a backtest from Alpha Studio". Each part has its own state; one failed source
never empties the others. The empty state is shown when `counts.alphas`, `counts.runs` and
`counts.datasets` are all 0 and `vth examples status` answers `generated: false`.

Gone from the PC's Home with D-128: the best runs, the downloaded datasets per venue, the alerts card
(the bell and the figure stay) and the paper equity line (13.4).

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

The subtitle is the latest run, the file and the owner (`owner` of `alphas show`, [Spec 40](40_STRATEGIES.md)
section 8.2): "owner you" for a person, "owner agent NAME" for an agent, "owner agent ID" for one that was
deleted, and nothing when the owner is not known.

Setup tab: Run and Run grid ask `alphas setup NAME ... --lookahead` first ([Spec 28](28_CLI_CORE_AND_CLIENTS.md)
section 4.2), as a streamed command that Stop cancels. The run bar says "Checking for look-ahead". `passed` and
`skipped` start the run and Checks shows the text. `refused` adds a refused row to Checks, starts no run and keeps Run
off until the setup or the code changes; while it stands the tab reads the setup again every 5 seconds. A pass is kept
for the same setup and the same code, so it is not asked again. A check that fails, is stopped or loses its connection
is said in the run bar and nothing starts.

Run on (the Setup and Optimize tabs, Download data) asks `jobs places` with the command, the alpha and the dataset that
Start sends (Spec 28 section 3.3), again when one of them changes. A dataset a worker lacks and the main sends is a line,
"NAME has no dataset ID: the main sends it when the job starts.", and the worker counts as ready. A dataset over the
limit and a missing plugin (with the command to install it at the worker) are a notice and Start is off. A worker that
gave no answer is "Unchecked: not asked". When the read fails, or the job cannot travel, the line says why, the job runs
on this main and Start sends no `--on`. A broker market's dataset never travels, so Download data offers no worker for it.
A paired laptop has the same control. A seat that may not run `jobs places` has none: the line says the job runs on the main.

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

**The data of an alpha** ([D-131](24_DECISIONS_AND_OPEN_QUESTIONS.md),
[Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 15.7). New alpha asks, after the name and the
template, which data the alpha reads: a bar size, one or more broker markets and the filter of its
universe, with a preview of the symbols it picks; each symbol of the preview can be ticked off
(`exclude`), and a symbol of a market's list that the filter left out can be ticked on (`include`).
`alphas new NAME --template T --data '{"universe": {...}}'` writes it. In Studio, `StudioView` carries
`universe` (the alpha's, or `null` for an alpha over `instruments`) beside `dataset`, and **Change
data** opens the same picker and saves at once with `alphas save NAME --data '{"universe": {...}}'`
(with `--if-match`), whose answer gives the profiles that fit and the universe's currency: the profile
select offers only those. A run with a universe sends no `--dataset` (`backtest --alpha NAME`); a
symbol its market's dataset does not hold refuses the run with the command that fetches it, which the
screen offers as a button.

```ts
interface UniversePickerView {
  bar: "1m" | "1d";
  markets: MarketSymbols[];           // data markets list (Spec 27 section 15.3)
  downloaded: Record<string, boolean>;   // dataset id <market>_<bar>: whether data list holds it
  universe: { bar: "1m" | "1d"; markets: string[];
              filter: { search: string; categories: string[]; top: number | null; min_value: number | null };
              include: string[]; exclude: string[] };   // instrument keys <market>:<symbol>
  picked: { key: string; symbol: string; name: string; value_per_day: number | null;
            downloaded: boolean }[];  // the resolve rule of Spec 27 section 15.7, run in the client
}
```

The preview runs the resolve rule of Spec 27 section 15.7 in the client over the lists it read; the
command applies the same rule again when the run starts, and its answer wins. A market whose dataset at
the bar size is not downloaded is offered, marked "Not downloaded", and its symbols show as missing.
The category filter shows nothing while every `category` is `null` (13.4).

### 18.8 Runs (S-08)

Source: `["runs", "list", "--page", P, "--page-size", N, filters...]` (`vt.runs.list.v1`). Real
output and the `Run` and `RunsPage` types: [Spec 30](30_MOBILE_REMOTE.md) section 6.10.3. The PC adds
sort, multi-select (up to 6 for Compare) and delete with confirmation; the app keeps its infinite list,
with its sort and filters in a sheet, and a row there opens the run, which links to its alpha
([D-135](24_DECISIONS_AND_OPEN_QUESTIONS.md)). No platform searches runs by id: `runs list` has no
option for it.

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

The headings Alpha, Dataset, Created, Return, Sharpe, MDD and Trades sort the table with `--sort` and
`--asc`; the first press starts at the end a person looks for (A, the newest, the highest figure, the
deepest drawdown) and the second turns it. The Sort menu and the app's sheet have "Newest first", "Oldest
first", "Best total return", "Worst total return", "Best Sharpe", "Deepest drawdown", "Alpha A to Z" and
"Alpha Z to A". The server sorts all the runs that match, not the page shown; a run without the figure
shows "-" and is last in both directions. The address keeps the sort (13.2).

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

**The zone of the end.** With `end_zone` `"unknown"` in `runs show` ([Spec 12](12_OPTIMIZATION_AND_SNAPSHOTS.md) section 5.2)
the head has the fact "Zone of the end" with "Unknown" and under the facts the sentence "The computer that
made this run set the zone. Its figures stay as they are; the same run today can read other bars at its
end." With `"known"`, null or no such field (an older main) it shows nothing.

**A book run** ([Spec 10](10_BACKTEST_ENGINE.md) section 13) adds `book` to the view: the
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
6.10.7. The PC adds Refresh (when `refreshable`) and one **Download data** button.

**One list, downloaded or not** ([D-122](24_DECISIONS_AND_OPEN_QUESTIONS.md) and
[D-131](24_DECISIONS_AND_OPEN_QUESTIONS.md)): the PC sends `["data", "list", "--all"]` and shows every
dataset file and every broker market at `1m` and `1d` that has no dataset yet, in one list
([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) sections 14.1 and 15.5). The app keeps `data list`
without `--all`. The list's filters and sort are in the address (13.2).

**A dataset per broker market** (D-131): a row of kind `market` is one broker, market type
and bar size ("Binance, spot, 1d"), and holds the symbols of the market's list. It shows how many
symbols the list has and how many of them the dataset lacks (`listed` against `symbols`), and offers
**Symbols**, which opens the market's list (S-48, 18.44). A dataset of another kind keeps its row and
its actions.

Every row shows its venue and its bar size, because a dataset is one venue at one bar size, or a
panel that names its venues ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 10.4). The same
symbols from two venues are two rows, never one. The PC list filters by venue and by bar size.

```ts
interface DatasetRow extends Dataset {                              // Dataset: Spec 30 section 6.10.7
  kind: "venue" | "panel" | "import" | "sample" | "market";       // Spec 27 sections 10.6 and 15.2
  venues: { source: string; market: string }[];                   // [] for a sample or an unknown venue
  job: { id: string; percent: number; label: string } | null;     // PC: a running data job of this id
  // D-122 and D-120 (Spec 27 sections 14.1 and 12.4); the app ignores them
  state: "downloaded" | "not_downloaded" | "downloading" | "failed";
  memory_bytes: number | null;        // the memory estimate of the whole dataset; null when not downloaded
  cached: boolean;                    // held by the data cache of the process that answered
  error: string | null;               // the message of a failed download
  // D-131 (Spec 27 section 15.5): null, and listed [], for every kind but market
  market_id: string | null; broker: string | null; broker_name: string | null;
  type: "spot" | "perpetual" | "stock" | "futures" | null;
  listed: string[];                   // the symbols of the market's list now
}
```

A row not downloaded has `file`, `size_bytes`, `modified`, `fingerprint`, `rows`, `start` and `end`
null, `symbols` empty and `valid` true. Its actions: **Download**, which runs
`["data", "download", "--id", ID, "--start", DAY]` as a job after a dialog that asks for the start
(Spec 27 section 15.4), and Symbols. A `downloaded` row: Open, Refresh (when `refreshable`; a market
dataset refreshes by its list), Symbols for a market dataset, Export and Delete. A `downloading` row:
its progress and Cancel. A `failed` row: the error and Download again. **Download data** opens S-14.
The list has no Memory and no Venue column.

**The header, Combine and Delete** ([D-122](24_DECISIONS_AND_OPEN_QUESTIONS.md) and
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

The PC's list with `--all`:

```json
{"items": [{"id": "majors_60m", "file": "majors_60m.parquet", "size_bytes": 1840221, "modified": "2026-12-06T09:00:00Z",
            "fingerprint": "vt1:0c632e6881ecf70c5d1e0b7a4f3c2b19e8d7c6b5a4938271605f4e3d2c1b0a99",
            "rows": 8736, "valid": true, "problems": [], "symbols": ["BTCUSDT", "ETHUSDT"],
            "interval": "60m", "start": "2024-01-01T01:00:00Z", "end": "2024-06-30T00:00:00Z", "source": "binance",
            "market": "spot-usdt", "refreshable": true, "live": false, "kind": "venue",
            "venues": [{"source": "binance", "market": "spot-usdt"}], "job": null,
            "state": "downloaded", "memory_bytes": 978432, "cached": true, "error": null,
            "market_id": null, "broker": null, "broker_name": null, "type": null, "listed": []},
           {"id": "okx_spot_1m", "file": null, "size_bytes": null, "modified": null, "fingerprint": null,
            "rows": null, "valid": true, "problems": [], "symbols": [], "interval": "1m", "start": null, "end": null,
            "source": "okx", "market": "spot-usdt", "refreshable": false, "live": false, "kind": "market",
            "venues": [{"source": "okx", "market": "spot-usdt"}], "job": null,
            "state": "not_downloaded", "memory_bytes": null, "cached": false, "error": null,
            "market_id": "okx_spot", "broker": "okx", "broker_name": "OKX", "type": "spot",
            "listed": ["BTC-USDT", "ETH-USDT", "SOL-USDT"]},
           {"id": "dnse_stock_1d", "file": null, "size_bytes": null, "modified": null, "fingerprint": null,
            "rows": null, "valid": true, "problems": [], "symbols": [], "interval": "1d", "start": null, "end": null,
            "source": "dnse", "market": null, "refreshable": false, "live": false, "kind": "market",
            "venues": [{"source": "dnse", "market": "hose"}, {"source": "dnse", "market": "hnx"},
                       {"source": "dnse", "market": "upcom"}], "job": null,
            "state": "failed", "memory_bytes": null, "cached": false,
            "error": "cannot reach api.dnse.com.vn: timed out. Check the network and retry.",
            "market_id": "dnse_stock", "broker": "dnse", "broker_name": "DNSE", "type": "stock",
            "listed": ["ACB", "FPT", "VNM"]}]}
```

The example cuts `listed` to three symbols. A market row not downloaded names its venues from its
source markets; a market whose list was never made has `listed` `[]` and shows "List not made yet:
it is made at the first download" (Spec 27 section 15.3).

Empty: "No datasets. Download data or run `vth data sample`." (app: "No datasets on the PC."). With
`--all` the list is never empty: it holds the broker markets; with the filter "Downloaded": "No dataset
is downloaded yet. Pick one below and Download it." Loading: skeleton rows. Error: the message and
Retry; the rows shown before stay, marked stale (17.1).

### 18.13 Dataset detail (S-13)

Source: `["data", "show", ID]` (`vt.data.show.v1`), `["data", "preview", ID, "--limit", "100"]`
(`vt.data.preview.v1`), `["data", "stats", ID]` (`vt.data.stats.v1`); the app: [Spec 30](30_MOBILE_REMOTE.md)
section 6.10.7.

The header names the venue and the bar size ("binance spot-usdt, 60m"), as the list does (18.12). A
**Venue** block lists the instruments: name, venue, vendor symbol, unit and scale. A panel lists
every venue it holds, and its header says "Panel" ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md)
section 10.4). "How it was made" shows `recipe.origin`.

```ts
interface DatasetDetailView {
  dataset: DatasetShow & {                           // DatasetShow: Spec 30 section 6.10.7
    kind: "venue" | "panel" | "import" | "sample";   // Spec 27 section 10.6
    venues: { source: string; market: string }[];
    instruments: { name: string; source: string | null; market: string | null;
                   vendor_symbol: string | null; unit: string | null; scale: number }[];
    recipe: DatasetMeta | null;                      // the vt.dataset.v2 sidecar: Spec 27 section 10.5
    memory_bytes: number; cached: boolean;           // as on a list row (18.12; D-127)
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

**Explore: Table, Chart and SQL** ([D-122](24_DECISIONS_AND_OPEN_QUESTIONS.md)). A dataset is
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

The form of a dataset with a symbol list (`web/src/screens/download-data/`,
[Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 15.4); the web has no other. Sources:
`["data", "list", "--all"]`, `["data", "markets", "list"]`, and the streamed
`["data", "download", "--id", ID, "--start", DAY]` with `--end DAY`, `--missing-only` and `--check`.

```ts
interface DownloadView {
  dataset: string;                   // the address's `dataset`, else the first one with a symbol list
  scope: "missing" | "all";          // the symbols of its list it does not hold, or all of the list
  start: string; end: string;        // YYYY-MM-DD; an empty end is today
  live: boolean;                     // keep it live once it is downloaded
  check: DownloadPlan | null;        // `data download --check`: rows, size, range and refusals
  job: { id: string; state: "running" | "succeeded" | "failed" | "cancelled"; percent: number;
         message: string | null } | null;
}
```

```json
{"dataset": "crypto_perp_1h", "scope": "missing", "start": "2024-01-01", "end": "", "live": false,
 "check": null, "job": {"id": "j_4c2d", "state": "running", "percent": 37, "message": null}}
```

States: Start is off until **Check**, which reads this computer only, says what the download would do;
a change of the form needs a new Check. A date that cannot be right, or that Check refused, is said
under its field. A cancelled download leaves the dataset as it was and says so.

Opened from a row (18.12), the form starts from its dataset: `/datasets/download?dataset=ID`. Data of
a venue without a symbol list is downloaded at the terminal, `vth data download`.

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
  // Spec 07 section 10.2; D-113: the kind, the hash of the merged profile, and T+n for stock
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

**The session's metrics** ([D-127](24_DECISIONS_AND_OPEN_QUESTIONS.md)): `status` gains
`metrics: MetricsLine | null` (17.5) from `paper status`, over the session so far, by the definitions
of [Spec 10](10_BACKTEST_ENGINE.md) section 5 applied to the session's equity and fills; null before
its first bar. Every platform shows it as the metrics line, with "-" and the reason for a value too
short to compute.

**Strategy versions** ([D-126](24_DECISIONS_AND_OPEN_QUESTIONS.md)): `status.session` gains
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
                             "module": "vth.community_equitysi.binance_demo.sandbox", "version": "1.0.0"},
                            {"environment": "LIVE", "side": "external",
                             "module": "vector_trading_connectors.binance.live", "version": "0.4.0"}]}],
 "accounts": [{"key": "binance:main", "connector": "binance", "account": "main", "environment": "SANDBOX",
               "status": "ready", "live_enabled": false, "halted": false, "caps_currency": "USDT",
               "max_order_value": "50", "max_orders_per_day": 20, "max_notional_per_day": "500",
               "session": {"present": true, "expires_at": null},
               "authenticated_at": "2026-12-05T09:12:00Z", "updated_at": "2026-12-05T09:12:00Z"}]}
```

Empty: "No accounts yet. Add one on the PC: Accounts, Add account." (the app's Live
says "No account yet"; on the PC the account center below still lists every venue). Money values are strings (D5 of Spec 33) and are shown as given,
never re-rounded.

**Sandbox and live connectors** ([Spec 34](34_SANDBOX_LIVE_SPLIT.md) section 12): each
connector row gains `kind: "sandbox" | "live" | "test"`, `venue: string`, `installed: boolean` and
`install: string | null`. The Add account dialog (PC) has two groups, **Sandbox (test money)** and
**Live (real money)**; a live connector that is not installed is shown disabled with "Install the
connector package at the PC's terminal". The dialog offers every connector the server lists for the
venue, also a second test connector and one a plugin adds: the web holds no venue id of its own. A
plugin that could not be loaded has a row with its `error`. Every account row and the account detail carry a **Sandbox**
or **Live** badge, in words, never by colour alone. The add form has no environment choice: the
connector decides it. States: the dialog's list loads with the connectors; a failed `connectors add`
shows its `problems` under the fields.

**Account center** ([D-116](24_DECISIONS_AND_OPEN_QUESTIONS.md), [Spec 33](33_LIVE_CONNECTORS.md)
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

An account whose plugin was removed has `unavailable: {reason, plugin}`
([Spec 33](33_LIVE_CONNECTORS.md) section 9). Its row and its page show **Not available**, the reason
and **Remove** (`["connectors", "remove", KEY, "--yes"]` after a question), and offer no sign-in, order
or health check. The question before a plugin is removed names the accounts it makes unavailable
([Spec 41](41_EXTENSION_INTERFACES.md) section 16.1, `accounts`).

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
| `empty` | both commands succeeded and `accounts` is 0 | every venue card, all Not connected, under the text "No accounts yet. Add one on the PC: Accounts, Add account." The PC's one primary action is **Add account**. The app's Live says "No account yet" |
| `error` | either command failed | the `ErrorView` of section 17.2; when only `connectors accounts` failed, the cards stay with no state and the error sits above them |
| `full` | at least one account | the example above |

The Connected and Not connected words come from the two answers on every refresh. A venue that was
connected and is now `needs_auth` changes its words; the screen adds no notice of its own, and the PC
records a `needs_sign_in` alert for the account (section 18.34).

**The version an account runs** ([D-126](24_DECISIONS_AND_OPEN_QUESTIONS.md),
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

Source: `["connectors", "account", KEY, "--day"]` (`vt.connectors.account.v1`: balances, positions and the
profit and loss; the app reads it without `--day`), `["connectors", "orders", KEY, "--open"]`,
`["connectors", "fills", KEY]`, `["connectors", "doctor", KEY]`, `["live", "drift", KEY]` (`vt.live.drift.v1`; the app only), and the action `["connectors", "halt", KEY]`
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

**Profit and loss** (PC). Under the balances stand Unrealized P&L, Realized P&L (day), Day P&L and Notional total
(`totals` and `day` of the answer), and the table of the positions has the column P&L. They read as 18.40 says.

**The Run card and its change flow** (PC, `web/src/screens/account-detail/RunCard.tsx` and
`web/src/screens/switch-version/`). The card reads `["live", "slot", KEY]` (`vt.live.slot.v1`, [Spec 40](40_STRATEGIES.md)
section 11.1): what runs, its gates as numbers and the change that waits for its bar. Change opens five
steps at `run=change`: Run source, Pick, Target, Mode and Review.

- **Target.** A version whose `targets.mode` is `pick` asks for one symbol, in a list with a search; Next
  is off until one is chosen. A symbol of a futures profile has the badge Futures. A `fixed` version shows
  its symbols, read only.
- **Mode.** Paper or Live ([Spec 40](40_STRATEGIES.md) section 10.6), Paper chosen at first. Paper is off
  while the version is not reproduced. Live is off with "Live is locked" and the gates still open, or with
  the `reason` of `modes`. Each says what it does with orders.
- **Review.** It shows the choice in words with the symbol, and the preview of
  `strategies assign KEY NAME@V --mode M [--symbol S]`. Assign sends the same words with `--confirm`.
- **The card** says "Paper: no order is sent" or "Live: orders go to the demo venue", with the chosen
  symbol. A row without a choice, and an account of real money, keep the words they had.
- **Another pick** clears the symbol and goes back to Paper.
- **An older `vth`** answers without `modes`: the steps ask for neither, and the command has neither.
- **A slot with `later: true`** (a portfolio) cannot be changed: Change, Roll back and Stop are off.

**Sign-in.** Connect sends `connectors auth KEY`, except while a code step waits (`pending`, not
expired): it then opens the code dialog and sends nothing. A field with `options` is a choice with the
connector's default; a refused code clears the code and keeps the choice. The halt question names the
version the account runs and how many orders are open. A fill whose price or fee the venue does not
give says so and is never shown as 0.

**The page follows the account** (`web/src/screens/account-detail/useFollow.ts`). It has two parts, read
again together: `account` (the account with its limits, the money and the positions) and `orders` (the
open orders, the fills and the drift). The health check is not read again.

- **Timed reads.** While the page is visible both parts are read again every 60 s, quietly: the values
  stay until the new ones are in, and nothing says "Updating".
- **The stream.** While the page is visible and the account is signed in, the page runs
  `["connectors", "watch", KEY]` ([Spec 33](33_LIVE_CONNECTORS.md) section 14.12) as a stream. A
  `changed` event reads the parts it names at once. The page takes the names of the parts from the
  event and no value.
- **One round at a time.** What is asked for during a round is one round after it, and two rounds start
  at least 2 s apart.
- **No stream.** A connector without one (`CONNECTOR_CONFIG`, field `supports_stream`), a second page
  of the same account (field `account`), a lost connection and an older vth leave the timed reads. The
  page says nothing of it, and runs the command again with every timed read, except when the connector
  has no stream.
- **Hidden or closed**, the page stops the timer and ends the command. Visible again, it reads both
  parts at once. An account that needs a sign-in, or that no connector serves, is not read; it is read
  at once when somebody has signed in.
- **What it says.** "Updated 10:00:05 UTC" is the time of the newest answer. When a quiet read fails the
  values stay, and in its place stands "Could not update. Showing 10:00:05 UTC", the time of the oldest
  values shown, with a mark and in the warning tone; it is read out once. The warning on a block ("The
  fills could not be refreshed", with Try again) is only for a read that a person asked for. The time
  of a round that went well is not read out.
- A fill that a round found is marked New and has a notice above the account; the notices of the newest
  three are shown. An open dialog, a typed value, the older fills asked for with "Show 100 more" and
  the scroll position stay. An answer that was asked for before a halt or another change is not used.

**The live session** (`web/src/screens/account-detail/SessionCard.tsx`). An account of a demo connector (a row of
`DEMO_ENDPOINTS`) has the card "Live session" under the account's own card; no other account has it, and an account
that no connector serves has none. Source: `["live", "status", KEY]` (`vt.live.session.v1`,
[Spec 33](33_LIVE_CONNECTORS.md) sections 14.8 and 14.9), through `POST /api/v1/cli`. The card only shows. It has no
button that starts or stops a session: `vth live start` and `vth live stop` do that.

| State | What the card says |
|---|---|
| `none` | "No session. Ask an agent to start one, or run vth live start." |
| `running` | since when, and the last bar with its state |
| `waiting` | the reason in words, the message of the PC, "Next try 10:05" only when the PC names a next try, and Sign in only for the reason `SIGN_IN` |
| `stopped` | the message with its code and the code of its cause, small; "Nothing starts it again: start it when the reason is gone." while `needs_restart` is true. A stop that was asked for has a quiet badge |
| `starting`, `stopping` | the badge, and the facts below |

Below the state stand the last bar (a skipped or failed one with its reason or message, and "Look at the open orders
below." when an earlier order is still open), how often the session came back, who started it, the orders sent, the
skipped and failed bars, and its two limits. A value the PC does not send is `-`. A state or a reason this version does
not know is shown with the PC's own word and message.

- **Reads.** 15 s after each answer while the page is visible, one at a time; at once when the page is visible again,
  and after a sign-in, a halt or a switch made here. A hidden page reads nothing.
- **A failed read.** The first one shows the error of the block with Try again. A later one keeps the values and says
  "The live session could not be read again", with the time of the values shown and Try again.
- **Seats.** A seat that may not run `live status` has no card and does not ask again.

**On the app** ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md)) an account is a page of Live, `/live?account=KEY`: over the list on a phone and on a
tablet held upright, beside it from 1,100 points. Balances, orders and fills are read again every 30 s while the page is
in front, the health and the drift when it opens or the person comes back. Halt is there from the first moment, also
while the page loads or did not load. A fill that came while the page was open is marked New. The code is in
`apps/mobile/src/screens/account-detail/`.

**The version it runs** ([D-126](24_DECISIONS_AND_OPEN_QUESTIONS.md)): `AccountDetailView`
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
 "client_order_id": "ui-20261206-9f2c41d07ab3-1",
 "instrument": {"tick_size": "0.01", "step_size": "0.00001", "min_qty": "0.00001", "max_qty": "9000", "min_notional": "5", "quote": "USDT"},
 "dry_run": {"would_submit": true, "problems": [],
             "risk": {"ok": true, "currency": "USDT", "cap": "50", "order_value": "48.00", "price_source": "limit",
                      "checks": [{"name": "caps_currency", "ok": true, "detail": "USDT"},
                                 {"name": "max_order_value", "ok": true, "detail": "48.00 <= 50"}]}},
 "result": null}
```

States: Send is disabled until a dry run passed for exactly these values; any change clears the dry
run. A refusal shows the guard's code and `problems[0].field` (Spec 33 D8).

**Refused or unknown.** "The order was refused" and "The order was not cancelled" are only for a definite answer:
`ORDER_REJECTED` and `ORDER_CONSTRAINT`, the two codes of `SEND-R9` ([Spec 43](43_LOGIC_PROOF.md)). Any other end of a send
or a cancel (another code, also one that the web does not know, a time limit, a lost connection, an answer that cannot be
read) is a warning, not an error, with the code and the service's words under it:

- a send: "Result unknown. The order may be at the venue. Look at Orders before you send again.", with a link to Orders;
- a cancel: "The result of the cancel is not known. The order may still be open at the venue.", and the state of the order
  once the open orders were read after it.

**The ticket sends nothing by itself**: an order, a cancel or a repeat goes out only when a person presses the
button.

**The order id** is `ui-<YYYYMMDD>-<12 hex digits>-<n>`: the UTC day and 48 random bits
(`crypto.getRandomValues`), drawn once when the ticket opens, and a number from 1. At most 32 characters up to
n = 99999.

- `TKT-R1`: two tickets never start with the same id, and one ticket repeats its id only for the same try.
- The next number comes with **New order**, or with the first change of the form after the order was taken.
- After a refusal or an answer that did not arrive the id stays, also when the form changes. When the service then
  answers that the id is used for another order, the ticket says so and offers **New order**; after a lost answer it
  also says to look at Orders first, because the first order may be at the venue. The same order after a lost answer is
  never offered a new id.

**The open orders** (`["connectors", "orders", KEY, "--open"]`) are read as the ticket opens, 2, 5 and 10 s after the
answer to a send or a cancel (a refusal and a lost answer count too), and every 60 s, only while the page is visible and
the account has a session. One read at a time; the rows stay until the new ones are in.

- `TKT-R2`: a read that began before the last answer to a send or a cancel does not change the rows.
- A read that fails keeps the rows and says "Could not update. Showing 10:00:05 UTC", the time of the last good read, read
  out once. A good read is not read out.
- The question before a cancel keeps the order it was asked for, whatever the rows do.

**The card of a sent order** follows the open orders: while the order is in them, its status and how much is filled; once a
read after the send does not have it, "No longer open. See Orders for the result." with a link to that order on Orders.
Until such a read it shows the venue's acknowledgement, and "Sent" when that says filled: only the fills say "Filled".

**The symbol search always ends.** A venue without a list (`CONNECTOR_CONFIG`) is not asked again: "This venue gives no list
of symbols. Type the whole symbol; the dry run checks it." Any other error shows its text and **Try again**. The dry run
needs no list.

**Words.** Every check the service names has a label, and its reasons are in the Vietnamese catalog, each sentence and part
on its own. A name or a sentence that the web does not know shows as the service wrote it.

### 18.21 Bots (S-21)

Source: `["bots", "list"]` (`vt.bots.list.v1`, `{items: BotInfo[], total}`), `["departments",
"list"]`; the app's place Agents is at the end of this section.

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

The screens say "agent" for a bot. **Delete** asks first and says what goes: "Quant, with its memory and files, moves
to the trash of this computer. Its chats are kept. Its schedules stop." It sends `["bots", "delete", "--", ID]`; the
screen has no way to delete for good. With only the chief of staff the page is "Build your team", the templates to hire.

**Below 1024 px** the web draws the agents as cards, by department: the mark, the name, what the agent does, its harness
and model, and its state. "Hire a template" stands on top; a search, "Find an agent", and New agent float at the
bottom. A card opens the agent (18.22), which a tablet shows beside the list. Deleting an agent and the departments need
a wider window.

**New bot** ([D-130](24_DECISIONS_AND_OPEN_QUESTIONS.md)): the dialog of
[Spec 39](39_BOT_DOCK.md) section 8.2 asks for an optional name, what the bot does (the template) and,
under More, the department and the harness; it never asks for an id. `["bots", "create", "--template",
T, "--name", N, ...]` makes the id from the name ([Spec 31](31_BOT_MODE.md) section 2.2) and answers
with the bot; the page then opens `/bots/<id>`. Names may repeat; the list and the page title show the
name, never the id.

**The app: Agents** ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md), [D-150](24_DECISIONS_AND_OPEN_QUESTIONS.md); `apps/mobile/src/screens/agents/`, every call in `client.ts`). The app
says "agent" for a bot. `/agents` lists all agents, read every 15 s in front: what waits or works first, then the newest,
the ones that are off last, or by name; a search, a filter (Waits for you, Working, Idle, Off or paused), 50 rows and
Show more. A tap opens the agent (18.22), over the list on a phone and beside it from 700 points.

- **New agent** (`/agents?new=1`) starts from a role (`["bots", "templates", "list"]`) or from nothing, then asks for
  the name, what it does and the model. `["bots", "create", "--name", N, ("--description", D)?, ("--template", T)?,
  ("--harness", H, "--model", M, "--reasoning", R)?]` goes out once for a press of Create. A name another agent has is
  refused before anything is sent.
- **Build your team** shows when there is nobody but the chief of staff. It hires the picked roles one after the other,
  `["bots", "create", "--template", T]` each. A role the computer refuses is named, the others go on, and Try again asks
  for the failed ones alone. When an answer is lost, nobody knows whether the agent was made: the app reads the list
  first and asks again, with the same `request_id`, only when the agent is not there. So a second try never makes a
  second agent.
- A vth that does not have one of these commands answers 403, and the app says "Update vth on the computer to do this
  from here."

### 18.22 Bot workspace and bot view (S-22)

PC source: `["bots", "show", ID]`, `["bots", "profile", "show", ID]`, the files, memory and skills
commands, as built ([Spec 39](39_BOT_DOCK.md) section 8). The app's page is at the end of this section.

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

**The PC's page** (`/bots/<id>`) has the agent's picture, harness, model and state, New session, Renew Home and the tabs
Home (what needs the person, its automations, its latest sessions), Sessions (its chat), Schedules, Skills and
Settings, each in the address (`?tab=`). Settings edits the name, what it does, the harness, the model and the
reasoning level (`bots edit`), and opens **Advanced**: Overview, Profile (`AGENTS.md`, `SOUL.md`, `MEMORY.md`), Memory and
Files, whose editors are those of Spec 39 section 8. What needs the person is `["bots", "needs", "--", ID]`: a failed run, a
confirmation, a request to share a skill, and a question the agent asked in a chat, whose row has the badge "Question"
and opens that chat. The picker of the picture has the eight marks, "Follow the name", the six tints, "Your own colour" and an
upload: `["bots", "avatar", "--style", N, "--tint", T, "--", ID]`, or `"--custom", "#rrggbb"` in place of the tint. No option
takes a tint or a colour away, so "Follow the name" over one of them writes the tint the name gives. The Agents page, this
page, the chat and the left bar draw the colour; one that is not `#rrggbb` is not drawn.

**Below 1024 px** the web's page of an agent has its picture, its harness and its state, New session (a session with a
harness, or Renew Home, which asks), Turn on when it is off, and the tabs Home, Sessions and Skills. A session opens in
Chat. Settings, the picture, Advanced and Delete need a wider window.

**Its chats and its runs** ([D-129](24_DECISIONS_AND_OPEN_QUESTIONS.md)): the PC's bot page
lists the bot's chats (its Home chat first, then the newest) and its latest runs:
`["bots", "schedules", "board", "--bot", ID, "--range", "7d"]`
([Spec 32](32_BOT_ORGANIZATION_AND_SCHEDULES.md) section 10.15), the newest 10 runs, each with its
schedule's name, its status, its start and its duration. A run of a prompt links to its chat session
(`/chat?session=<session_id>`); a run of a command opens no session and shows its exit code and its log
(`bots schedules log`). A failed or timed-out run shows its error's message. With none: "No scheduled runs in the last 7 days." The part loads and fails on its own.

**The app: an agent's page** ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md), [D-150](24_DECISIONS_AND_OPEN_QUESTIONS.md)), `/agents/<id>`, and `?tab=` for a page of it. It reads
`bots show`, `bots list`, `departments list`, the agent's chats, its schedules and `["activity", "list", "--agent", ID]`
every 15 s in front; the list, the departments and the events may fail without costing the page.

| Page | What it holds |
|---|---|
| Chats | what needs the person, then the chats, its Home among them; New chat; Renew Home, which asks |
| Settings | model and reasoning level (`bots edit`); Permissions, "Not available yet"; the computer; Active (`bots enable`, `disable`); the four pages below; Delete |
| Schedules | its schedules with Run now, All schedules, New schedule (18.23) |
| Skills | `bots skills list`, own, shared and built in, each with its text and a switch (`bots skills enable`, `disable`); a search |
| Memory | `bots memory list` and one note, read only, and how full it is |
| Soul | `bots soul show`, and Save with `["bots", "soul", "set", "--if-match", SHA, "--", ID, "-"]`, the text on standard input |

- A **soul** is saved over the version that was read. When another one is on the computer (`BOT_CONFLICT`), nothing is
  written: the page says "Changed on the computer" and offers Reload and Overwrite.
- **The chief of staff and every department head**: the soul is read only and there is no New schedule, with "Set this
  on the computer." in their place. The server refuses both (403, reason `agent`), and the app says the same when it did
  not know.
- **Delete** asks first and says what goes: "It goes to the trash of workstation with its 2 schedules, which stop." It is
  off while the agent works, and the chief of staff has none. Deleting for good stays at the PC.
- A switch moves at once and goes back when the computer refuses. One press sends one request; when its answer is lost,
  the page says "Not confirmed" and is read again, and nothing is sent a second time by itself.
- A change goes to the computer the page was opened on, also when the person turns to another one meanwhile
  ([D-151](24_DECISIONS_AND_OPEN_QUESTIONS.md)).

### 18.23 Schedules (S-23) and the runs board (S-47)

Sources ([D-129](24_DECISIONS_AND_OPEN_QUESTIONS.md),
[Spec 32](32_BOT_ORGANIZATION_AND_SCHEDULES.md) sections 10.3 to 10.15): `["bots", "schedules",
"list"]` (`{items: ScheduleInfo[], total, scheduler}`, every bot's), `["bots", "list"]` (the bots'
names), `["bots", "schedules", "show", BOT, ID]` and `["bots", "schedules", "runs", BOT, ID, "--limit",
"20"]` (one schedule), `["bots", "schedules", "preview", ...]` and `["chat", "harnesses", "list"]`
(the form), and `["bots", "schedules", "board", "--range", R]` (the runs board). For a command schedule
([Spec 32](32_BOT_ORGANIZATION_AND_SCHEDULES.md) sections 7.8, 10.16 and 10.17) also `["bots",
"commands", "list", BOT]`, `["bots", "secrets", "list", BOT]` (names only) and `["bots", "schedules",
"log", BOT, RUN_ID, "--tail", "200"]`. Actions: pause,
resume, run now, add and resume all on every platform; edit, delete and pause all on the PC only
([D-150](24_DECISIONS_AND_OPEN_QUESTIONS.md)). The app's screen is at the end of this section; the runs board is not on the app (row 54).

**The list** (`/bots/schedules`, PC): one row per schedule, in the order of `list`: the bot's name
(from `bots list`), the schedule's name, `trigger_text`, the status, the next run, and the strip of
`recent_runs` (the newest 8, oldest first: one mark per run in its status's colour, each opening that
run), with Pause or Resume, Run now, and Edit and Delete in a menu. Filters: bot and status (13.2); no
department filter (the terminal keeps `--department`). The header holds Pause all or Resume all, Runs
(the board) and New schedule. A scheduler that is not running, or one paused, shows the banner of
Spec 32 section 12.4 above the list.

**One schedule** (`schedule=<bot>/<id>`): `ScheduleDetail` (the next 5 fire times, the prompt read
only, the harness, misfire, catch-up and timeout) and its last 20 runs (`RunInfo`: status, start,
duration, late seconds, the error, and Open chat for a run with a `session_id`). Every run opened a new
session (D-129): the screen offers no session to reuse.

**A command schedule** (`kind: "command"`) runs a program registered for the bot, with no agent and no
chat. Its page has a **Command** card in place of the prompt: the command's name, `Matches` or
`Changed` (`state` of `bots commands list`), the program, its arguments, the pinned files, the secrets
it reads and stores by name (each Set or Not set when this device may list them, never a value), the
working folder and when it was registered. Its settings show no harness, and the timeout is the
command's. A list that cannot be read is said on the card, and is never shown as a command that is gone.
What stops every run is said above, with its code, the reason and the line to type on the terminal:

| Code | When | The line |
|---|---|---|
| `COMMAND_CHANGED` | a pinned file or the definition no longer matches | `vth bots commands add ... --replace` with every option the command has |
| `SECRET_MISSING` | a secret it reads is not stored | `vth bots secrets set BOT NAME` |
| `COMMAND_NOT_FOUND` | the bot has no such command | none |

The web registers no command and stores no secret, and has no field for either. A run of a command has
**Exit** (its `exit_code`, `killed` after a timeout, a dash when the program did not end by itself) and
**Log** in place of Open chat: a dialog with how the run ended and the last 200 lines of its log, for a
run whose `log` is not null. A run that did not start shows its code before its message. The runs board
and the bot's page show the same two columns when one of their runs is a command's; the bot's page lists
the newest 10 runs of the board, those with no session included. The app shows what runs, the command's
name and each run's exit code, read only; the phone may not read the commands or a log.

**The form** (New schedule, Edit; PC): **What runs** (Agent task or Command; fixed once the schedule
exists, so Edit shows it as text), the bot, the name (the id is made from it, D-130), the prompt
(at most 8,000 characters) or, for Command, one of the bot's registered commands, the trigger and its options, the harness (those of `chat harnesses list`
that are ready, or the bot's own), misfire, catch-up and timeout, and Start paused. The trigger offers
**Once** (a date and time and a time zone: `--at`, `--tz`), **Every** (a number and minutes or hours:
`--every`) and **Repeats** (a time and a time zone, and daily, weekdays, chosen days or one day of the
month: `--repeat`, `--time`, `--days`, `--month-day`, `--tz`). A `cron` trigger is shown read only,
with its words and "Set at the terminal" ([D-133](24_DECISIONS_AND_OPEN_QUESTIONS.md)); Edit keeps it
unless the person picks another kind. While the trigger changes, `preview` gives the words, the fires
per day and the next fire times; a trigger it refuses shows its reason under the field. With Command there is no prompt, harness or
timeout (`--command` refuses the first two, and the timeout is the command's). A bot with no command shows the
line that registers one, with Check again; Save stays off while no command is picked or the picked one is
`Changed`; a missing secret is a warning. Save runs
`bots schedules add` or `edit`; more than 24 fires a day asks again, as the command does (Spec 32
section 10.6).

**The runs board** (S-47, `/bots/schedules/runs`, PC): `board` over 24 hours or 7 days (`range`), for
every bot or one (`bot`), filtered by run status (`status`). A timeline per schedule, from `from` to
`to`: each run a mark at its start in its status's colour, as long as its duration; each fire time to
come of `upcoming` a hollow mark; a line at `now`. Under it the table of `runs`, newest first: started,
bot, schedule, status, duration, and the session a run opened. "1,000 runs shown" when `more` is true.
A run opens its chat session; a schedule's name opens it in the list.

```ts
interface SchedulesView {
  scheduler: { enabled: boolean; running: boolean };
  items: ScheduleInfo[];              // Spec 32 section 10.3, with trigger_text and recent_runs
  total: number;
  bots: { id: string; name: string }[];   // from bots list, for the names and the filter
}
```

```json
{"scheduler": {"enabled": true, "running": true},
 "items": [{"bot_id": "quant", "id": "daily-report", "name": "Daily report",
            "trigger": {"kind": "repeat", "repeat": "daily", "time": "08:00", "days": [], "month_day": null,
                        "timezone": "Asia/Ho_Chi_Minh"},
            "trigger_text": "Every day at 08:00 (Asia/Ho_Chi_Minh)", "status": "active",
            "next_run_at": "2026-12-09T01:00:00Z",
            "last_run": {"run_id": "daily-report.20261208T010004Z", "status": "ok",
                         "started_at": "2026-12-08T01:00:04Z", "finished_at": "2026-12-08T01:02:10Z"},
            "recent_runs": [{"run_id": "daily-report.20261208T010004Z", "status": "ok",
                             "started_at": "2026-12-08T01:00:04Z", "finished_at": "2026-12-08T01:02:10Z"}]}],
 "total": 1, "bots": [{"id": "quant", "name": "Quant"}]}
```

The example leaves out the other fields of ScheduleInfo. Empty: "No schedules. Add one with New
schedule."; the board with no run: "No runs in this window", with the fire times to come still drawn.

**The app: Schedules** ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md); argv and rules in [Spec 32](32_BOT_ORGANIZATION_AND_SCHEDULES.md) section 11), `/agents/schedules`. The schedules
of every agent, grouped by agent, 50 rows and Show more, with a search, an agent filter and Turned on, Turned off and
Needs a look. A row says when it runs, its next run or why it waits, and how the last run ended when it did not end
well; its switch turns it on and off. A scheduler that is paused or does not run is said above the list, with Resume all.
One schedule shows its runs on a timeline of 24 hours or 7 days and as rows, its settings, its next runs and its task;
Run now asks, and a run that was started here can be stopped.

**New schedule** asks for the agent, a name, the task (at most 8,000 characters) and when: Once, Every, or Repeats, with
a time zone. The next five runs come from `preview` while the time is typed. Create goes out only when the computer has
said how often that time runs; more than 24 runs a day ask first, "This runs 288 times a day. Add it?". The app sets no
harness, misfire, catch-up or timeout, and makes no command schedule.

### 18.24 Chat (S-24)

Source: `["chat", "sessions", "list", "--limit", "100"]`, `["chat", "sessions", "show", ID]`, the
streamed `chat send` and `["chat", "harnesses", "list"]`. Types: `ChatSession` and `ChatMessage` of
`web/src/api/commands.ts`; the app: [Spec 30](30_MOBILE_REMOTE.md) sections 6.10.9 and 6.11.

```ts
interface ChatView {
  sessions: { id: string; title: string; harness: string; model: string; bot_id: string | null;
              updated_at: string; message_count: number;
              work?: { state: "working" | "waiting" | "failed" | "done"; activity: string | null; since: string;
                       needs: { kind: "confirm"; command: string; at: string } | null } | null }[];  // Spec 29 section 5.4
  active: { session: { id: string; title: string; harness: string; model: string };
            messages: { id: string; role: "user" | "assistant"; content: string; created_at: string;
                        from_agent?: { bot_id: string | null; session_id: string | null } | null }[] } | null;  // Spec 29 section 5.1
  turn: { state: "idle" | "sending" | "streaming" | "done" | "failed" | "cancelled";
          text: string; error: string | null } ;
  harness_ready: boolean;
  server_name: string | null;         // D-127: the line under the composer; 18.1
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

**The composer** ([D-127](24_DECISIONS_AND_OPEN_QUESTIONS.md)). The line under it names the
PC (`server_name`; hidden while null) and the session's harness and model. On the PC every session
has the harness and model pickers, a bot's included: `chat send --harness --model --reasoning`
([Spec 29](29_CHAT_HARNESSES.md) section 5.3; a bot's new session takes the bot's own when none is
given, [Spec 31](31_BOT_MODE.md)); so has the open chat of the app. **Attach** lists the newest rows of
`runs list` and `data list`, and the one picked goes with the message as its page context: its
address, sent with `--context-url`, one a message, on the PC only (Spec 29 section 6.3). The **Page context** switch sends
the page the chat was opened from instead; it is off until it is turned on in Chat, on in the dock, and nothing in the
transcript repeats what was sent. While a turn streams, the client counts its time from `start`; an answered turn says
its time of day, its harness, model and level, and the tokens of its `usage`.

**The harness menu** switches the chat's harness for the next messages. A row of the transcript says so, with "It does
not see the earlier messages of this chat." when there are any, and offers "Use as the agent's default"
(`["bots", "edit", "--harness", H, "--clear-model", "--clear-reasoning", "--", ID]`). These rows and the results of the
`/` commands belong to this window: they are not stored. What a turn does
is on its session, `work`, for every client; one without it (an older vth) shows no state (13.4).

**A turn another window sent** (the web). The PC pushes no events. While `work.state` of the open chat is `working` and
this window did not send the turn, the page reads `["chat", "sessions", "show", ID]` every 2 s and draws each new or changed row of
its `items`, then the answer once it is stored: the words of an answer come when the turn ends. It learns that such a
turn began at its read of the chats, every 15 s. A row is known by its `message_id` and its `id`, so it is there once,
also after a lost connection, a reload or a double read. A read that fails keeps the rows and is done again after 2 s.
A tool call shows its `ms`; one without it shows no time.

**An empty chat** (the web) offers the three sentences of `suggestions` of `["chat", "sessions", "list"]` ([Spec 29](29_CHAT_HARNESSES.md)
section 5.5), each in the language of the page; one that is pressed fills the composer and is not sent. An older server
gives none, and then the three of a home that has everything are there.

**The pictures of an answer** (the web's Chat page and the agent's page). An answer names one as `![words](img:<id>)`. The page
lists the pictures of the session (`["chat", "pictures", "--", ID]`), then asks for the named ones with the state `ready`, at
most 20 in a call and once for each id. While one is read its place says so; one that is missing, too large or no picture
says "Image could not load". A press opens the picture in the viewer. A picture with a web address is never loaded.

**The files of a question** (the web) are the `attachments` of its stored message, so they are there after a reload and in
another window: the name and the size of each, or "The file is gone" for one with `present: false`.

**A line for a live session** (`web/src/screens/chat/SessionNotice.tsx`, the web). When the agent of the open chat
started a session of a demo account (`started_by` is `bot:<its id>`) and that session waits, or stopped without being
asked, one line for each such account stands above the message box: "binance-demo:main waits: the venue does not
answer." in the warning tone, or "binance-demo:main stopped:" with the PC's message in the danger tone. "Open the
account" leads to 18.19; below 1024 px there is no account page, so the button is not there. Close hides the line until the
state, the reason or the start of the wait is another one, also after a reload. The line is not a message: it is not
stored and never sent. It is read as the card of 18.19 is, from `["connectors", "accounts"]` and `["live", "status",
KEY]`; an account that does not answer keeps its last line, and a seat that may not ask has none.

**The header** (the web from 1024 px up) has **New session** beside the tabs and a menu: Renew Home for a Home, else
Rename, Copy address and Delete, then "New chat with another agent...". New chat is a button of its own only on the
page without any chat.

**A message between agents** (the web's Chat page and the dock) is a card with both agents, never the person's bubble.
In the chat that sent it, the card says the message and "Open <agent>'s chat" opens the chat the hand-over started
(`session_id` of the item, [Spec 29](29_CHAT_HARNESSES.md) section 5.6: `/chat?session=<id>`, without it
`/chat?bot=<id>`); the card of the reply opens the same chat. In the chat that received it, a question with
`from_agent` is the incoming card: the sender's name and picture, the message, its files under it, and "Open <agent>'s
chat" to the chat it was sent from (`/chat?bot=<id>` once that chat is deleted). It says Read until an answer follows,
then Replied or Failed. A failed reply to it offers no Retry, which would send the words of the agent as the person's.
A sender that is deleted or not known is "Another agent", with no way to a chat.

**The web below 1024 px** shows the conversation alone, with a composer for text. Its header names the agent and the
open session; pressing the session opens one sheet with every chat by agent and a search, and New session: Renew Home,
or a session with a harness that is ready. The menu has Rename, Copy address, Delete and New chat with another agent.

**On the tablet and the phone, the app** ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md)): Chats is a place of its own. Its list shows the chats of every
agent by what they do; a phone opens a chat from it, and from 1 100 points it stands beside the open chat.
New chat takes the agent, the harness, the model and the reasoning level. The open chat has:

- **A header** with the agent, and under it the title of the chat, which opens the sheet of the other chats:
  grouped by agent, Home at the top of its agent, with a search through titles and messages. The menu
  renames and deletes a chat; the Home chat has Renew Home there, which asks first.
- **The rows of each turn** in their order: the question, a thought, a tool call, a message to another agent,
  the answer. A tool call has a title in words ("Ran a command") and its state; its input is never drawn, and a command
  line or a file path in any text is replaced by neutral words. An answer shows headings, lists, tables, code
  with Copy and links to pages of the app; a picture or a chart says "Open it on the PC". 240 rows draw the newest
  60, with "Show 60 earlier".
- **One round button**: Send, Stop while this device waits for an answer, and Queue while the chat works on
  the PC or other messages wait. A second tap within 800 ms does nothing.
- **The follow-ups**: what is written while a turn runs waits above the composer. Each can be edited, removed or
  sent now, and they go one by one, each once, when the turn before has ended. Stop or a turn that failed pauses the
  list until the person presses Resume. The list is in memory: closing the app empties it, and nothing is sent again.
- **The model button** with the chat's harness, model and level; a change goes with the next message. The
  line under the composer names the PC.

An agent that is off or a harness that is not ready says so above the composer and blocks Send. There is no Attach
and no voice button: nothing on the PC serves them to the phone. Loading: `chat` for the messages (17.6).

**A scheduled chat** ([D-129](24_DECISIONS_AND_OPEN_QUESTIONS.md)): every run of a schedule
opens a new session, so a session whose `schedule_id` is set shows one line above its messages: "Opened by the
schedule "<name>", run on <start>.", or "run by hand on" for Run now, the name from `bots schedules list` (the id while
the schedule is deleted). Open schedule in the header goes to it (`/bots/schedules?schedule=<bot>/<id>`). The chat opens a session from
its address, `/chat?session=<id>`, which is how a run's link reaches it.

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

As built ([Spec 37](37_PLUGIN_PACKAGES.md), [Spec 41](41_EXTENSION_INTERFACES.md) sections 15 to 17). `/plugins` lists every plugin
this PC has, of the five kinds this page knows (profile, connector, dataset, execution, page), each once; `/plugins/marketplace` has every
entry of the catalog as a card.

Source of the list: the catalog (`GET /api/v1/plugins/catalog?kind=all`), what this machine offers by click
(`GET /api/v1/plugins/changes`), `["plugins", "list"]` (`vt.plugins.list.v1`: the packages, the profiles and the datasets) and
`["plugins", "js-list"]` (the pages; in the browser `GET /api/v1/plugins-js`). The number of installed plugins, and the numbers
of the chips, show once all of them were read; a part that could not be read is said above the list.

**Kinds.** Above the list stand five chips, Profile, Connector, Dataset, Execution and Page, each with its number, 0 as well.
Several may be on; none on is every kind, and so are all five. A press is a step of the browser's history. With one kind on, its
name is the heading of the list: Profiles, Connectors, Datasets, Execution algorithms, Pages.

**A chat harness** is the sixth kind of the core ([Spec 41](41_EXTENSION_INTERFACES.md) section 1.1). This page gets its chip,
its row, its review and the words of its removal with FINAL-7609. Until then a harness is installed, listed and removed with
`vth plugins`, which names all that a removal stops; the page names only its schedules there, and says nothing of the
bots, the chats and the saved default that use it.

**Address.** The address is the view: a reload, Back and a pasted link bring it back.

| Address | Page |
|---|---|
| `/plugins?kind=dataset,page`, with only the five names | the list of these kinds |
| `/plugins` with `tab=`, `tier=`, `source=`, `installed=` or `q=`, or with a `kind=` that holds any other word (`js` and `source` of before) | replaced by `/plugins/marketplace` with these filters; `tab=js` alone by `/plugins` |
| `/plugins?create=1&kind=connector` | the list with "Create a plugin" open at Connector; at Page when `kind=` names no kind or several |

**A row** has the title, the id, the owner's badge, the chip of its kind, the summary, the installed and the latest version, how it
stands and what a click does. Under the id stands what matters of its kind, only as far as an answer reports it:

| Kind | Line | From |
|---|---|---|
| profile | Market | `provides` of `plugins list`, else `adds` of the catalog |
| connector | Venues, each once | `provides` (`venue:environment`) |
| execution | Algorithms | `provides` |
| page | Permissions ("None" when the installed page asks for none), and Opens in: its own tab in the left bar | `permissions` of `plugins js-list`, else of the catalog |
| dataset | none: no answer reports its feeds | - |

No answer reports whether a profile is of spot, stock or future either, so its row does not say it. A page that does not load has
no line.

**Picture** (FINAL-77). An entry with a picture shows it. An entry without one shows a tile: its catalog `icon` on one of
the six tones of the design (the chart colours), in the list, on its card in the Marketplace and on the detail page. The tone
is worked out from the id (the sum of its character codes, modulo 6), so an entry has the same tone on every screen and
after a restart. An icon that the app does not know is drawn as `puzzle`. In a list that holds a picture, a tile stands in
the width of a picture, so the titles stay in one line.

**Create a plugin** (New plugin, `?create=1`) asks "What will you create?" with the five kinds in two groups, No Python code
(Profile, Page) and Python code (Connector, Dataset, Execution), each with what its template holds, and gives two commands to
copy, `make new TYPE=<kind> OWNER=your-login SLUG=my-<kind>` and `make check TYPE=<kind> ENTRY=<kind>/your-login/my-<kind>`, for a
copy of the community repository. For a page it also shows how to write one with Vite: the layout, the commands and the rules.
The page runs none of these commands. A kind chosen here is the `kind=` of the address, so the list below shows that kind.

States: nothing of the chosen kinds is installed ("No dataset is installed", or "Nothing of these kinds is installed" for
several), with "Open the Marketplace", which keeps the kinds. With nothing installed at all, `/plugins` alone opens the
marketplace. A change by click opens its review first; a kind that does not change by click here shows the terminal command to
run (D-101).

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

**Built** ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md), [D-151](24_DECISIONS_AND_OPEN_QUESTIONS.md), issue #1165): the app's Settings are a list with nine pages: Appearance (theme, language, accent, text
size, density; a row is never below 44 points), Tabs (the order of the places), Feed cards, Agent view, New
chats (the agent and model one starts with), Voice, Notifications, Troubleshooting and About. A tenth page names the Example
fund. The choices are kept on the device and take effect at once. The computers have a list of their own, each with its state, its page, Pair it again and
Forget. A setting nothing serves yet is named, says "Not available yet" and cannot be pressed.

**The web below 1024 px** ([D-155](24_DECISIONS_AND_OPEN_QUESTIONS.md)) has a list with four pages, each with what is chosen now, and no entry for anything else:

| Page | Address | What it has |
|---|---|---|
| Appearance | `/settings/appearance` | the theme and the language, in the same storage as the PC's (`vt-theme`, `vt-locale`), at work at once and at every width |
| Tabs | `/settings/tabs` | the order of the places, the same list as More, with Reset the order |
| Troubleshooting | `/settings/troubleshooting` | the server's name, address and state; Check the connection, which repeats the reads of Retry; Copy diagnostics: the versions, the name, the address and the state as text, with no key, no pairing code, no text of a chat and no path |
| About | `/settings/about` | the version, and the update card of the PC with the same commands and the same question before an install |

There `/settings?tab=theme` and `?tab=language` open Appearance, `?tab=general` opens About, and the PC's other tabs and an
unknown `/settings/<name>` open the list. From 1024 px up `/settings/appearance` becomes `/settings?tab=theme` and the other
three become `/settings`.

On the PC, Settings sends no check of its own when it opens: it shows the answer of the shell's one
check per page load (section 18.1, `useUpdateCheck`, without `--force`). Check for updates sends
`["update", "check", "--force"]`; on desktop both are the app's own check (`appCheckUpdate`).

The Harnesses tab (`/settings?tab=harnesses`, PC only, row 27) lists `["chat", "harnesses"]`, one
row a harness, and reads the models of each found harness with `["chat", "models", NAME]` once the
rows are shown. A row's switch sends `["chat", "harnesses", "set", NAME, "--enable"]` or
`"--disable"`, and its model picker `--model M`. An open row (`&harness=NAME`) shows the program,
the arguments, the version, the last turn and the sign-in command read only, with the
`vth chat harnesses set NAME --path <path> --arg <argument>` command to copy ([Spec 29](29_CHAT_HARNESSES.md)
section 3 rule 5). A change that fails shows "NAME was not changed" with the reason and keeps
the row as it was.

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
            badge: "loopback" | "vpn" | "lan" | "name" | "public" | "encrypted_pinned" | "encrypted_not_pinned" } | null;   // app only; one for each computer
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

Built with [Spec 18](18_AGENT_SKILL_AND_SETUP.md) section 8 (`web/src/screens/generate-examples/`). Source: `["examples", "status"]`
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

Built with [Spec 10](10_BACKTEST_ENGINE.md) section 13 (`web/src/screens/book-form/`). Sources: `["profiles", "list"]` (with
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

Built with [Spec 30](30_MOBILE_REMOTE.md) section 14 (`web/src/screens/alerts/`, `apps/mobile/src/screens/activity/`; [D-118](24_DECISIONS_AND_OPEN_QUESTIONS.md)),
which defines the alert, its kinds, the commands and the app's screens (`activity list` joins the alerts with
what agents did or ask, section 14.14 there; the PC's page shows the alerts alone); this section is the PC's page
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
  selected: string | null;         // the alert in the detail beside the list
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
   "ref": "p_406287ca", "link": "/research/runs?kind=paper",
   "details": {"session": "p_406287ca", "alpha": "mom_demo", "reason": "stopped", "by": "cli",
               "error": null, "equity": 8578.57, "bars": 1204}},
  {"id": "al_1046", "kind": "live_halted", "severity": "critical", "subject": "binance:main halted",
   "message": "New orders are refused until someone resumes the account on the PC. Reason: halted from work phone.",
   "time": "2026-12-06T09:41:07Z", "read": false, "read_at": null, "count": 1,
   "ref": "binance:main", "link": "/live/accounts?account=binance:main",
   "details": {"account": "binance:main", "environment": "LIVE", "reason": "halted from work phone"}}]}
```

| Platform | Where | What it shows |
|---|---|---|
| Desktop, web | the top bar's bell (the unread count, in the colour of `worst`), Home's Unread alerts figure (18.3), and `/alerts` | a table of severity (icon and word), time, subject and message, with unread rows in bold and Open on each row; All and Unread; Mark all read; the selected alert's detail beside the list when the view is wide enough (14.4) |
| Tablet and phone | the place Activity, `/activity`; the Feed's card with the newest unread alerts; no bell and no badge | the alerts and the events of the agents in one list ([Spec 30](30_MOBILE_REMOTE.md) section 14.9) |

- **Activity** ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md), the app) puts what needs the person first (a question of an agent, its failure
  not read yet, an unread `critical` alert), then Today, Yesterday and Earlier, with All, Unread and Needs you above.
  An item says in words what happened, never a code, a command or a path; opening it marks it read and shows its
  whole text, its details and where it leads. Mark all read stops at the newest item shown
  (`activity read --through`). The PC keeps the alerts as they are here.
- Opening an alert, from its row, its Open or its notification, marks it read and opens its `link`
  in the main view.
- **Notifications.** The shell reads the counts every 15 s (18.1). When `newest` is a later id
  than the last one this window notified (the numbers after `al_` compare), the shell reads
  `["alerts", "list", "--unread", "--limit", "20"]` and notifies each new alert of severity
  `warning` or `critical`: a system notification on the desktop (12.4), an in-page toast on the web;
  at most three at once, then one line "and N more". An `info` alert changes only the badge. The
  first answer after a start only records `newest`, so an old alert never pops up.
- **The live session's alerts** `live_session_waiting`, `live_session_back` and `live_session_stopped`
  ([Spec 33](33_LIVE_CONNECTORS.md) section 14.9) say in their detail why the session waited, or why it ended with the
  code behind the words ("The account is halted (LIVE_SESSION_HALTED)"), and the time of the last bar. A reason or a code this
  version does not know is shown as it came. Their link opens the account.
- The PC holds no alert rule of its own: what an alert is, its severity and its words come from
  `vth` (section 2, rule 1).

The states of Activity are in [Spec 30](30_MOBILE_REMOTE.md) section 14.10.

| State | Desktop and web |
|---|---|
| `loading` | the table's skeleton; the top bar's bell shows no count |
| `empty` | "No alerts. The PC lists here when a live account halts, paper trading stops or pauses, an account needs a sign-in, a run ends, or the examples are ready."; with Unread, "No unread alerts."; no primary action |
| `error` | the `ErrorView` of 17.2 and Retry; the top bar's bell shows `-` with the error as its tooltip |
| `full` | the example above |

### 18.35 Data settings and cache (S-38, PC)

The Storage panel of the Datasets screen ([D-120](24_DECISIONS_AND_OPEN_QUESTIONS.md), `web/src/screens/datasets/storage/`). Source:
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
  in MB (`machine_bytes`; nothing when it is null); "Clear" empties the answering process's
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

Built with [Spec 40](40_STRATEGIES.md) ([D-124](24_DECISIONS_AND_OPEN_QUESTIONS.md) to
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

Built with [Spec 40](40_STRATEGIES.md) section 2. One view in four steps, each in the address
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
  a note. After a look the card "Holdout result" draws the equity of the look above its table, 110 px
  high, with the equal-weight line and the start value of the fit's backtest as its baseline. It reads
  `["runs", "series", RUN, "--what", W]` of the look's own run (`W`: `equity`, `equal_weight`). A failed
  read says so with **Try again**, and the table stays; a look without the series says "This look has no
  equity series."; without equal weight the holdout line stands alone.

**A Returns view** (`mode=returns` with `target` in the address) is the other product of the same steps,
for research only (Spec 40 section 18). It starts no job, it is never saved, and it cannot run on an
account. Source: `["strategies", "returns", "--target", SYMBOL, "--candidates", "a,b"]`, and the same
with `"--method", M, "--cap", C, "--floor", F, "--max-change", X` to combine; one candidate holds weight 1
and sends the method alone.
- **Candidates**: the target instead of the dataset and the profile, then the returns with each
  candidate's own figures and their correlation. The Correlation step says "Shown with the returns" and
  cannot be opened.
- **Combine**: the three built-in methods with cap, floor and change cap, and **Combine the returns**. A
  method written as code stays check only. A refusal stands in this step with its message and what to do,
  and the view of before stays.
- **Results**: the figures in the three blocks (out of sample, in sample, equal weight), with "-" for a
  figure a mix of returns does not have; the growth of 10,000 with equal weight; the drawdown; each fold
  with its weights and what it dropped; the weights for the next days. It says "Net of the fees and
  slippage of each candidate's own backtest." Below it: "A Returns view is not saved and cannot run on an
  account. A strategy needs a profile for its fees, slippage and gates." with **Make a strategy from
  this**, which opens Candidates of a strategy with the same candidates. Before there is a combination:
  "Combine the returns first".
- A change of the target, the candidates, the method or a limit takes the old result away.

| State | Shows |
|---|---|
| loading | the frame while the library, the datasets and the profiles load |
| empty | no alpha: "No alphas yet. Create one with New alpha."; no dataset: "Download data first", with a link to Download (S-14) |
| running | a fit or a look in progress: the step with the job's percent and Cancel; the form is read-only |
| error | a refused fit or save: each problem under its field and a summary at the top; a failed job: its message and Retry |
| full | the step with its data |

### 18.38 Strategy detail and versions (S-41, PC)

Built with [Spec 40](40_STRATEGIES.md) sections 8 and 10. Sources: `["strategies", "show", NAME,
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

Built with [Spec 40](40_STRATEGIES.md) section 10. A dialog over the account detail (S-19) or a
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

### 18.40 Live (S-43, PC)

Built ([D-128](24_DECISIONS_AND_OPEN_QUESTIONS.md), `web/src/screens/live-home/`). Sources: `["connectors", "accounts"]` (every
account with its key, environment, status and `strategy`, 18.18; read every 30 s, as the shell does),
then, for each account on its own and never for one in status `needs_auth`, `["connectors", "account",
KEY, "--day"]` (the snapshot's `currency`, `equity`, positions and trading day) and `["connectors", "orders", KEY]`
(`open_orders` and the order audit's `history`). The action is `["connectors", "halt", KEY]` after the
sheet of 18.19. No read covers every account at once: a slow venue holds back only its own row. The
**Paper** card reads `["paper", "status"]`, with the equity of its newest bars from `["paper",
"table"]`, every 15 s; the Alerts card reads `["alerts", "list"]`.

```ts
interface LiveView {
  accounts: {
    key: string; environment: "SANDBOX" | "LIVE"; status: "needs_auth" | "ready" | "halted" | "live";
    strategy: { active: { name: string; version: number } | null } | null;   // the version line (18.18)
    currency: string | null; equity: string | null;   // connectors account; money stays a string
    open_orders: number | null;       // how many orders open_orders holds
    positions: number | null;         // how many positions the snapshot holds
    last_order: { at: string; side: "BUY" | "SELL"; symbol: string } | null;   // the newest submit row
                                      // of history with sent true
    can_halt: boolean;                // false when already halted
    error: string | null;             // this account's reads failed: its figures stay null
  }[];
}
```

```json
{"accounts": [{"key": "binance:main", "environment": "LIVE", "status": "live",
               "strategy": {"active": {"name": "crypto_core", "version": 2}},
               "currency": "USDT", "equity": "529.32", "open_orders": 1, "positions": 1,
               "last_order": {"at": "2026-12-08T06:58:02Z", "side": "BUY", "symbol": "BTCUSDT"},
               "can_halt": true, "error": null},
              {"key": "okx-sandbox:test", "environment": "SANDBOX", "status": "needs_auth", "strategy": null,
               "currency": null, "equity": null, "open_orders": null, "positions": null, "last_order": null,
               "can_halt": true, "error": null}]}
```

The totals above the table come from the rows: Trading, Ready, Halted and Needs sign-in (counts by
status); **Real money**, the `equity` of the LIVE accounts summed exactly as decimals, one figure per
currency ("529.32 USDT · 120,000,000 VND"), never added across currencies; Open orders and Positions,
the sums of the counts that are known. The table: Account, Money (Sandbox or Live, in words), State,
Runs (the version line), Equity with its currency, Orders, Positions, Last order ("Buy BTCUSDT, 12 min
ago") and Halt on each account not halted yet (13.1). A row opens its account
(`/connectors?account=KEY`). A halt sent from here, the top bar or Home changes the row from its
answer, and the account shows a notice above the table until dismissed. A null figure shows "-": for
`needs_auth`, "Sign in on the PC"; for a failed read, its error and Retry on that row. Empty: "No
accounts yet. Add one in Accounts."

**Profit and loss.** The pages show the figures of [Spec 33](33_LIVE_CONNECTORS.md) section 10.3 and work out none but a
sum over accounts. Live has the Day P&L of each account (`day.total_pnl`), the P&L of the largest positions
(`unrealized_pnl`) and, under Open positions, "Notional total: 19,500 USDT". These rules hold here, on Positions (18.42)
and on the account page (18.19):

- A gain has a plus sign and the tone of a gain, a loss a minus sign and the tone of a loss, zero neither.
- A figure that is null is a dash. Its reason, in words, shows on hover and on focus and is read out; under a figure
  that is itself a button it stands in brackets. An average price the venue does not give reads "Not given by the venue".
- The hint of a day figure names the day and its zone, and says "Before fees" when `fees_included` is false. The hint of a
  mark says when it was read.
- A sum is exact, one figure for each currency, and a dash when a part of it is null. A total over accounts needs every
  account: when one was not read (it needs a sign-in, or its read failed) the place says "Not all accounts could be read"
  and shows no number.
- An older vth, and a paired computer, refuse `--day`: the account is then read without it, the page does not ask that
  server again until it is loaded anew, and the figures it does not get say "The PC did not give this figure".

**The app** ([D-134](24_DECISIONS_AND_OPEN_QUESTIONS.md), [D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md)): Live is one row an account, read only but for Halt, and is always there;
without an account it says "No account yet". A row says the state and Sandbox or Live in words and opens the account's
page (18.19) in Live, `/live?account=KEY`. No total "Real profit today" is shown: the app does not read the day. With several
computers paired the Halt question names the computer, and the halt goes only there ([D-151](24_DECISIONS_AND_OPEN_QUESTIONS.md)).

### 18.41 Orders (S-44, PC)

Built (D-128, `web/src/screens/trading-orders/`). Sources, for each account on its own and never for one in status `needs_auth`:
`["connectors", "orders", KEY]` (`open_orders` from the venue and the audit's `history`) and
`["connectors", "fills", KEY]` (its first page). Actions: **Cancel** on an open order,
`["connectors", "cancel", KEY, CLIENT_ORDER_ID]` after the confirmation of the order ticket (18.20),
and **New order**, a menu of the accounts in status `ready` or `live` that opens that account's order
ticket.

```ts
interface OrderRow {
  account: string; client_order_id: string; symbol: string; side: "BUY" | "SELL";
  type: "MARKET" | "LIMIT"; qty: string;
  filled_qty: string | null;          // open: the venue's; past: its fills' qty summed exactly as decimals
  price: string | null;               // avg_fill_price, else limit_price, else the price of its only fill
  status: string;                     // open: the venue's status; past: below
  open: boolean;                      // in open_orders: it can be cancelled
  updated_at: string;                 // open: the venue's; past: the newest of its audit rows and fills
}
```

The rows: every order of `open_orders` (`open` true), then each order the audit sent (a `submit` row
with `sent` true) that is not open, newest first. A past order's status is `FILLED` when its fills add
up to its quantity, `CANCELED` when a `cancel` row of the audit names it and was sent, and otherwise the
status of its audit `result`; `UNKNOWN` stays `UNKNOWN` and is never guessed (Spec 33 D9).

Orders without a result (`unknown` of `connectors orders`, Spec 33 section 5.7) are rows too, also when the audit has none
for them; each id is one row. The open orders, the fills that add up and a sent cancel come first, as above. Then the
state: `result unknown` is "Result unknown", with the notice "vth asks the venue. Do not send it again." above the table
and "-" for what is filled when no fill names it; `at_venue` is "At the venue", or "Partly filled" when fills name a part;
`not_at_venue` "Not at the venue"; `day_over` "Its day is over"; `by_person` "Settled by a person". A line that holds only
the id shows "-" for its symbol, side, type and quantity. An older vth gives no `unknown`, and the page works without it.

Columns:
Symbol, Account, Side, Filled of quantity, Price, State, Updated (UTC), Client order id, and Cancel on
an open order. Filters, in the address (13.2): account, state (all, open, filled, canceled) and a part
of the symbol in any case. 100 rows, then "Show 100 more". A refused cancel shows "The order was not
cancelled" with the error; one without a definite answer (18.20) shows "The result of the cancel is not known", and the
account is read again. The row stays.

### 18.42 Positions (S-45, PC)

Built (D-128, `web/src/screens/trading-positions/`). Two views, **By account** and **By symbol**; a
total is one figure for each currency and is never added across currencies.

- **By account**: `["connectors", "account", KEY]` for each account on its own, never for one in status
  `needs_auth`. A header with the account, its money badge, status and value, then Symbol, Side, Net
  quantity, Average price, Mark price and Value, as the venue gives `qty`, `avg_price`, `market_price`
  and `market_value`. A value is in the currency of its account; a position's own prices are in the
  instrument's quote currency, which nothing names, so they carry no label. Each account loads and
  fails on its own.
- **By symbol**: `["connectors", "positions", "--by", "symbol"]`, one row a symbol with its quantity
  over the accounts that hold it, and each account's own position under it. A symbol held in two
  currencies says "mixed currencies" and has no value.

**Unrealized P&L** and the marks are those of the PC and read as 18.40 says: by account on each position, with their sum
on the account's own row; by symbol over the accounts, with the newest mark, when the symbol is held in one currency. The
line above the table has the value and the unrealized P&L of the positions shown. An account that was not read
(it needs a sign-in, or its read failed) is named, and the page never says that there are no positions while an account
is unread. Empty, with every account read: "No open positions."

### 18.43 Logs (S-46, PC)

Built (D-128, [Spec 33](33_LIVE_CONNECTORS.md) section 14.6, CCR-33-7, `web/src/screens/trading-logs/`). Sources, for each account on
its own: `["connectors", "log", KEY, "--limit", N]` (`vt.connectors.log.v1`: the account's orders and
events, newest first, N 100 to 500) and `["strategies", "history", KEY, "--limit", "100"]` for the
version switches ([Spec 40](40_STRATEGIES.md) section 11.4), merged newest first by `at`. "Show 100
more" raises N by 100, up to 500; past that the screen names the terminal command.

```ts
interface LogRow {
  at: string; account: string;
  kind: "sent" | "dry_run" | "refused" | "cancel" | "halt" | "resume" | "enable" | "disable" | "sign_in"
        | "switch";                   // switch: a row of strategies history
  actor: string | null;               // user, bot:<id>, device:<id>, live or export; null on a row written
                                      // before CCR-33-7; for a switch, its `by`
  client_order_id: string | null; symbol: string | null; side: "BUY" | "SELL" | null;
  order_value: string | null; currency: string | null;
  price_source: "limit" | "bid" | "ask" | "reference_price" | null;
  error: string | null; reason: string | null;
}
```

Columns: Time (UTC), Account, Kind in words (Order sent, Dry run, Refused, Repeated, Cancel, Halt,
Resume, Enabled, Disabled, Sign-in, Version switch), Who ("You" for `user`, the bot's name, the device's name
from Devices, "Live session", "Export", or "-") and What, the line in words made from the fields
("Buy BTCUSDT, 116.82 USDT at the ask"; "Halted: drift alert"). A row opens its details under it: the
client order id, the order value with its currency, the price source, and the error or the reason. No
file name or line number is shown. Filters, in the address: account and kind. A cancel that came back
with an error is **Refused**, with its reason; an order "refused" with no error is **Repeated**, an
order id sent a second time that was answered with the first order. A sandbox account is never called
live. The trail is kept on this computer, so an account that needs a sign-in still shows its rows.

### 18.44 A market's symbol list (S-48, PC)

Built ([D-131](24_DECISIONS_AND_OPEN_QUESTIONS.md), [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md)
sections 15.3 and 15.6; `web/src/screens/symbol-list/`). Sources: `["data", "markets", "list"]` (its item for the market of the
address, a `MarketSymbols`), `["data", "list", "--all"]` (the state of its two datasets), and the actions
`["data", "markets", "set", MARKET, SYMBOLS]`, `["data", "markets", "reset", MARKET]`,
`["data", "markets", "find", MARKET, QUERY]`, and Download or Refresh of a dataset (18.12).

```ts
type SymbolListView = MarketSymbols & {   // Spec 27 section 15.3
  datasets: Record<"1m" | "1d", { id: string;
              state: "downloaded" | "not_downloaded" | "downloading" | "failed";
              missing: string[] }>;   // the list's symbols the dataset does not hold
  draft: string[] | null;             // the list as edited and not saved; null when unchanged
};
```

```json
{"id": "binance_spot", "broker": "binance", "broker_name": "Binance", "type": "spot", "currency": "USDT",
 "symbols": [{"symbol": "BTCUSDT", "name": "BTC/USDT", "category": null, "rank": 1,
              "value_per_day": 1523000000.0, "source_market": "spot-usdt"},
             {"symbol": "TONUSDT", "name": "TON/USDT", "category": null, "rank": null,
              "value_per_day": 41000000.0, "source_market": "spot-usdt"}],
 "default_count": 100, "added": ["TONUSDT"], "removed": ["USDCUSDT"], "changed": "2026-12-08T09:30:00Z",
 "downloaded": {"1m": [], "1d": ["BTCUSDT", "USDCUSDT"]},
 "datasets": {"1m": {"id": "binance_spot_1m", "state": "not_downloaded", "missing": ["BTCUSDT", "TONUSDT"]},
              "1d": {"id": "binance_spot_1d", "state": "downloaded", "missing": ["TONUSDT"]}},
 "draft": null}
```

The example cuts the list to two symbols. The header names the broker, the market type, the currency,
how many symbols the list has and whether it is the default ("Default top 100" or "Changed on ...").
For each bar size: the dataset's state, with "N missing" and Refresh when it is downloaded, or
Download when it is not. The table: rank, symbol, name, traded value a day in the market's currency
("-" when null), "Added" on an added symbol, and per bar size "Missing" on a symbol its dataset does
not hold. Below it, the default's symbols taken out, each with Add back.

Editing happens in the page: Remove on a row, **Add** (a search of the broker's symbols with `find`,
at most 50, each with its traded value) and **Reset to default**, which asks "Go back to the top 100?
Added symbols leave the list; their bars stay in the datasets." **Save** sends `set` with the whole
list and takes the market from the answer; it is disabled, with the reason, above 500 symbols. Leaving
with a draft asks "Discard changes to the list?". Saving downloads nothing: the datasets show what is
missing, and Refresh fetches it. A market with no list yet is ranked when the page opens ("Ranking
the market...", a few seconds, reading the broker's public data).

## 19. Code that changes

A screen taken from the design keeps the design's folder: `web/src/screens/<screen>/` and
`apps/mobile/src/screens/<screen>/`, with its calls in `web/src/api/` and `apps/mobile/src/api/`. A
page of `web/src/pages/` stays as the route that shows its screen. The rows below name the files as
built; the screens of [D-134](24_DECISIONS_AND_OPEN_QUESTIONS.md) replaced the app's old feature
folders, and a test in each tree (`web/tests/reachable.test.ts`,
`apps/mobile/src/__tests__/reachable.test.ts`) fails on a source file that no entry reaches.

| Part | Files | Spec section |
|---|---|---|
| Shell | `web/src/components/Layout.tsx` (the sidebar with the five sections and the bots, the system menu with the language, the top bar with the jobs list, Halt and the bell), new `web/src/components/workspace/` (palette, `useWorkspace` with version 3, `vt-sidebar` with `sections`, the address state of each view) | 13, 14, 18.1, 18.31 |
| Home | `web/src/pages/Overview.tsx` (the four figures, the live accounts with Halt, the latest runs, Go to; the best runs, venues, alerts card and equity line removed) | 18.3 |
| Live trading | `web/src/pages/Trading.tsx`, `web/src/pages/TradingOrders.tsx`, `web/src/pages/TradingPositions.tsx`, `web/src/pages/TradingLogs.tsx` (new), the `/trading` routes in `web/src/routes/trading.tsx`, the reads in `web/src/api/trading.ts` | 18.40 to 18.43 |
| Schedules | `web/src/pages/Schedules.tsx` and `web/src/screens/schedules/` (the list with the last runs, one schedule, `ScheduleForm.tsx` with repeats and a cron trigger read only, `RunsView.tsx` and `timeline.ts` for the runs board, `BotRuns.tsx` for a bot's latest runs), `web/src/pages/ScheduleRuns.tsx` (the runs board's route), `web/src/api/schedules.ts`, the bot's runs on `web/src/pages/BotWorkspace.tsx`, the scheduled line in `web/src/pages/Chat.tsx`, `web/src/screens/bots/NewAgentDialog.tsx` without an id; `apps/mobile/src/screens/schedules/` (the list and one schedule with its runs, with the pause and resume switch and Run now) | 18.21 to 18.24, [Spec 32](32_BOT_ORGANIZATION_AND_SCHEDULES.md) section 12 |
| Datasets by broker market, universe | `web/src/pages/Datasets.tsx` (market rows, Download by id, Symbols), `web/src/pages/SymbolList.tsx` (new), the universe picker in `web/src/screens/universe-shared/` (new) used by `web/src/pages/NewAlpha.tsx` and `web/src/pages/Studio.tsx` | 18.7, 18.12, 18.44 |
| Language | `web/src/i18n/` (new): the design's catalogs, where the English text is the key, one Vietnamese catalog per area and the quant terms kept in English, with their lookup in the JSX factory, used by every screen taken from the design; the pages not taken over yet keep `web/src/locales/en.ts` and `web/src/locales/vi.ts`; both follow `vt-locale` as built (`web/src/lib/i18n.tsx`); the choice moves from the top bar to the system menu in `web/src/components/Layout.tsx` and stays in Settings | 13.1, row 34 |
| New PC screens | `web/src/pages/Devices.tsx`, `web/src/pages/Settings.tsx`, routes in `web/src/routes/system.tsx` | 13.3, 18.28, Spec 30 section 12.7 |
| Account halt | `web/src/pages/Connectors.tsx` and `web/src/screens/account-detail/`; `apps/mobile/src/screens/account-detail/`, `apps/mobile/src/screens/trading-shared/` (the halt sheet and its confirmation) and `apps/mobile/src/api/live.ts` | 18.19 |
| Account center | `web/src/pages/Connectors.tsx` and `web/src/screens/connectors/` (the two venue groups, the cards, Add account with a venue chosen) | 18.18 |
| Datasets by venue | `web/src/pages/Datasets.tsx` (venue label, filters, import fields), `web/src/pages/DatasetView.tsx` (venue block) | 18.12, 18.13 |
| Alerts | `web/src/pages/Alerts.tsx` (new), the top bar's bell in `web/src/components/Layout.tsx`, the figure in `web/src/pages/Overview.tsx`; the notification in `apps/desktop/src-tauri` (a notification plugin, a new dependency, granted only its own capability); `apps/mobile/src/screens/activity/` (the app's place Activity), `apps/mobile/src/features/alerts/` (the counts poll `AlertCountsProvider.tsx`, the commands in `api.ts` and the link table in `links.ts`) | 18.34, [Spec 30](30_MOBILE_REMOTE.md) section 14.9 |
| Tokens and controls | `web/src/styles.css` (unchanged values), `web/src/design/` (new: the design's tokens, controls and data types, taken over as they are, with the loading parts and busy controls), `apps/mobile/src/theme/tokens.ts` (mapped to the same values) | 16, 17.6 |
| First load | `web/index.html` (the placeholder in the shape of the shell, its failure and slow texts), `web/vite.config.ts` (the built stylesheet becomes a preload), `web/src/main.tsx` (turns it into a stylesheet and draws once it has loaded); `apps/mobile/app.json` (the launch screen in the theme's `bg`), `apps/mobile/app/_layout.tsx` (the shell's shape while the connection is checked) | 17.6 |
| App layout | `apps/mobile/app/(tabs)/_layout.tsx` (the tab bar under 700 pt, the side rail from 700 pt), the design's screens in `apps/mobile/src/screens/` in the look of D-135 on its controls rewritten for React Native in `apps/mobile/src/design/` (the grouped lists, sheets, search bar and add button with the others), list and detail side by side | 15, 18.24 |
| App places ([D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md), [D-151](24_DECISIONS_AND_OPEN_QUESTIONS.md)) | in `apps/mobile/src/`: `screens/app-shell/` (`places.ts`, the More sheet, the computers), `screens/feed/`, `screens/chats/`, `screens/chat/`, `screens/agents/`, `screens/schedules/`, `screens/trading-live/`, `screens/account-detail/`, `screens/activity/`, `screens/app-settings/`, `screens/computers/` and `connection/` | 13.1, 15, 18.2, 18.3, 18.19, 18.21 to 18.24, 18.28, 18.34, 18.40 |
| Pairing | Spec 30 section 12.9 | - |
| Datasets in one list, SQL, cache | `web/src/pages/Datasets.tsx` (the `--all` list, state, memory, Download), `web/src/pages/DatasetView.tsx` (Table, Chart and SQL views, their address), `web/src/pages/Settings.tsx` (the Data section); the OHLCV page and its route removed | 18.12 to 18.15, 18.35 |
| Metrics line, pointer values | one `MetricsLine` component used by every result screen and one pointer layer used by every chart: the design's metric strip and pointer in `web/src/design/`, and their React Native versions in `apps/mobile/src/design/` | 17.4, 17.5 |
| Strategies | `web/src/pages/Strategies.tsx`, `web/src/pages/StrategyBuilder.tsx` and `web/src/pages/StrategyDetail.tsx` (new), the switch dialog in `web/src/screens/switch-version/` (new), the version line in `web/src/pages/Connectors.tsx` and `web/src/pages/Paper.tsx` and on the app's account page | 18.36 to 18.39, 18.17 to 18.19 |
| Tests | Vitest for the workspace state, the address of each view and the palette; Playwright for navigation by address (reload, back, forward), restore from `vt-workspace` versions 1, 2 and 3, the SQL view's refusal message, the pointer label and both themes; jest for the width classes, the halt sheet and the press-and-hold label | 20 |

## 20. Checklist

- [ ] Every screen of section 13.3 has its four states of section 17.1, and each state is tested with
  the example of section 18 as mock data (the empty and error variants made from it).
  Open: tests cover the states of each screen one by one, and no test walks every row of 13.3.
- [ ] The tablet and phone show no feature the table of section 12.2 marks No; a test walks the app's
  routes against the table.
  Open: the app follows the table in code and its link-table and argv tests pass, but no test walks the app's routes against section 12.2.
- [x] The tablet and the phone show the look of section 15, one list of the chats of every agent and New chat
  with its pickers (18.24), and no screen of the app sends a command the `mobile` scope lacks
  ([D-135](24_DECISIONS_AND_OPEN_QUESTIONS.md), [D-149](24_DECISIONS_AND_OPEN_QUESTIONS.md)).
- [x] No screen is blank while an answer is on the way: every data screen shows its loading parts of
  section 17.6, a second read keeps the data with "Updating", and a busy control keeps its width and
  takes no second press; the built `index.html` paints its placeholder before the stylesheet and the
  script arrive, says so when either fails, and the desktop app still draws under its content
  security policy ([D-135](24_DECISIONS_AND_OPEN_QUESTIONS.md)).
- [x] Desktop and web render the same build; the desktop-only items of section 12.4 are the only
  differences.
- [x] Every view is one address: a reload, back and forward show the same view, and the palette's
  recent entries come back from `vt-workspace` version 3; a broken value opens Overview without an
  error ([D-121](24_DECISIONS_AND_OPEN_QUESTIONS.md), [D-128](24_DECISIONS_AND_OPEN_QUESTIONS.md)).
- [x] The dock's page context is the address of the main view, with the `account` key removed
  ([Spec 39](39_BOT_DOCK.md) section 9.8).
- [x] The five sections and the system menu hold every screen of 13.3 as 13.1 places it; a section
  header only opens and closes, Bots is open by default, Research and Live trading open while the
  address is in them, and the choice survives a reload ([D-128](24_DECISIONS_AND_OPEN_QUESTIONS.md)).
- [x] Home shows the four figures (three on the app), the live accounts with Halt, the five latest
  runs with the metrics line and the shortcuts; one failed source never empties the others (18.3).
- [x] Live, Orders, Positions and Logs read each account on its own; money totals never add two
  currencies; Cancel and Halt ask for confirmation; no raw file is shown (18.40 to 18.43).
- [x] The schedules list shows each schedule's last 8 runs, the form offers once, every and repeats and
  shows a cron trigger read only, the runs board draws the runs and the fire times to come, and every
  run links to the new session it opened (18.22 to 18.24, [D-129](24_DECISIONS_AND_OPEN_QUESTIONS.md),
  [D-133](24_DECISIONS_AND_OPEN_QUESTIONS.md)).
- [x] New bot asks for no id ([D-130](24_DECISIONS_AND_OPEN_QUESTIONS.md), 18.21).
- [x] Every broker market shows at `1m` and `1d` in the dataset list, downloaded or not, with what its
  list lacks; the symbol list edits, resets and finds; an alpha's universe previews its symbols and
  offers only the profiles that fit (18.7, 18.12, 18.44, [D-131](24_DECISIONS_AND_OPEN_QUESTIONS.md)).
- [ ] Every word of the UI is in English and Vietnamese, quant terms in English, chosen in the system
  menu or Settings (row 34).
  Open: the PC's screens have both languages, each tested; the app's new screens have English text only and fall back to it under `vi`.
- [x] The dataset list shows every dataset, downloaded or not, with its state, memory estimate and
  action; Table, Chart and SQL are in the address; the SQL view shows the box's limits and its
  refusals verbatim (sections 18.12, 18.13).
- [x] The metrics line shows the five items in the same order and words on every result screen of
  section 17.5, and every chart shows the value under the pointer (section 17.4).
- [x] Below 900 px the dock is a sheet and the PC feature set is unchanged.
- [ ] Every screen passes WCAG 2.1 AA contrast in both themes; the Playwright screenshots run once per
  theme.
  Open: the token pairs are tested for contrast in both themes; no Playwright run takes a screenshot of every screen once per theme.
- [x] The live halt asks for confirmation on every platform, and no tablet or phone screen offers
  resume, enable or caps.
- [ ] No component holds a colour literal or a formula for a metric, a fee or a quantity (section 9).
  Open: tests scan the design kit, the screens and the app's theme, and pass; `web/src/components/Chart.tsx` and `web/src/components/alphas/Combiner.tsx` still write hex colours.
- [x] Generate examples is offered by the PC's empty Overview and its shortcuts; a partial result lists each failed step with its error (section 18.32).
- [x] The book form only picks profiles and never edits one; Start stays disabled until Check passes
  for the current values; a book run shows the book and each leg side by side on every platform
  (sections 18.9 and 18.33).
- [x] Every account shows a Sandbox or Live badge in words; Add account groups the sandbox and the
  live connectors and disables a live connector that is not installed (section 18.18).
- [x] The account center lists every venue of Spec 33 section 15.1 in two groups, stock brokers and
  crypto exchanges, each card Connected or Not connected with its reason in words; the tablet and
  the phone show it without an add action (section 18.18).
- [ ] Every dataset row and detail names its venue and bar size; two venues are never shown as one
  series, and the Merge tab shows the refusal of a union across venues with its prefix fields
  (sections 18.12 and 18.13).
  Open: the venue and bar size are shown and two venues are never one series, but the design's dataset page has no Merge tab, so no screen shows the refusal of a union across venues; `vth data merge` is the only way.
- [x] Alerts are one list on every platform: newest first, the four states of section 17.1, the
  severity in words; opening one marks it read; Mark all read marks only up to the newest alert
  shown; only `warning` and `critical` alerts notify on the desktop or toast on the web; no platform
  offers push (section 18.34, [Spec 30](30_MOBILE_REMOTE.md) section 14).
- [x] The strategy screens put the out-of-sample block first and every warning in words; the
  builder's step and fit run are in the address; the switch dialog lists every gate with what is
  missing, and enables Confirm only when all pass and, for a live account, once the account is typed;
  the tablet and the phone show only the version line of an account or a paper session (sections
  18.36 to 18.39).
