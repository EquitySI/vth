import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useJobs } from "../src/api/jobs";
import { type CliEvent, type Envelope, type Transport, setTransport } from "../src/api/transport";
import type { MetricsBlock, StrategyDiff, StrategyFit, StrategyFitRequest, StrategyHoldout, StrategyShow, StrategyVersion } from "../src/design/contract/strategies";
import { I18nBridge } from "../src/i18n";
import { I18nProvider, LOCALE_KEY } from "../src/lib/i18n";
import { strategiesRoutes } from "../src/routes/strategies";
import { detailAddress, detailPlaceOf } from "../src/screens/strategy-detail/address";
import { comparePair, endProblem, headerLine } from "../src/screens/strategy-detail/model";

// A strategy's detail (S-41, Spec 16 section 18.38) on a fake PC: `strategies show`, the four views and Compare from the
// address, `strategies diff`, Reproduce and Refit as one job each with a progress bar, the loading parts and "Updating".
// Switching an account's version opens the dialog (tests/switch-version.test.tsx); starting paper is not here, and the page
// itself sends no `strategies assign`.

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


const NAMES = ["mom_demo", "rev_demo"];
const FIT = fit("r_fit00001", NAMES);

/** A version as `strategies show` answers it (`vt.strategies.version.v1`). */
function version(n: number, over: Partial<StrategyVersion> = {}): StrategyVersion {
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

function show(n: number, over: Partial<StrategyShow> = {}): StrategyShow {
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

const DIFF: StrategyDiff = {
  a: "crypto_core@2",
  b: "crypto_core@3",
  members: [
    { alpha: "mom_demo", a: { source_hash: "7171b01f192b2190", weight: 0.21 }, b: { source_hash: "7171b01f192b2190", weight: 0.17 } },
    { alpha: "vol_target", a: null, b: { source_hash: "9bb60185a3a3b491", weight: 0.19 } },
  ],
  changes: [{ key: "settings.weights.method", a: "inverse_vol", b: "risk_parity" }],
};

// ------------------------------------------------------------------------------------------------ the fake PC

interface Pc {
  calls: string[][];
  show: (n: number | null) => StrategyShow | null;
  /** Holds the end of a streamed command until it is released. */
  hold: boolean;
  release: (() => void) | null;
  /** Holds the answer of `strategies show`. */
  showGate: (() => Promise<void>) | null;
  /** What a streamed fit answers with. */
  reproduced: { ok: boolean; differences: string[] } | null;
}

let pc: Pc;
const argvs = (...head: string[]) => pc.calls.filter((argv) => head.every((word, at) => argv[at] === word));
const flag = (argv: string[], name: string) => (argv.includes(name) ? argv[argv.indexOf(name) + 1] : undefined);

const transport: Transport = {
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
    if (a === "runs" && b === "series") return ok(TABLES[flag(argv, "--what") ?? "equity"]);
    return fail("offline", "not served");
  },
  stream(argv, onEvent) {
    pc.calls.push(argv);
    const emit = (event: CliEvent) => onEvent(event);
    const done = (async (): Promise<Envelope> => {
      emit({ event: "start" });
      emit({ event: "progress", stage: "candidates", percent: 40, label: "mom_demo" });
      if (pc.hold) await new Promise<void>((resolve) => (pc.release = resolve));
      if (argv[1] === "reproduce") return ok({ ...fit("r_5b0e8d64", NAMES), reproduce_of: argv[2], reproduced: pc.reproduced ?? { ok: true, differences: [] } });
      if (argv[1] === "fit") return ok({ ...fit("r_refit001", NAMES), from_version: flag(argv, "--from-version") ?? null });
      return fail("offline", "not served");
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

function open(address = "/research/strategies/crypto_core", over: Partial<Pc> = {}) {
  pc = { calls: [], show: (n) => (n === null || [1, 2, 3].includes(n) ? show(n ?? 3) : null), hold: false, release: null, showGate: null, reproduced: null, ...over };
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
const header = () => screen.findByRole("heading", { name: "crypto_core@3" });

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
  vi.restoreAllMocks();
});

// ------------------------------------------------------------------------------------------------- the detail

describe("the detail of a strategy", () => {
  it("reads `strategies show` for the newest version and its fit run, and draws the results view", async () => {
    open();
    await header();
    expect(argvs("strategies", "show")).toEqual([["strategies", "show", "crypto_core"]]);
    expect(screen.getByText(headerLine(version(3)))).toBeInTheDocument();
    await waitFor(() => expect(argvs("runs", "series")).toHaveLength(4));
    expect(argvs("runs", "show").map((argv) => argv[2])).toContain("r_fit00001");
    expect((await screen.findAllByText("Out of sample", { exact: false })).length).toBeGreaterThan(0);
    expect(await screen.findByText("Not looked at")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Results/ })).toHaveAttribute("aria-selected", "true");
  });

  it("draws the newest look of the version at its holdout, read from its look run", async () => {
    const looked = show(3, { version: version(3, { looks: [{ run: "r_look0001", by: "web:trader", at: "2026-12-10T08:00:00Z" }] }) });
    open("/research/strategies/crypto_core", { show: () => looked });
    await header();
    expect(await screen.findByRole("table", { name: "Metrics of the holdout" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Look at the holdout" })).toBeNull();
    expect(argvs("runs", "show").map((argv) => argv[2])).toContain("r_look0001");
    expect(argvs("strategies", "holdout")).toHaveLength(0);
  });

  it("opens the version of the address", async () => {
    open("/research/strategies/crypto_core?version=2");
    await screen.findByRole("heading", { name: "crypto_core@2" });
    expect(argvs("strategies", "show")).toEqual([["strategies", "show", "crypto_core", "--version", "2"]]);
  });

  it("opens each of its four views from the address, and a tab changes the address", async () => {
    open("/research/strategies/crypto_core?view=members");
    await header();
    expect(await screen.findByRole("table", { name: "Members and candidates of crypto_core@3" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Members/ })).toHaveAttribute("aria-selected", "true");
    fireEvent.click(screen.getByRole("tab", { name: /Versions/ }));
    await waitFor(() => expect(address()).toBe("/research/strategies/crypto_core?view=versions"));
    expect(await screen.findByRole("table", { name: "Versions of crypto_core, newest first" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: /Runs/ }));
    await waitFor(() => expect(address()).toBe("/research/strategies/crypto_core?view=runs"));
    // The accounts and paper sessions on any version, and the stages of this one with what each still lacks.
    expect(await screen.findByRole("table", { name: "Accounts on a version of crypto_core" })).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Paper sessions of crypto_core" })).toBeInTheDocument();
    expect(screen.getByText("Still lacks: 8 more days of paper (6 of 14)")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: /Results/ }));
    await waitFor(() => expect(address()).toBe("/research/strategies/crypto_core"));
  });

  it("opens Runs from the address with the accounts, their mode and version, and the buttons that open the switch dialog", async () => {
    open("/research/strategies/crypto_core?view=runs");
    await header();
    const accounts = await screen.findByRole("table", { name: "Accounts on a version of crypto_core" });
    expect(within(accounts).getByText("binance:main")).toBeInTheDocument();
    expect(within(accounts).getByText("Live")).toBeInTheDocument();
    expect(within(accounts).getByText("@2")).toBeInTheDocument();
    expect(within(accounts).getByRole("button", { name: /Switch to @3/ })).toBeInTheDocument();
    expect(within(accounts).getByRole("button", { name: /More changes of binance:main/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Start paper/ })).toBeNull();
  });

  it("says what is missing from a runs view in Vietnamese, from web/src/i18n/vi/strategies.ts", async () => {
    localStorage.setItem(LOCALE_KEY, "vi");
    const empty = show(3, { accounts: [], paper: [], stages: [] });
    open("/research/strategies/crypto_core?view=runs", { show: () => empty });
    expect(await screen.findByText("Chưa tài khoản nào chạy phiên bản của crypto_core. Dùng Đổi cho tài khoản để gán.")).toBeInTheDocument();
    expect(screen.getByText("@3 chưa có giai đoạn nào.")).toBeInTheDocument();
  });

  it("Compare: names the other version in the address, reads `strategies diff` once, and draws the members that changed", async () => {
    open("/research/strategies/crypto_core?view=versions");
    await header();
    await screen.findByRole("table", { name: "Versions of crypto_core, newest first" });
    fireEvent.click(screen.getAllByRole("button", { name: /Compare/ })[0] as HTMLElement);
    await waitFor(() => expect(address()).toMatch(/^\/research\/strategies\/crypto_core\?view=versions&compare=\d$/));
    await waitFor(() => expect(argvs("strategies", "diff")).toHaveLength(1));
    const call = argvs("strategies", "diff")[0] ?? [];
    expect(call.slice(0, 2)).toEqual(["strategies", "diff"]);
    const other = Number(new URLSearchParams(address()?.split("?")[1]).get("compare"));
    expect(call.slice(2)).toEqual(comparePair("crypto_core", 3, other));
    expect(await screen.findByText("vol_target")).toBeInTheDocument();
    expect(screen.getByText("Added")).toBeInTheDocument();
    expect(screen.getByText("Reweighted")).toBeInTheDocument();
    press(/Close/);
    await waitFor(() => expect(address()).toBe("/research/strategies/crypto_core?view=versions"));
  });

  it("Compare: opens from `compare` in the address", async () => {
    open("/research/strategies/crypto_core?view=versions&compare=1");
    await header();
    await waitFor(() => expect(argvs("strategies", "diff")).toEqual([["strategies", "diff", "crypto_core@1", "crypto_core@3"]]));
    expect(await screen.findByText("crypto_core@1 compared with crypto_core@3")).toBeInTheDocument();
  });

  it("says Strategy not found, with a link to the list", async () => {
    open("/research/strategies/nope");
    expect(await screen.findByText("Strategy not found")).toBeInTheDocument();
    expect(screen.getByText("No strategy named 'nope'.")).toBeInTheDocument();
    press("All strategies");
    await waitFor(() => expect(address()).toBe("/research/strategies"));
  });
});

// ---------------------------------------------------------------------------------------------- the two jobs

describe("Reproduce and Refit start one job each", () => {
  it("Reproduce: one `strategies reproduce NAME@V` for a double press, with a progress bar, and the view is read again after it", async () => {
    open("/research/strategies/crypto_core", { hold: true });
    await header();
    const reproduce = screen.getByRole("button", { name: /Reproduce/ });
    fireEvent.click(reproduce);
    fireEvent.click(reproduce);
    expect(await screen.findByRole("progressbar", { name: "Reproducing crypto_core@3" })).toBeInTheDocument();
    expect(await screen.findByText("Reproducing crypto_core@3, 40 %")).toBeInTheDocument();
    expect(screen.getByTestId("jobs").textContent).toContain("strategy_reproduce:running");
    expect(argvs("strategies", "reproduce")).toEqual([["strategies", "reproduce", "crypto_core@3"]]);
    // Another press while it runs sends nothing.
    expect(screen.getByRole("button", { name: /Reproduce/ })).toBeDisabled();
    const reads = argvs("strategies", "show").length;
    await act(async () => pc.release?.());
    expect(await screen.findByText("crypto_core@3 reproduces")).toBeInTheDocument();
    expect(screen.queryByRole("progressbar", { name: "Reproducing crypto_core@3" })).toBeNull();
    await waitFor(() => expect(argvs("strategies", "show").length).toBe(reads + 1));
    expect(argvs("strategies", "reproduce")).toHaveLength(1);
  });

  it("Reproduce that fails to match lists the differences and offers Refit on this engine", async () => {
    const failed = show(3, { reproduced: { run: "r_5b0e8d64", at: "2026-12-01T08:41:55Z", engine_version: "0.3.1", ok: false } });
    open("/research/strategies/crypto_core", { show: () => failed });
    expect(await screen.findByText("crypto_core@3 did not reproduce on engine 0.3.1")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Refit on this engine" })).toBeInTheDocument();
  });

  it("Refit: asks for the last day, refuses a wrong one, then starts one `strategies fit --from-version NAME@V --end DATE` and opens the builder's results", async () => {
    open("/research/strategies/crypto_core", { hold: true });
    await header();
    press(/^Refit/);
    const dialog = await screen.findByRole("dialog");
    const field = within(dialog).getByRole("textbox", { name: "Data up to" });
    expect(field).toHaveValue("2026-11-30");
    fireEvent.change(field, { target: { value: "30 Nov" } });
    press("Refit", dialog);
    expect(await within(dialog).findByText("Write the date as YYYY-MM-DD.")).toBeInTheDocument();
    expect(argvs("strategies", "fit")).toHaveLength(0);
    fireEvent.change(field, { target: { value: "2026-09-30" } });
    const go = within(dialog).getByRole("button", { name: "Refit" });
    fireEvent.click(go);
    fireEvent.click(go);
    expect(await screen.findByRole("progressbar", { name: "Refitting crypto_core@3" })).toBeInTheDocument();
    expect(argvs("strategies", "fit")).toEqual([["strategies", "fit", "--from-version", "crypto_core@3", "--end", "2026-09-30"]]);
    expect(screen.getByTestId("jobs").textContent).toContain("strategy_refit:running");
    await act(async () => pc.release?.());
    await waitFor(() => expect(address()).toBe("/research/strategies/new?step=results&fit=r_refit001"));
    expect(argvs("strategies", "fit")).toHaveLength(1);
  });

  it("Refit: checks the day against the dataset", () => {
    expect(endProblem("2026-09-30", { start: "2021-01-01", end: "2026-11-30" })).toBeNull();
    expect(endProblem("2020-01-01", { start: "2021-01-01", end: "2026-11-30" })).toBe("The data begins on 2021-01-01: pick a later day.");
    expect(endProblem("2027-01-01", { start: "2021-01-01", end: "2026-11-30" })).toBe("The data ends on 2026-11-30: pick that day or an earlier one.");
    expect(endProblem("2026-02-31", { start: "2021-01-01", end: "2026-11-30" })).toBe("Write the date as YYYY-MM-DD.");
  });
});

// ---------------------------------------------------------------------------------------------------- loading

describe("loading and updating", () => {
  it("draws a strategy as a detail, figures and a chart, with their names, on the first read", async () => {
    let release = (): void => undefined;
    open("/research/strategies/crypto_core", { showGate: () => new Promise<void>((resolve) => (release = resolve)) });
    expect(await screen.findByRole("status", { name: "Loading crypto_core" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading the results" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading the charts" })).toBeInTheDocument();
    release();
    await header();
    expect(screen.queryByRole("status", { name: "Loading crypto_core" })).toBeNull();
  });

  it("keeps the data on a second read and says Updating, then clears the mark", async () => {
    open("/research/strategies/crypto_core");
    await header();
    let release = (): void => undefined;
    pc.showGate = () => new Promise<void>((resolve) => (release = resolve));
    pc.hold = false;
    press(/Reproduce/);
    await waitFor(() => expect(screen.getByTestId("jobs").textContent).toContain("strategy_reproduce:succeeded"));
    // The job ended: the version is read again, holding the old data on the page.
    expect(await screen.findByText("Updating", {}, { timeout: 2000 })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "crypto_core@3" })).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading crypto_core" })).toBeNull();
    pc.showGate = null;
    await act(async () => release());
    await waitFor(() => expect(screen.queryByText("Updating")).toBeNull());
  });
});

// ------------------------------------------------------------------------------------------------ no switching

describe("no switching of a version", () => {
  it("sends no `strategies assign`, `unassign`, `history` or `paper start` in any view, and offers Switch an account only once `connectors accounts` is read", async () => {
    for (const view of ["results", "members", "versions", "runs"]) {
      open(`/research/strategies/crypto_core?view=${view}`);
      await header();
      await screen.findByRole("tab", { name: /Results/ });
      await act(async () => void (await new Promise((resolve) => setTimeout(resolve, 20))));
      const sent = pc.calls.map((argv) => argv.slice(0, 2).join(" "));
      expect(sent.some((call) => /^strategies (assign|unassign|history)$/.test(call))).toBe(false);
      expect(pc.calls.some((argv) => argv[0] === "strategies" && argv[1] === "assign")).toBe(false);
      expect(sent).not.toContain("paper start");
      // The fake PC does not serve `connectors accounts`: no account is offered, so the menu is off.
      expect(screen.getByRole("button", { name: /Switch an account/ })).toBeDisabled();
      cleanup();
    }
  });
});

// -------------------------------------------------------------------------------------------- pure functions

describe("the address of the detail", () => {
  it("reads version, view and compare, and writes only what differs from the newest results view", () => {
    expect(detailPlaceOf(new URLSearchParams("version=2&view=versions&compare=1"))).toEqual({ version: 2, view: "versions", compare: 1, assign: null });
    expect(detailPlaceOf(new URLSearchParams("compare=1")).view).toBe("versions");
    expect(detailPlaceOf(new URLSearchParams("view=nowhere&version=0")).view).toBe("results");
    expect(detailAddress("crypto_core")).toBe("/research/strategies/crypto_core");
    expect(detailAddress("crypto_core", { version: 2, view: "versions", compare: 1 })).toBe("/research/strategies/crypto_core?version=2&view=versions&compare=1");
    expect(detailAddress("a b", { view: "runs" })).toBe("/research/strategies/a%20b?view=runs");
    expect(comparePair("x", 3, 1)).toEqual(["x@1", "x@3"]);
  });
});
