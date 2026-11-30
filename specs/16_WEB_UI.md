# Spec 16: Web UI (Research Dashboard)

| | |
|---|---|
| **Status** | **Superseded by [Spec 26](26_PYTHON_API_AND_VITE_UI.md)** (decisions D-52 and D-53; status meanings in [Spec 00](00_INDEX.md) section 3): the UI is a Vite + React app served by the Python FastAPI server, which reaches the core through the gateway ([D-71](24_DECISIONS_AND_OPEN_QUESTIONS.md), [Spec 28](28_CLI_CORE_AND_CLIENTS.md) section 5.2), not a Next.js app. Kept for the page and input rules, which still apply. |
| **Milestone** | M4 |
| **Owner lane** | WEB |
| **Code** | `web/` |
| **Depends on** | [13 CLI](13_CLI.md) (JSON schemas, NDJSON events) |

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
