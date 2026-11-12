# Spec 16: Web UI (Research Dashboard)

| | |
|---|---|
| **Status** | Draft. Ready to start once the CLI JSON schemas of M3 are frozen. |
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
| Backtest page, optimize page, runs browser, run detail, alphas catalog, profiles catalog and validator | Paper trading screens (a read-only session monitor may follow in M6) |
| Runs on the user's own machine, bound to `127.0.0.1` | Multi-user access, login, remote hosting |
| Reads everything through `pbt --json` | Any direct database access or trading logic in TypeScript |

## 2. Architecture

```
Browser (React)  ──fetch / EventSource──►  Next.js server (Node)  ──execFile / spawn──►  pbt --json | --ndjson
                                             route handlers only                           (Python, in-process engine)
```

Rules:

1. **The web app contains no trading logic.** It builds argument lists, runs `pbt`, and shows the
   JSON it gets back.
2. **One bridge module** (`web/src/lib/pbt.ts`) is the only place that starts a process.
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
│   │   └── api/
│   │       ├── alphas/route.ts           # GET  -> pbt alphas list
│   │       ├── profiles/route.ts         # GET  -> pbt profiles list
│   │       ├── profiles/validate/route.ts# POST -> pbt profiles validate (temp file)
│   │       ├── data/route.ts             # GET  -> list of panel files + pbt data inspect
│   │       ├── runs/route.ts             # GET  -> pbt runs list
│   │       ├── runs/[id]/route.ts        # GET  -> pbt runs show
│   │       ├── runs/[id]/export/route.ts # GET  -> pbt runs export
│   │       ├── jobs/route.ts             # POST -> start backtest | optimize | check ; GET -> list jobs
│   │       ├── jobs/[id]/route.ts        # GET  -> job status ; DELETE -> cancel
│   │       └── jobs/[id]/events/route.ts # GET  -> server-sent events
│   ├── lib/
│   │   ├── pbt.ts                        # the bridge
│   │   ├── args.ts                       # typed request -> argument list
│   │   ├── jobs.ts                       # in-memory job registry
│   │   └── types.gen.ts                  # generated
│   ├── components/
│   │   ├── charts/                       # EquityChart, DrawdownChart, ParameterHeatmap
│   │   ├── forms/                        # ParamForm, RiskForm, GridBuilder
│   │   ├── tables/                       # RunsTable, StepsTable, TradesTable
│   │   └── ui/                           # buttons, inputs, dialogs
│   └── styles/globals.css
└── tests/
```

Ownership inside `web/` follows the same idea as the Python package: one page directory or one
component directory per task, shared files (`lib/pbt.ts`, `lib/args.ts`, `types.gen.ts`,
`layout.tsx`) owned by the WEB lane lead.

## 5. The bridge (`lib/pbt.ts`)

```ts
export async function pbtJson<T>(args: string[], opts?: { timeoutMs?: number }): Promise<T>;
export function pbtStream(args: string[]): { id: string; events: AsyncIterable<PbtEvent>; cancel(): void };
```

| Rule | Detail |
|---|---|
| Executable | `process.env.PBT_BIN`, default `../.venv/bin/pbt` |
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
| Alpha | Must be a name returned by `pbt alphas list`. File paths are not accepted from the browser. |
| Profile | Must be an id returned by `pbt profiles list` |
| Data file | Must be one of the files found under `data/` by the server |
| Parameter names | Must be parameters of the chosen alpha |
| Parameter values, grid values | Validated against the declared type; passed as separate arguments |
| Constraint | Passed as one argument; validated by the CLI's own evaluator |
| Uploaded profile YAML | Written to a temp file with a server-chosen name; size limit 64 KB |
| Server binding | `127.0.0.1` only. `pbt ui --host` other than localhost prints a warning and requires `--i-understand`. |

## 6. Jobs

- A job is one running `pbt` process started by `POST /api/jobs` with
  `{kind: "backtest" | "optimize" | "check", request: {...}}`.
- The registry is in memory in the Next.js server. At most 2 jobs run at once; more are queued.
- `GET /api/jobs/:id/events` streams the NDJSON events as server-sent events and replays past events
  for a client that connects late.
- When a job ends, its final `result` holds a `run_id`. The UI links to `/runs/<run_id>`. Results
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
| Settings | Objective, minimum trades, split (fraction or date, or off with a visible "in-sample only" label), jobs |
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
- Profiles: cards with the rules in plain words (for example "Bought shares can be sold from 13:00
  two trading days later"); a validator panel where YAML is pasted and problems are listed by field.

## 8. Launch

```bash
pbt ui [--port 3000] [--open]        # runs `npm run start` in web/ with the right environment
cd web && npm install && npm run dev # development
```

`pbt ui` checks that Node is installed and that `web/` has been built, and prints the exact command
to fix what is missing.

## 9. Acceptance checklist

- [ ] No TypeScript file contains a formula for a metric, a fee, a weight or a quantity.
- [ ] `types.gen.ts` is generated; CI fails if it is out of date with the schema files.
- [ ] Every route handler goes through `lib/pbt.ts`; a lint rule forbids importing `child_process` elsewhere.
- [ ] Input rules in section 5.1 are enforced on the server and tested (an unknown alpha name, a path as alpha, an unknown parameter are rejected with HTTP 400).
- [ ] A backtest started in the browser appears in `pbt runs list` in the terminal, and the reverse.
- [ ] Cancelling a job stops the Python process.
- [ ] The optimize page never shows training metrics without the test columns unless the split is off, in which case the label "in-sample only" is visible.
- [ ] The three end-to-end tests pass: run a backtest; run a small sweep; open a stored run.
- [ ] The server listens on `127.0.0.1` by default.

## 10. Tasks

`WEB-01` to `WEB-12` on the [task board](23_TASK_BOARD.md).
