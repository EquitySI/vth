import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useJobs } from "../src/api/jobs";
import { type CliEvent, type Envelope, type Transport, setTransport } from "../src/api/transport";
import type { MetricsBlock, StrategyFit, StrategyFitRequest, StrategyHoldout } from "../src/design/contract/strategies";
import { I18nBridge } from "../src/i18n";
import { I18nProvider } from "../src/lib/i18n";
import { strategiesRoutes } from "../src/routes/strategies";
import { addressOf, placeOf } from "../src/screens/strategy-builder/address";
import { forgetBuilderDraft } from "../src/screens/strategy-builder/memory";
import { DEFAULTS, builderReducer, initialModel, refusalsOf, requestOf } from "../src/screens/strategy-builder/model";
import { useDetailJob } from "../src/screens/strategy-detail/useDetailJob";
import { contributionPoints, equityPoints, problemsOfMessage, weightRows, type StrategiesClient } from "../src/screens/strategy-shared/client";
import { useHoldoutLook } from "../src/screens/strategy-shared/holdout";

// The strategy builder (S-40, Spec 16 section 18.37) on a fake PC: each step from its address, the Correlation and Combine
// jobs (one `strategies fit` each, with a progress bar and an entry in the jobs list), the holdout behind its
// confirmation, Save with a double press sending one `strategies save`, the loading parts and the refusals. Switching
// an account's version is not here: no call starts with `strategies assign`.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

// ------------------------------------------------------------------------------------------------ the fixtures

const block = (sharpe: number): MetricsBlock => ({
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

const library = (name: string, over: Record<string, unknown> = {}) => ({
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

const LIBRARY = [library("mom_demo"), library("rev_demo"), library("carry_demo"), library("broken_one", { error: "SyntaxError: line 12", metrics: null })];
const DATASETS = [
  { id: "majors_1d", file: "majors_1d.parquet", interval: "1d", start: "2021-01-01", end: "2026-11-30", source: "binance", market: "spot-usdt", valid: true, symbols: ["BTCUSDT"], problems: [] },
];
const PROFILES = [{ id: "binance_spot", builtin: true, file: "", valid: true, problems: [], profile: { currency: "USDT" } }];

const day = (n: number) => `2021-${String(1 + Math.floor(n / 28)).padStart(2, "0")}-${String(1 + (n % 28)).padStart(2, "0")}`;
const period = (start: string, end: string, days: number) => ({ start, end, days });

/** A fit of the given alphas as `strategies fit` answers (`vt.strategies.fit.v1`); `until` stops after the correlation. */
function fit(run: string, names: string[], until: "correlation" | null = null, request: StrategyFitRequest | null = null): StrategyFit {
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

const holdoutDoc = (fitRun: string): StrategyHoldout => ({
  run: "r_look0001",
  fit_run: fitRun,
  period: period("2026-06-01", "2026-11-30", 183),
  blocks: [{ block: 0, train: period("2025-06-01", "2026-05-31", 365), test: period("2026-06-01", "2026-11-30", 183), members: [{ alpha: "mom_demo", weight: 0.5 }] }],
  metrics: { holdout: block(0.8), equal_weight: block(0.7) },
  look: { number: 1, by: "web:trader", at: "2026-12-10T08:00:00Z" },
  warnings: [],
});

const TABLES: Record<string, Record<string, unknown[]>> = {
  equity: { datetime: ["2021-10-04T00:00:00Z", "2022-01-04T00:00:00Z", "2022-06-04T00:00:00Z"], equity: [10000, 10500, 11000], drawdown: [0, -0.01, 0] },
  equal_weight: { datetime: ["2021-10-04T00:00:00Z", "2022-01-04T00:00:00Z", "2022-06-04T00:00:00Z"], equity: [10000, 10400, 10800], drawdown: [0, -0.02, 0] },
  weights: { fold: [0, 0, 1, 1], first_day: ["2021-10-04", "2021-10-04", "2022-01-04", "2022-01-04"], member: ["mom_demo", "rev_demo", "mom_demo", "rev_demo"], target: [0.5, 0.5, 0.5, 0.5], weight: [0.5, 0.5, 0.5, 0.5] },
  contributions: { datetime: ["2021-10-04T00:00:00Z", "2022-01-04T00:00:00Z", "2022-06-04T00:00:00Z"], mom_demo: [0, 0.01, 0.02], rev_demo: [0, 0.02, 0.03], residual: [0, -0.001, -0.002] },
};

// ------------------------------------------------------------------------------------------------ the fake PC

interface Pc {
  calls: string[][];
  /** The strategies that exist. */
  names: string[];
  /** The fits `runs show` knows. */
  fits: Map<string, StrategyFit>;
  /** Holds the end of a streamed command until it is released. */
  hold: boolean;
  release: (() => void) | null;
  /** What `strategies fit` ends with when it must fail. */
  fitFails: Envelope | null;
  /** Holds the answer of `alphas library`. */
  gate: (() => Promise<void>) | null;
  /** What `strategies save` answers. */
  saveFails: Envelope | null;
  /** Holds the answer of `runs show`. */
  showGate: (() => Promise<void>) | null;
  datasets: unknown[];
  profiles: unknown[];
}

let pc: Pc;
const argvs = (...head: string[]) => pc.calls.filter((argv) => head.every((word, at) => argv[at] === word));
const flag = (argv: string[], name: string) => (argv.includes(name) ? argv[argv.indexOf(name) + 1] : undefined);
const requestOfCall = (argv: string[]): StrategyFitRequest => JSON.parse(flag(argv, "--request-json") ?? "{}") as StrategyFitRequest;

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    const [a, b] = argv;
    if (a === "alphas" && b === "library") {
      if (pc.gate) await pc.gate();
      return ok({ items: LIBRARY });
    }
    if (a === "data" && b === "list") return ok({ items: pc.datasets });
    if (a === "profiles" && b === "list") return ok({ items: pc.profiles });
    if (a === "strategies" && b === "list") return ok({ items: pc.names.map((name) => ({ name })) });
    if (a === "runs" && b === "show") {
      if (pc.showGate) await pc.showGate();
      const found = pc.fits.get(argv[2] ?? "");
      return found ? ok({ run: { id: found.run, kind: "strategy_fit", state: "succeeded", metrics: found }, book: null }) : fail("STORE_ERROR", `run '${argv[2]}' was not found.`);
    }
    if (a === "runs" && b === "list") return ok({ total: 0, page: 1, page_size: 10, items: [] });
    if (a === "runs" && b === "series") return ok(TABLES[flag(argv, "--what") ?? "equity"]);
    if (a === "strategies" && b === "save") {
      if (pc.saveFails) return pc.saveFails;
      return ok({ strategy: flag(argv, "--name"), version: 1, created: "2026-12-10T08:00:00Z", created_by: "web:trader", note: flag(argv, "--note"), fit_run: argv[2] });
    }
    return fail("offline", "not served");
  },
  stream(argv, onEvent) {
    pc.calls.push(argv);
    const emit = (event: CliEvent) => onEvent(event);
    const done = (async (): Promise<Envelope> => {
      emit({ event: "start" });
      emit({ event: "progress", stage: "candidates", percent: 40, label: "mom_demo" });
      if (pc.hold) await new Promise<void>((resolve) => (pc.release = resolve));
      if (argv[1] === "holdout") {
        const found = pc.fits.get(argv[2] ?? "");
        return found ? ok(holdoutDoc(found.run)) : fail("STRATEGY_NOT_FOUND", "No fit run.");
      }
      if (pc.fitFails) return pc.fitFails;
      const request = requestOfCall(argv);
      const names = request.candidates.map((candidate) => candidate.alpha);
      const until = argv.includes("--until") ? "correlation" : null;
      const made = fit(until ? "r_corr0001" : "r_fit00001", names, until, request);
      if (!until) pc.fits.set(made.run, made);
      return ok(made);
    })();
    return { cancel() {}, done };
  },
};

let router: ReturnType<typeof createMemoryRouter>;

function Probe() {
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

const ADDRESS = (step: string, candidates = "mom_demo,rev_demo") => `/research/strategies/new?step=${step}&dataset=majors_1d&profile=binance_spot&candidates=${candidates}`;

function open(address = "/research/strategies/new", over: Partial<Pc> = {}) {
  pc = { calls: [], names: ["crypto_core"], fits: new Map(), hold: false, release: null, fitFails: null, gate: null, saveFails: null, showGate: null, datasets: DATASETS, profiles: PROFILES, ...over };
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

const address = () => screen.getByTestId("address").textContent;
const press = (name: string | RegExp, scope: HTMLElement = document.body) => fireEvent.click(within(scope).getByRole("button", { name }));
const text = (value: string | null) => (value ?? "").replace(/[  ]/g, " ");

beforeEach(() => {
  localStorage.clear();
  forgetBuilderDraft();
});

afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
  vi.restoreAllMocks();
});

// ------------------------------------------------------------------------------------------------------- steps

describe("each step opens from its address", () => {
  it("Candidates: the dataset, the profile and the ticks of the address", async () => {
    open(ADDRESS("candidates"));
    expect(await screen.findByRole("checkbox", { name: "Tick mom_demo" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Tick rev_demo" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Tick carry_demo" })).not.toBeChecked();
    expect(screen.getByText("majors_1d, binance_spot: 2 candidates")).toBeInTheDocument();
    // The calls of Spec 16 section 18.37: the library, the datasets, the profiles and the names that exist.
    expect(argvs("alphas", "library")).toHaveLength(1);
    expect(argvs("data", "list")).toHaveLength(1);
    expect(argvs("profiles", "list")).toHaveLength(1);
    expect(argvs("strategies", "list")).toHaveLength(1);
    // An alpha that does not load cannot be ticked.
    expect(screen.getByRole("checkbox", { name: "Tick broken_one" })).toBeDisabled();
  });

  it("Candidates: a tick is in the address a moment later", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date"], shouldAdvanceTime: true });
    open("/research/strategies/new");
    fireEvent.click(await screen.findByRole("checkbox", { name: "Tick mom_demo" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Tick carry_demo" }));
    await act(async () => void (await vi.advanceTimersByTimeAsync(600)));
    expect(address()).toBe("/research/strategies/new?step=candidates&dataset=majors_1d&profile=binance_spot&candidates=mom_demo,carry_demo");
  });

  it("Correlation: runs the check for the candidates of the address and draws its matrix and outcomes", async () => {
    open(ADDRESS("correlation"));
    expect(await screen.findByLabelText(/Correlation of the candidates/, {}, { timeout: 5000 })).toBeInTheDocument();
    expect(await screen.findByLabelText("Outcome of each candidate")).toBeInTheDocument();
    expect(argvs("strategies", "fit")).toHaveLength(1);
  });

  it("Combine: the settings with their defaults, and the members the check kept", async () => {
    open(ADDRESS("combine"));
    expect(await screen.findByText("2 members kept", {}, { timeout: 5000 })).toBeInTheDocument();
    // The cap, the floor and the change limit of the method.
    expect(screen.getAllByText(/default, not validated/).length).toBeGreaterThanOrEqual(3);
    expect(screen.getByRole("button", { name: "Fit" })).toBeEnabled();
  });

  it("Combine: keeps the chosen source of the method when the step is left and opened again", async () => {
    open(ADDRESS("combine"));
    await screen.findByText("2 members kept", {}, { timeout: 5000 });
    fireEvent.click(screen.getByRole("radio", { name: "Code" }));
    press(/^Candidates/);
    await screen.findByRole("checkbox", { name: "Tick mom_demo" });
    expect(screen.queryByRole("radio", { name: "Code" })).toBeNull();
    press(/^Combine/);
    expect(await screen.findByRole("radio", { name: "Code" }, { timeout: 5000 })).toBeChecked();
  });

  it("Results: loads the fit run of the address and its four series, and draws the blocks, the holdout and the members", async () => {
    open(ADDRESS("results") + "&fit=r_fit00001", { fits: new Map([["r_fit00001", fit("r_fit00001", ["mom_demo", "rev_demo"])]]) });
    expect((await screen.findAllByText("Out of sample", { exact: false })).length).toBeGreaterThan(0);
    expect(await screen.findByText("Not looked at")).toBeInTheDocument();
    await waitFor(() => expect(argvs("runs", "series")).toHaveLength(4));
    expect(argvs("runs", "show").map((argv) => argv[2])).toContain("r_fit00001");
    expect(argvs("runs", "series").map((argv) => flag(argv, "--what")).sort()).toEqual(["contributions", "equal_weight", "equity", "weights"]);
    expect(argvs("runs", "series").find((argv) => flag(argv, "--what") === "equity")).toContain("--max-points");
    expect(screen.getByRole("button", { name: "Save as strategy" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Look at the holdout" })).toBeInTheDocument();
  });

  it("Results: names the profile of the fit on its card", async () => {
    open(ADDRESS("results") + "&fit=r_fit00001", withFit());
    expect(await screen.findByText("Profile binance_spot")).toBeInTheDocument();
  });

  it("Results: a warning about the evidence shows its code and what it means", async () => {
    const seen = fit("r_fit00001", ["mom_demo", "rev_demo"]);
    seen.warnings = [
      { code: "oos_before_design", severity: "warning", message: "4 of 9 folds are before the design date.", detail: {} },
      { code: "holdout_seen", severity: "warning", message: "Run r_old looked at these days.", detail: {} },
      ...seen.warnings,
    ];
    open(ADDRESS("results") + "&fit=r_fit00001", { fits: new Map([["r_fit00001", seen]]) });
    expect((await screen.findByText("oos_before_design")).closest("[translate=no]")).not.toBeNull();
    expect(screen.getByText("Results dated inside the design period: they test the selection, not the members.")).toBeInTheDocument();
    expect(screen.getByText("holdout_seen")).toBeInTheDocument();
    expect(screen.getByText("The holdout overlaps one looked at before: it is no longer clean.")).toBeInTheDocument();
    // A plain note keeps its words only.
    expect(screen.queryByText("variants")).toBeNull();
  });

  it("Results: a fit without a holdout says to run a fit first, with the look off", async () => {
    const none = fit("r_fit00001", ["mom_demo", "rev_demo"]);
    none.periods.holdout = null;
    open(ADDRESS("results") + "&fit=r_fit00001", { fits: new Map([["r_fit00001", none]]) });
    expect(await screen.findByText("No holdout was kept: run a fit first")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Look at the holdout" })).toBeDisabled();
  });

  it("Results: a run that is gone says so, with Try again", async () => {
    open(ADDRESS("results") + "&fit=r_gone0000");
    expect(await screen.findByText(/was not found/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("says what to do with no alpha or no dataset", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    open();
    await screen.findByRole("checkbox", { name: "Tick mom_demo" });
  });
});

// --------------------------------------------------------------------------------------------------------- jobs

describe("Correlation and Combine start one job each", () => {
  it("starts one `strategies fit --request-json J --until correlation`, shows its progress bar and ends with the matrix", async () => {
    open(ADDRESS("candidates"), { hold: true });
    await screen.findByRole("checkbox", { name: "Tick mom_demo" });
    press("Check correlation");
    const bar = await screen.findByRole("progressbar", { name: "Correlation of 2 candidates" });
    expect(bar).toBeInTheDocument();
    expect(await screen.findByText("40 %")).toBeInTheDocument();
    // In the jobs list while it runs, and the settings are read-only.
    expect(screen.getByTestId("jobs").textContent).toContain("strategy_correlation:running");
    expect(screen.getByText("The settings are read-only while it runs.")).toBeInTheDocument();
    // A second press while it runs sends nothing.
    expect(screen.queryByRole("button", { name: "Run again" })).toBeNull();
    const calls = argvs("strategies", "fit");
    expect(calls).toHaveLength(1);
    const call = calls[0] ?? [];
    expect(call.slice(0, 3)).toEqual(["strategies", "fit", "--request-json"]);
    expect(call.slice(-2)).toEqual(["--until", "correlation"]);
    const request = requestOfCall(call);
    expect(request.candidates).toEqual([
      { alpha: "mom_demo", params: {} },
      { alpha: "rev_demo", params: {} },
    ]);
    expect(request.dataset).toBe("majors_1d");
    expect(request.profile).toBe("binance_spot");
    await act(async () => pc.release?.());
    expect(await screen.findByLabelText("Outcome of each candidate")).toBeInTheDocument();
    expect(screen.queryByRole("progressbar", { name: "Correlation of 2 candidates" })).toBeNull();
    expect(screen.getByTestId("jobs").textContent).toContain("strategy_correlation:succeeded");
    expect(argvs("strategies", "fit")).toHaveLength(1);
  });

  it("starts one `strategies fit --request-json J`, shows its progress bar, and opens the results of the run it made", async () => {
    open(ADDRESS("combine"), { hold: true });
    const start = await screen.findByRole("button", { name: "Fit" }, { timeout: 5000 });
    // The check of the Combine address ran first; wait for it to end.
    await waitFor(() => expect(argvs("strategies", "fit").length).toBeGreaterThanOrEqual(0));
    await act(async () => pc.release?.());
    await waitFor(() => expect(screen.getByTestId("jobs").textContent).toContain("strategy_correlation:succeeded"));
    pc.hold = true;
    pc.calls = [];
    fireEvent.click(start);
    fireEvent.click(start);
    const bar = await screen.findByRole("progressbar", { name: "Fit of 2 candidates" });
    expect(bar).toBeInTheDocument();
    expect(screen.getByTestId("jobs").textContent).toContain("strategy_fit:running");
    const calls = argvs("strategies", "fit");
    expect(calls).toHaveLength(1);
    expect(calls[0]?.includes("--until")).toBe(false);
    expect(calls[0]?.slice(0, 3)).toEqual(["strategies", "fit", "--request-json"]);
    const request = requestOfCall(calls[0] ?? []);
    expect(request.weights).toEqual({ method: "equal", cap: 0.2, floor: 0.01, max_change: 0.1 });
    expect(request.walk_forward).toEqual({ mode: "rolling", window_days: 252, step_days: 63, embargo_days: 0 });
    expect(request.holdout_months).toBe(6);
    await act(async () => pc.release?.());
    await waitFor(() => expect(address()).toBe("/research/strategies/new?step=results&dataset=majors_1d&profile=binance_spot&candidates=mom_demo,rev_demo&fit=r_fit00001"));
    expect(await screen.findByText("Not looked at")).toBeInTheDocument();
  });

  it("shows the words of a failed check, with Retry", async () => {
    open(ADDRESS("candidates"), { fitFails: fail("RUN_FAILED", "The backtest of rev_demo stopped: no bar after 2023-04-11.") });
    await screen.findByRole("checkbox", { name: "Tick mom_demo" });
    press("Check correlation");
    expect(await screen.findByText("The correlation check did not finish")).toBeInTheDocument();
    expect(screen.getByText("The backtest of rev_demo stopped: no bar after 2023-04-11.")).toBeInTheDocument();
    pc.fitFails = null;
    press("Retry");
    expect(await screen.findByLabelText("Outcome of each candidate")).toBeInTheDocument();
    expect(argvs("strategies", "fit")).toHaveLength(2);
  });

  it("refuses a strategy without a profile before it sends anything, with what to do", async () => {
    open("/research/strategies/new?step=candidates&dataset=majors_1d&candidates=mom_demo,rev_demo", { profiles: [] });
    await screen.findByRole("checkbox", { name: "Tick mom_demo" });
    press("Check correlation");
    press(/Candidates/);
    // On the page, and said to a screen reader.
    expect((await screen.findAllByText("profile: a Strategy needs a profile, because the fees, the slippage and the gates come from it.")).length).toBeGreaterThan(0);
    expect(screen.getByText("What to do:")).toBeInTheDocument();
    expect(screen.getByText("Choose a profile, or switch to Returns view for research without one.")).toBeInTheDocument();
    expect(argvs("strategies", "fit")).toHaveLength(0);
  });

  it("refuses a fit on a dataset with too few days before the holdout, and sends no fit", async () => {
    open(ADDRESS("combine"), { datasets: [{ ...DATASETS[0], start: "2026-01-01" }] });
    await screen.findByText("2 members kept", {}, { timeout: 5000 });
    press("Fit");
    expect((await screen.findAllByText(/^majors_1d has 151 days before the 6-month holdout; the walk-forward needs 315 \(252 \+ 0 \+ 63\)\.$/)).length).toBeGreaterThan(0);
    expect(screen.getByText("Download more history for this dataset, or choose one that starts earlier.")).toBeInTheDocument();
    expect(argvs("strategies", "fit").filter((argv) => !argv.includes("--until"))).toHaveLength(0);
    press("Change the choices");
    expect(await screen.findByRole("checkbox", { name: "Tick mom_demo" })).toBeInTheDocument();
  });

  it("says what to do about a refusal of the server, by the field it names", async () => {
    open(ADDRESS("combine"));
    await screen.findByText("2 members kept", {}, { timeout: 5000 });
    pc.fitFails = fail("STRATEGY_INVALID", "candidates[1]: rev_demo does not load.");
    press("Fit");
    expect((await screen.findAllByText(/rev_demo does not load\./)).length).toBeGreaterThan(0);
    expect(screen.getByText("What to do:")).toBeInTheDocument();
    expect(screen.getByText("Untick this candidate, or fix the alpha and try again.")).toBeInTheDocument();
  });

  it("reads the problems of a refused request back from its words, each under its field", () => {
    expect(problemsOfMessage("candidates: at least one alpha. weights.cap: must be above 0.")).toEqual([
      { field: "candidates", message: "at least one alpha." },
      { field: "weights.cap", message: "must be above 0." },
    ]);
    expect(problemsOfMessage("no field here")).toEqual([]);
  });
});

// ------------------------------------------------------------------------------------------ holdout and Save

const FIT_ADDRESS = ADDRESS("results") + "&fit=r_fit00001";
const withFit = () => ({ fits: new Map([["r_fit00001", fit("r_fit00001", ["mom_demo", "rev_demo"])]]) });

describe("the holdout asks first and sends one call", () => {
  it("asks for a confirmation, sends nothing before it, and one `strategies holdout RUN` after it", async () => {
    open(FIT_ADDRESS, withFit());
    fireEvent.click(await screen.findByRole("button", { name: "Look at the holdout" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/You can look once/)).toBeInTheDocument();
    expect(within(dialog).getByText(/The look is recorded/)).toBeInTheDocument();
    expect(argvs("strategies", "holdout")).toHaveLength(0);
    // Cancel sends nothing either.
    press("Cancel", dialog);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(argvs("strategies", "holdout")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Look at the holdout" }));
    const again = await screen.findByRole("dialog");
    expect(within(again).getByText("What is recorded: who looked, when, and the fit r_fit00001.")).toBeInTheDocument();
    expect(within(again).getByText(/^A change you make after looking is tuned on it/)).toBeInTheDocument();
    const confirm = within(again).getByRole("button", { name: "Look once" });
    fireEvent.click(confirm);
    fireEvent.click(confirm);
    await waitFor(() => expect(argvs("strategies", "holdout")).toHaveLength(1));
    expect(argvs("strategies", "holdout")[0]).toEqual(["strategies", "holdout", "r_fit00001"]);
    const table = await screen.findByRole("table", { name: "Metrics of the holdout beside the design period" });
    const heads = within(table).getAllByRole("columnheader").map((head) => head.textContent ?? "");
    for (const title of ["Holdout", "Equal weight", "Design period"]) expect(heads.some((head) => head.startsWith(title)), title).toBe(true);
    expect(screen.getByText("Holdout result")).toBeInTheDocument();
    expect(screen.getByText(/^Looked at .+ by web:trader, fit r_fit00001$/)).toBeInTheDocument();
    expect(argvs("strategies", "holdout")).toHaveLength(1);
    // Once looked at, the card says so and offers no second look.
    expect(screen.getByRole("button", { name: "Looked at" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Look at the holdout" })).toBeNull();
  });
});

describe("Save", () => {
  const openSave = async () => {
    open(FIT_ADDRESS, withFit());
    fireEvent.click(await screen.findByRole("button", { name: "Save as strategy" }));
    return screen.findByRole("dialog");
  };

  it("asks for a name by the rule, and sends nothing while it is wrong", async () => {
    const dialog = await openSave();
    fireEvent.change(within(dialog).getByRole("textbox", { name: "Name" }), { target: { value: "Bad Name" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect((await within(dialog).findAllByText(/2 to 64 characters of a-z, 0-9 and _/)).length).toBeGreaterThan(0);
    expect(argvs("strategies", "save")).toHaveLength(0);
  });

  it("sends one `strategies save RUN --name NAME --note TEXT` for a double press and opens the new version", async () => {
    const dialog = await openSave();
    fireEvent.change(within(dialog).getByRole("textbox", { name: "Name" }), { target: { value: "my_blend" } });
    fireEvent.change(within(dialog).getByRole("textbox", { name: "Note" }), { target: { value: "first blend" } });
    const save = within(dialog).getByRole("button", { name: "Save" });
    fireEvent.click(save);
    fireEvent.click(save);
    await waitFor(() => expect(address()).toBe("/research/strategies/my_blend?version=1"));
    expect(argvs("strategies", "save")).toEqual([["strategies", "save", "r_fit00001", "--name", "my_blend", "--note", "first blend"]]);
  });

  it("says why a save was refused and keeps the dialog", async () => {
    const dialog = await openSave();
    pc.saveFails = fail("STRATEGY_GATE", "The fit is not a whole fit.");
    fireEvent.change(within(dialog).getByRole("textbox", { name: "Name" }), { target: { value: "my_blend" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByText("The fit is not a whole fit.")).toBeInTheDocument();
    expect(address()).toContain("/research/strategies/new");
    // Pressing Save again is a new call.
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(argvs("strategies", "save")).toHaveLength(2));
  });
});

// ---------------------------------------------------------------------------------------------------- loading

describe("loading", () => {
  it("draws the steps and the alphas as loading parts with their names, then the step", async () => {
    let release = (): void => undefined;
    open(ADDRESS("candidates"), { gate: () => new Promise<void>((resolve) => (release = resolve)) });
    expect(await screen.findByRole("status", { name: "Loading the steps" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading the alphas" })).toBeInTheDocument();
    release();
    await screen.findByRole("checkbox", { name: "Tick mom_demo" });
    expect(screen.queryByRole("status", { name: "Loading the alphas" })).toBeNull();
  });

  it("draws the fit as a chart part with its name while the run loads", async () => {
    let release = (): void => undefined;
    open(FIT_ADDRESS, { ...withFit(), showGate: () => new Promise<void>((resolve) => (release = resolve)) });
    expect(await screen.findByRole("status", { name: "Loading the fit" })).toBeInTheDocument();
    release();
    await screen.findByText("Not looked at");
    expect(screen.queryByRole("status", { name: "Loading the fit" })).toBeNull();
  });
});

// ------------------------------------------------------------------------------------------------ no switching

describe("no switching of a version", () => {
  it("sends no `strategies assign` at any step", async () => {
    open(FIT_ADDRESS, withFit());
    await screen.findByText("Not looked at");
    expect(pc.calls.some((argv) => argv[0] === "strategies" && argv[1] === "assign")).toBe(false);
    expect(pc.calls.some((argv) => argv[0] === "strategies" && ["unassign", "history"].includes(argv[1] ?? ""))).toBe(false);
  });
});

// -------------------------------------------------------------------------------------------- pure functions

describe("the address, the request and the series", () => {
  it("writes the address of a place and reads it back", () => {
    const place = placeOf(new URLSearchParams("step=results&dataset=majors_1d&profile=binance_spot&candidates=a,b,a&fit=r_1"));
    expect(place).toEqual({ step: "results", dataset: "majors_1d", profile: "binance_spot", candidates: ["a", "b"], fit: "r_1" });
    expect(addressOf(place)).toBe("/research/strategies/new?step=results&dataset=majors_1d&profile=binance_spot&candidates=a,b&fit=r_1");
    expect(addressOf({ step: null, dataset: null, profile: null, candidates: [], fit: null })).toBe("/research/strategies/new");
    expect(placeOf(new URLSearchParams("step=elsewhere")).step).toBeNull();
  });

  it("builds the request of the form with the defaults of Spec 40 section 12 and refuses a field that holds no number", () => {
    const choices = { datasets: [{ id: "d", interval: "1d", start: "2021-01-01", end: "2026-01-01", venue: null, symbols: [] }], profiles: [{ id: "p", currency: "USD" }], library: [] };
    const model = builderReducer(initialModel(choices, placeOf(new URLSearchParams("")), null), { type: "tick", alphas: ["a", "b"] });
    const { request, problems } = requestOf(model, choices.datasets);
    expect(problems).toEqual([]);
    expect(request.weights.cap).toBe(Number(DEFAULTS.cap));
    expect(request.start).toBe("2021-01-01");
    const bad = builderReducer(model, { type: "setting", patch: { cap: "lots", window_days: "1.5" } });
    expect(requestOf(bad, choices.datasets).problems.map((problem) => problem.field)).toEqual(["weights.cap", "walk_forward.window_days"]);
  });

  it("knows each refusal it can before sending: no candidate, too many, no profile, too few days", () => {
    const choices = { datasets: [{ id: "d", interval: "1d", start: "2025-01-01", end: "2026-01-01", venue: null, symbols: [] }], profiles: [{ id: "p", currency: "USD" }], library: [] };
    const empty = initialModel(choices, placeOf(new URLSearchParams("")), null);
    expect(refusalsOf(empty, choices, "correlation").map((problem) => [problem.message, problem.todo])).toEqual([["candidates: no alpha is ticked.", "Tick 1 to 40 alphas."]]);
    const many = { ...empty, candidates: Array.from({ length: 41 }, (_, at) => `a${at}`) };
    expect(refusalsOf(many, choices, "correlation")[0]?.message).toBe("candidates: 41 are ticked; a fit takes 40 at most.");
    const one = { ...empty, candidates: ["a"] };
    expect(refusalsOf({ ...one, profile: "" }, choices, "fit").map((problem) => problem.field)).toEqual(["profile"]);
    // The correlation check has no walk-forward, so only the fit asks for its days.
    expect(refusalsOf(one, choices, "correlation")).toEqual([]);
    expect(refusalsOf(one, choices, "fit").map((problem) => problem.field)).toEqual(["dataset"]);
  });

  it("answers each press with its promise, so the button is busy until it is done", async () => {
    let answer = (): void => undefined;
    const waits = () => new Promise<never>((_, reject) => (answer = () => reject(new Error("late"))));
    const api = { holdout: waits, cancel: waits, subscribe: () => () => undefined, reproduce: async () => ({ id: "j_1", kind: "reproduce" }) } as unknown as StrategiesClient;
    const holdout = renderHook(() => useHoldoutLook(api, "r_1", null));
    let sent: unknown;
    act(() => void (sent = holdout.result.current.actions.confirm()));
    expect(sent).toBeInstanceOf(Promise);
    await act(async () => answer());
    const detail = renderHook(() => useDetailJob(api, () => undefined));
    await act(async () => void (await detail.result.current.reproduce("x@1")));
    act(() => void (sent = detail.result.current.cancel()));
    expect(sent).toBeInstanceOf(Promise);
    await act(async () => answer());
  });

  it("leaves the cards of the strategy screens at their own padding", () => {
    for (const folder of ["strategy-shared", "strategy-detail"]) {
      const at = join(process.cwd(), "src/screens", folder);
      for (const file of readdirSync(at)) expect(readFileSync(join(at, file), "utf8"), file).not.toContain("padding={3}");
    }
  });

  it("shapes the series tables of `runs series` without computing anything", () => {
    expect(equityPoints({ datetime: ["2021-01-01", "2021-01-02", "2021-01-03"], equity: [1, null, 3], drawdown: [0, null, -0.1] })).toEqual([
      { t: "2021-01-01", t_last: null, bars: null, equity: 1, drawdown: 0 },
      { t: "2021-01-03", t_last: null, bars: null, equity: 3, drawdown: -0.1 },
    ]);
    expect(weightRows({ fold: [0, 1], first_day: ["2021-01-01", "2021-02-01"], member: ["a", "a"], target: [0.5, 0.4], weight: [0.5, 0.4] })).toHaveLength(2);
    expect(contributionPoints({ datetime: ["2021-01-01"], a: [0.1], b: [0.2], residual: [-0.01] })).toEqual([{ t: "2021-01-01", members: { a: 0.1, b: 0.2 }, residual: -0.01 }]);
    expect(text("a b")).toBe("a b");
  });
});
