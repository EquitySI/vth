import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { useJobs } from "../../src/api/jobs";
import { type CliEvent, type Envelope, type Transport, setTransport } from "../../src/api/transport";
import type { MetricsBlock, StrategyDiff, StrategyFit, StrategyFitRequest, StrategyHoldout, StrategyShow, StrategyVersion } from "../../src/design/contract/strategies";
import { I18nBridge } from "../../src/i18n";
import { I18nProvider } from "../../src/lib/i18n";
import { strategiesRoutes } from "../../src/routes/strategies";

// The fake PC of a strategy's detail (S-41): `strategies show`, the fit and holdout runs, the builder's choices, and the
// streamed reproduce, refit and paper start. tests/strategy-detail.test.tsx and tests/strategy-paper.test.tsx share it.

export const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
export const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

// ------------------------------------------------------------------------------------------------ the fixtures

export const block = (sharpe: number): MetricsBlock => ({
  total_return: 0.4,
  sharpe_ratio: sharpe,
  annual_volatility: 0.14,
  max_drawdown: -0.16,
  fee_rate: 0.03,
  turnover: 9.8,
  cost_drag: 0.012,
  win_rate: 0.53,
  round_trips: 120,
});

export const library = (name: string, over: Record<string, unknown> = {}) => ({
  name,
  description: `${name} description`,
  file: `alphas/${name}.py`,
  source_hash: "96786eea6d99ed9c",
  modified: "2026-12-01T00:00:00Z",
  error: null,
  runs: 3,
  succeeded: 3,
  best_sharpe: 1.4,
  metrics: { sharpe_ratio: 1.4, total_return: 0.18, max_drawdown: -0.09, win_rate: 0.54, turnover: 12.3 },
  metrics_run: "r_67341871",
  last_run: { id: "r_67341871", created: "2026-12-01T00:00:00Z", state: "succeeded", dataset: "majors_1d", profile: "binance_spot" },
  datasets: ["majors_1d"],
  profiles: ["binance_spot"],
  params: [],
  data: null,
  ...over,
});

export const LIBRARY = [library("mom_demo"), library("rev_demo"), library("carry_demo"), library("broken_one", { error: "SyntaxError: line 12", metrics: null })];
export const DATASETS = [
  { id: "majors_1d", file: "majors_1d.parquet", interval: "1d", start: "2021-01-01", end: "2026-11-30", source: "binance", market: "spot-usdt", valid: true, symbols: ["BTCUSDT"], problems: [] },
];
export const PROFILES = [{ id: "binance_spot", builtin: true, file: "", valid: true, problems: [], profile: { currency: "USDT" } }];

export const day = (n: number) => `2021-${String(1 + Math.floor(n / 28)).padStart(2, "0")}-${String(1 + (n % 28)).padStart(2, "0")}`;
export const period = (start: string, end: string, days: number) => ({ start, end, days });

/** A fit of the given alphas as `strategies fit` answers (`vt.strategies.fit.v1`); `until` stops after the correlation. */
export function fit(run: string, names: string[], until: "correlation" | null = null, request: StrategyFitRequest | null = null): StrategyFit {
  const weight = 1 / names.length;
  const matrix = names.map((_, i) => names.map((__, j) => (i === j ? 1 : 0.3)));
  const asked: StrategyFitRequest = request ?? {
    dataset: "majors_1d",
    profile: "binance_spot",
    start: "2021-01-01",
    end: "2026-11-30",
    candidates: names.map((alpha) => ({ alpha, params: {} })),
    correlation: { threshold: 0.7, window_days: 252, min_days: 120, unstable_gap: 0.2 },
    weights: { method: "equal", cap: 0.2, floor: 0.01, max_change: 0.1 },
    walk_forward: { mode: "rolling", window_days: 252, step_days: 63, embargo_days: 0 },
    holdout_months: 6,
    warn: { oos_ratio: 0.5, min_years: 2.0, unstable_share: 0.5, risk_share: 0.5 },
    backtest: { initial_cash: 10000, fill_at: "NEXT_OPEN", slippage_bps: 5 },
    risk: { max_gross_leverage: 1.0 },
  };
  const whole = until === null;
  return {
    run,
    until,
    from_version: null,
    reproduce_of: null,
    request: asked,
    data: {
      dataset: "majors_1d",
      venue: { source: "binance", market: "spot-usdt" },
      interval: "1d",
      profile: "binance_spot",
      fingerprint: "vt1:5d2f",
      rows_fingerprint: "rf1:aa",
      start: "2021-01-01",
      as_of: "2026-11-30",
      days: 2160,
    },
    periods: {
      unused: period("2021-01-01", "2021-01-24", 24),
      oos: period("2021-10-04", "2026-05-31", 1701),
      holdout: period("2026-06-01", "2026-11-30", 183),
      next: period("2026-03-24", "2026-11-30", 252),
      refit_due: "2027-02-01",
    },
    candidates: names.map((alpha) => ({
      alpha,
      source_hash: "67be89ff90514f65",
      params: {},
      first_saved: "2026-01-01T00:00:00Z",
      first_day: "2021-01-25",
      days: 2000,
      next: "member",
      duplicate_of: null,
      train_sharpe: 1.1,
      folds_selected: 20,
    })),
    correlation: { alphas: names, recent: matrix, full: matrix, unstable: [], rank_gap: [] },
    folds: whole
      ? [0, 1].map((fold) => ({
          fold,
          train: period("2021-01-25", "2021-10-03", 252),
          test: period(day(300 + fold * 63), day(362 + fold * 63), 63),
          method_used: "equal",
          step: 1,
          members: names.map((alpha) => ({ alpha, target: weight, weight })),
          dropped: [],
          train_sharpe: 1.2,
          test_return: 0.04,
        }))
      : [],
    next: whole ? { method_used: "equal", step: 1, members: names.map((alpha) => ({ alpha, weight, risk_share: null })) } : null,
    metrics: whole ? { out_of_sample: block(1.12), in_sample: block(1.71), equal_weight: block(1.01) } : null,
    members: whole ? names.map((alpha) => ({ alpha, contribution: 0.1, standalone: block(0.9), standalone_from: "2021-10-04" })) : [],
    residual: whole ? -0.01 : null,
    warnings: [{ code: "variants", severity: "info", message: "2 fits on majors_1d with a candidate in common, this one included.", detail: { variants: 2 } }],
    variants: 2,
    holdout_looks: 0,
    engine_version: "0.3.1",
    reproduced: null,
  };
}

export const holdoutDoc = (fitRun: string): StrategyHoldout => ({
  run: "r_look0001",
  fit_run: fitRun,
  period: period("2026-06-01", "2026-11-30", 183),
  blocks: [{ block: 0, train: period("2025-06-01", "2026-05-31", 365), test: period("2026-06-01", "2026-11-30", 183), members: [{ alpha: "mom_demo", weight: 0.5 }] }],
  metrics: { holdout: block(0.8), equal_weight: block(0.7) },
  look: { number: 1, by: "web:trader", at: "2026-12-10T08:00:00Z" },
  warnings: [],
});

export const TABLES: Record<string, Record<string, unknown[]>> = {
  equity: { datetime: ["2021-10-04T00:00:00Z", "2022-01-04T00:00:00Z", "2022-06-04T00:00:00Z"], equity: [10000, 10500, 11000], drawdown: [0, -0.01, 0] },
  equal_weight: { datetime: ["2021-10-04T00:00:00Z", "2022-01-04T00:00:00Z", "2022-06-04T00:00:00Z"], equity: [10000, 10400, 10800], drawdown: [0, -0.02, 0] },
  weights: { fold: [0, 0, 1, 1], first_day: ["2021-10-04", "2021-10-04", "2022-01-04", "2022-01-04"], member: ["mom_demo", "rev_demo", "mom_demo", "rev_demo"], target: [0.5, 0.5, 0.5, 0.5], weight: [0.5, 0.5, 0.5, 0.5] },
  contributions: { datetime: ["2021-10-04T00:00:00Z", "2022-01-04T00:00:00Z", "2022-06-04T00:00:00Z"], mom_demo: [0, 0.01, 0.02], rev_demo: [0, 0.02, 0.03], residual: [0, -0.001, -0.002] },
};

/** The tables a look at the holdout stores on its own run: its equity and the equal-weight one, day by day. */
export const LOOK_TABLES: Record<string, Record<string, unknown[]>> = {
  equity: { datetime: ["2026-06-01T00:00:00Z", "2026-08-31T00:00:00Z", "2026-11-30T00:00:00Z"], equity: [10000, 10250, 10640], drawdown: [0, -0.01, 0] },
  equal_weight: { datetime: ["2026-06-01T00:00:00Z", "2026-08-31T00:00:00Z", "2026-11-30T00:00:00Z"], equity: [10000, 10120, 10310], drawdown: [0, -0.02, 0] },
};
/** What `runs series` says of a run that has no such table. */
export const noTable = (what: string) => fail("ALPHA_NOT_FOUND", `run 'r_look0001' has no '${what}' table.`);


export const NAMES = ["mom_demo", "rev_demo"];
export const FIT = fit("r_fit00001", NAMES);

/** A version as `strategies show` answers it (`vt.strategies.version.v1`). */
export function version(n: number, over: Partial<StrategyVersion> = {}): StrategyVersion {
  return {
    strategy: "crypto_core",
    version: n,
    created: `2026-1${n}-01T08:02:11Z`,
    created_by: "web:trader",
    note: `version ${n}`,
    fit_run: "r_fit00001",
    refit_of: n === 3 ? 2 : null,
    members: NAMES.map((alpha) => ({ alpha, source_hash: "67be89ff90514f65", params: {}, weight: 0.5, first_saved: "2026-01-01T00:00:00Z" })),
    candidates: NAMES.map((alpha) => ({ alpha, source_hash: "67be89ff90514f65", next: "member" as const, folds_selected: 20 })),
    settings: { correlation: FIT.request.correlation, weights: FIT.request.weights, walk_forward: FIT.request.walk_forward, holdout_months: 6, warn: FIT.request.warn },
    backtest: {},
    risk: {},
    profile: { id: "binance_spot", content_hash: "abc123" },
    engine_version: "0.3.1",
    operators: [],
    data: FIT.data,
    windows: { next: FIT.periods.next, oos: FIT.periods.oos!, holdout: FIT.periods.holdout, refit_due: "2027-02-01" },
    metrics: FIT.metrics!,
    warnings: [],
    variants: 2,
    looks: [],
    ...over,
  };
}

export function show(n: number, over: Partial<StrategyShow> = {}): StrategyShow {
  return {
    version: version(n),
    versions: [3, 2, 1].map((v) => ({ version: v, created: `2026-1${v}-01T08:02:11Z`, refit_of: v === 3 ? 2 : null, members: 2, method: "equal" as const, sharpe_ratio: 1 + v / 10, refit_due: "2027-02-01" })),
    stages: [
      {
        kind: "paper",
        ref: "p_7c3e91d2",
        first: "2026-12-01T08:30:12Z",
        last: null,
        days: 6,
        decisions: 6,
        checked: 6,
        matched: 6,
        fills: 31,
        errors: null,
        meets: [],
        missing: ["8 more days of paper (6 of 14)"],
      },
    ],
    accounts: [{ account: "binance:main", environment: "LIVE", version: 2, state: "active", since: "2026-10-04T00:00:00Z" }],
    paper: [{ session: "p_7c3e91d2", version: 3, since: "2026-12-01T08:30:12Z", state: "running" }],
    reproduced: null,
    due: false,
    ...over,
  };
}

export const DIFF: StrategyDiff = {
  a: "crypto_core@2",
  b: "crypto_core@3",
  members: [
    { alpha: "mom_demo", a: { source_hash: "7171b01f192b2190", weight: 0.21 }, b: { source_hash: "7171b01f192b2190", weight: 0.17 } },
    { alpha: "vol_target", a: null, b: { source_hash: "9bb60185a3a3b491", weight: 0.19 } },
  ],
  changes: [{ key: "settings.weights.method", a: "inverse_vol", b: "risk_parity" }],
};

// ------------------------------------------------------------------------------------------------ the fake PC

export interface Pc {
  calls: string[][];
  show: (n: number | null) => StrategyShow | null;
  /** Holds the end of a streamed command until it is released. */
  hold: boolean;
  release: (() => void) | null;
  /** Holds the answer of `strategies show`. */
  showGate: (() => Promise<void>) | null;
  /** What a streamed fit answers with. */
  reproduced: { ok: boolean; differences: string[] } | null;
  /** `paper start` ends with this before its evidence; null: the session starts and runs. */
  paperRefusal?: Envelope | null | undefined;
  /** What `runs series` answers for the holdout look's run; `LOOK_TABLES` when left out. */
  lookSeries?: ((what: string) => Envelope | Promise<Envelope>) | undefined;
}

export let pc: Pc;
export const argvs = (...head: string[]) => pc.calls.filter((argv) => head.every((word, at) => argv[at] === word));
export const flag = (argv: string[], name: string) => (argv.includes(name) ? argv[argv.indexOf(name) + 1] : undefined);

export const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    const [a, b] = argv;
    if (a === "strategies" && b === "show") {
      if (pc.showGate) await pc.showGate();
      const wanted = flag(argv, "--version");
      const found = argv[2] === "crypto_core" ? pc.show(wanted === undefined ? null : Number(wanted)) : null;
      return found ? ok(found) : fail("STRATEGY_NOT_FOUND", `No strategy named '${argv[2]}'.`);
    }
    if (a === "strategies" && b === "diff") return ok({ ...DIFF, a: argv[2], b: argv[3] });
    if (a === "strategies" && b === "list") return ok({ items: [{ name: "crypto_core" }] });
    if (a === "alphas" && b === "library") return ok({ items: LIBRARY });
    if (a === "data" && b === "list") return ok({ items: DATASETS });
    if (a === "profiles" && b === "list") return ok({ items: PROFILES });
    if (a === "runs" && b === "show") {
      if (argv[2] === "r_look0001") return ok({ run: { id: "r_look0001", kind: "strategy_holdout", state: "succeeded", metrics: holdoutDoc("r_fit00001") }, book: null });
      return argv[2] === "r_fit00001" || argv[2] === "r_5b0e8d64" ? ok({ run: { id: argv[2], kind: "strategy_fit", state: "succeeded", metrics: { ...FIT, run: argv[2] } }, book: null }) : fail("STORE_ERROR", `run '${argv[2]}' was not found.`);
    }
    if (a === "runs" && b === "list") return ok({ total: 0, page: 1, page_size: 10, items: [] });
    if (a === "runs" && b === "series" && argv[2] === "r_look0001") {
      const what = flag(argv, "--what") ?? "equity";
      return pc.lookSeries ? pc.lookSeries(what) : ok(LOOK_TABLES[what]);
    }
    if (a === "runs" && b === "series") return ok(TABLES[flag(argv, "--what") ?? "equity"]);
    return fail("offline", "not served");
  },
  stream(argv, onEvent) {
    pc.calls.push(argv);
    const emit = (event: CliEvent) => onEvent(event);
    const done = (async (): Promise<Envelope> => {
      emit({ event: "start" });
      if (argv[0] === "paper" && argv[1] === "start") {
        if (pc.paperRefusal) return pc.paperRefusal;
        emit({ event: "evidence", version: flag(argv, "--strategy") ?? "" });
        // A paper session runs until it is stopped.
        return new Promise<Envelope>(() => undefined);
      }
      emit({ event: "progress", stage: "candidates", percent: 40, label: "mom_demo" });
      if (pc.hold) await new Promise<void>((resolve) => (pc.release = resolve));
      if (argv[1] === "reproduce") return ok({ ...fit("r_5b0e8d64", NAMES), reproduce_of: argv[2], reproduced: pc.reproduced ?? { ok: true, differences: [] } });
      if (argv[1] === "fit") return ok({ ...fit("r_refit001", NAMES), from_version: flag(argv, "--from-version") ?? null });
      return fail("offline", "not served");
    })();
    return { cancel() {}, done };
  },
};

export let router: ReturnType<typeof createMemoryRouter>;

export function Probe() {
  const here = useLocation();
  const jobs = useJobs();
  return (
    <>
      <output data-testid="address">{here.pathname + here.search}</output>
      <output data-testid="jobs">{jobs.map((job) => `${job.kind}:${job.state}`).join(" ")}</output>
      <Outlet />
    </>
  );
}

export function open(address = "/research/strategies/crypto_core", over: Partial<Pc> = {}) {
  pc = { calls: [], paperRefusal: null, show: (n) => (n === null || [1, 2, 3].includes(n) ? show(n ?? 3) : null), hold: false, release: null, showGate: null, reproduced: null, ...over };
  setTransport(transport);
  router = createMemoryRouter([{ element: <Probe />, children: [...strategiesRoutes, { path: "*", element: <p>another page</p> }] }], { initialEntries: [address] });
  return render(
    <I18nProvider>
      <I18nBridge>
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <RouterProvider router={router} />
        </QueryClientProvider>
      </I18nBridge>
    </I18nProvider>,
  );
}

export const address = () => screen.getByTestId("address").textContent;
export const press = (name: string | RegExp, scope: HTMLElement = document.body) => fireEvent.click(within(scope).getByRole("button", { name }));
export const header = () => screen.findByRole("heading", { name: "crypto_core@3" });
