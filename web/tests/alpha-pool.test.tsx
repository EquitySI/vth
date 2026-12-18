import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { weightedPoolArgv } from "../src/api/commands";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { Combiner, parseWeight } from "../src/components/alphas/Combiner";
import { I18nBridge } from "../src/i18n";
import { I18nProvider, LOCALE_KEY, type Locale } from "../src/lib/i18n";
import { en } from "../src/locales/en";
import { vi as viMessages } from "../src/locales/vi";
import { alphasRoutes } from "../src/routes/alphas";
import { createPoolApi, poolViewOf } from "../src/screens/alpha-pool/client";
import { chartMembers, extremePairs, hasGrid, leftOut } from "../src/screens/alpha-pool/poolModel";

// The Alpha pool (S-06, Spec 16 section 18.6) on a fake PC: `alphas pool` for the ticked alphas, the pool's figures in
// their own block, the correlation heat map from two members, the members and the suggestions, the empty pool and the pool
// of one member, the loading parts and "Updating" on a second read. The weighted pool as built (the Combiner) keeps its cases.

vi.mock("../src/components/Chart", () => ({ Chart: () => <div data-testid="chart" /> }));
vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

// ---- the weighted pool as built

const okPool = (data: unknown) => ({ ok: true, schema: "vt.alphas.pool.v1", data });
const BASE = {
  alphas: ["alp_a", "alp_b"],
  runs: { alp_a: "r_1", alp_b: "r_2" },
  missing: [],
  matrix: [[1, 0.2], [0.2, 1]],
  counts: [[3, 3], [3, 3]],
  dates: ["2024-01-02", "2024-01-03", "2024-01-04"],
  curves: { alp_a: [0.01, 0.0, 0.02], alp_b: [0.0, 0.01, 0.01] },
  pool: { curve: [0.005, 0.005, 0.015], days: 3, sharpe: 1, annual_return: 0.1, total_return: 0.015, mdd: -0.01, start: "2024-01-02", end: "2024-01-04" },
  members: [],
  suggestions: [],
  candidates: 0,
};
const figures = { days: 3, sharpe: 1.2, annual_return: 0.2, total_return: 0.015, mdd: -0.004, start: "2024-01-02", end: "2024-01-04", vol: 0.1 };

function portfolio(method: string, weights: Record<string, number>) {
  return {
    ...BASE,
    portfolio: {
      method, weights, rule: "union", in_sample: method === "inverse-vol",
      dates: BASE.dates, equity: [0.005, 0.004, 0.015], drawdown: [0, -0.001, 0], alphas_per_day: [2, 2, 2],
      stats: { ...figures, alphas: 2, overlap_days: 3 },
      diversification: { ratio: 1.31, weighted_vol: 0.12, portfolio_vol: 0.09, days: 3, alphas: 2, reason: null },
      table: BASE.alphas.map((alpha) => ({ ...figures, alpha, weight: weights[alpha]! })),
      turnover: { value: null, reason: "not computed" }, notes: [],
    },
  };
}

let calls: string[][] = [];
let fail = false;
const transport: Transport = {
  async run(argv) {
    calls.push(argv);
    if (fail) return { ok: false, schema: "vt.error.v1", error: { code: "CONFIG_ERROR", message: "inverse-vol: the volatility of alp_b is zero" } };
    const i = argv.indexOf("--weights");
    if (i >= 0) return okPool(portfolio(argv[i + 1]!, argv[i + 1] === "equal" ? { alp_a: 0.5, alp_b: 0.5 } : { alp_a: 0.75, alp_b: 0.25 }));
    return okPool(portfolio("custom", { alp_a: 0.6, alp_b: 0.4 }));
  },
  stream() {
    return { cancel() {}, done: new Promise(() => {}) };
  },
};

function show(locale: Locale = "en", base = BASE) {
  localStorage.setItem(LOCALE_KEY, locale);
  return render(
    <I18nProvider>
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <Combiner base={base} />
      </QueryClientProvider>
    </I18nProvider>,
  );
}

beforeEach(() => {
  calls = [];
  fail = false;
  localStorage.clear();
  setTransport(transport);
});
afterEach(() => setTransport(null));

describe("weightedPoolArgv", () => {
  it("builds the argv the CLI accepts", () => {
    expect(weightedPoolArgv(["a", "b"], "equal")).toEqual(["alphas", "pool", "a", "b", "--no-suggest", "--weights", "equal"]);
    expect(weightedPoolArgv(["a", "b"], "inverse-vol")).toEqual(["alphas", "pool", "a", "b", "--no-suggest", "--weights", "inverse-vol"]);
    expect(weightedPoolArgv(["a", "b"], "custom", { a: 2, b: 0.5 })).toEqual(["alphas", "pool", "a", "b", "--no-suggest", "--weight", "a=2", "--weight", "b=0.5"]);
  });

  it("reads a weight only when it is a finite number above zero", () => {
    expect(parseWeight("2,5")).toBe(2.5);
    for (const bad of ["", "0", "-1", "abc", "Infinity", "NaN"]) expect(parseWeight(bad), bad).toBeNull();
  });
});

describe("Combiner", () => {
  it("asks for equal weights first and shows the risk table", async () => {
    show();
    expect(screen.getByText("Combining the daily returns…")).toBeInTheDocument();
    await screen.findByText("Risk: combined and each alpha on its own days");
    expect(calls[0]).toEqual(weightedPoolArgv(["alp_a", "alp_b"], "equal"));
    expect(screen.getByText("1.31")).toBeInTheDocument();
    expect((screen.getByLabelText("Weight of alp_a") as HTMLInputElement).value).toBe("50.0");
    expect(screen.queryByText(/in-sample, not out of sample/)).toBeNull();
    expect(screen.getByText(/Turnover reduction is not shown/)).toBeInTheDocument();
  });

  it("the Inverse Vol preset fills the editor and says the figures are in-sample", async () => {
    show();
    await screen.findByText("Risk: combined and each alpha on its own days");
    fireEvent.click(screen.getByRole("button", { name: "Inverse Vol" }));
    await screen.findByText(/in-sample, not out of sample/);
    expect(calls.at(-1)).toEqual(weightedPoolArgv(["alp_a", "alp_b"], "inverse-vol"));
    await waitFor(() => expect((screen.getByLabelText("Weight of alp_a") as HTMLInputElement).value).toBe("75.0"));
  });

  it("applies custom weights typed in the editor", async () => {
    show();
    await screen.findByText("Risk: combined and each alpha on its own days");
    fireEvent.change(screen.getByLabelText("Weight of alp_a"), { target: { value: "3" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply custom weights" }));
    await waitFor(() => expect(calls.at(-1)).toEqual(["alphas", "pool", "alp_a", "alp_b", "--no-suggest", "--weight", "alp_a=3", "--weight", "alp_b=50"]));
  });

  it("refuses a weight that is not above zero before asking", async () => {
    show();
    await screen.findByText("Risk: combined and each alpha on its own days");
    fireEvent.change(screen.getByLabelText("Weight of alp_b"), { target: { value: "-1" } });
    expect(screen.getByText("Every weight must be a number above zero.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Apply custom weights" })).toBeDisabled();
    expect(calls).toHaveLength(1);
  });

  it("shows the server's error", async () => {
    fail = true;
    show();
    await screen.findByText(/the volatility of alp_b is zero/);
  });

  it("needs two alphas", () => {
    show("en", { ...BASE, alphas: ["alp_a"] });
    expect(screen.getByText(/Put 2 or more alphas/)).toBeInTheDocument();
    expect(calls).toHaveLength(0);
  });

  it("speaks Vietnamese", async () => {
    show("vi");
    fireEvent.click(await screen.findByRole("button", { name: "Inverse Vol" }));
    await screen.findByText(/không phải out of sample/);
    expect(screen.getByText("Rủi ro: kết hợp và từng alpha trên các ngày của riêng nó")).toBeInTheDocument();
  });

  it("has every combiner string in both locales with the same placeholders", () => {
    const keys = Object.keys(en).filter((k) => k.startsWith("combiner.")) as (keyof typeof en)[];
    expect(keys.length).toBeGreaterThan(20);
    const names = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
    for (const key of keys) {
      expect(viMessages[key].trim(), key).not.toBe("");
      expect(names(viMessages[key]), key).toEqual(names(en[key]));
    }
  });
});

// ---- the pool of the design over `alphas pool`

const bar = (message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code: "STORE_ERROR", message } });

const member = (alpha: string, run: string, sharpe: number, total_return: number) => ({ alpha, run, sharpe, total_return, days: 63, mean_abs_corr: 0.22 });
const MOM = member("mom_demo", "r_67341871", 1.42, 0.1834);
const REV = member("rev_demo", "r_5a0b9c12", 0.88, 0.0921);
const CARRY = { alpha: "carry_demo", run: "r_77aa01bc", sharpe: 0.95, total_return: 0.071, pool_corr: 0.04, mean_abs_corr: 0.06, max_corr: 0.11 };

/** The answer of `alphas pool` for the alphas asked, as the PC gives it (`vt.alphas.pool.v1`). */
function poolOf(argv: string[]) {
  const asked = argv.slice(2).filter((word) => !word.startsWith("--"));
  const found = [MOM, REV, member("carry_demo", "r_77aa01bc", 0.95, 0.071)].filter((m) => asked.includes(m.alpha));
  const alphas = found.map((m) => m.alpha);
  return {
    alphas,
    runs: Object.fromEntries(found.map((m) => [m.alpha, m.run])),
    missing: asked.filter((name) => !alphas.includes(name) && name !== "none_demo").concat(asked.includes("none_demo") ? ["none_demo"] : []),
    matrix: alphas.map((_, i) => alphas.map((__, j) => (i === j ? 1 : -0.22))),
    counts: alphas.map(() => alphas.map(() => 63)),
    dates: ["2024-01-01", "2024-02-01", "2024-03-03"],
    curves: Object.fromEntries(found.map((m) => [m.alpha, [0, m.total_return / 2, m.total_return]])),
    pool: { curve: [0, 0.07, 0.152], days: 63, sharpe: 1.61, annual_return: 0.19, total_return: 0.152, mdd: -0.071, start: "2024-01-01", end: "2024-03-03" },
    members: found,
    suggestions: asked.includes("carry_demo") ? [] : [CARRY],
    candidates: 1,
  };
}

interface PoolPc {
  calls: string[][];
  gate: (() => Promise<void>) | null;
  fail: Envelope | null;
}
let poolPc: PoolPc;
const poolTransport: Transport = {
  async run(argv) {
    poolPc.calls.push(argv);
    if (argv[0] === "alphas" && argv[1] === "pool") {
      if (poolPc.gate && !argv.includes("--no-suggest")) await poolPc.gate();
      if (poolPc.fail) return poolPc.fail;
      if (argv.includes("--no-suggest")) return okPool(portfolio(argv[argv.indexOf("--weights") + 1] ?? "equal", { mom_demo: 0.5, rev_demo: 0.5 }));
      return okPool(poolOf(argv));
    }
    if (argv[0] === "alphas" && argv[1] === "library") return okPool({ items: [] });
    return bar("not served");
  },
  stream() {
    return { cancel() {}, done: new Promise(() => undefined) };
  },
};

let poolRouter: ReturnType<typeof createMemoryRouter>;
function Where() {
  const here = useLocation();
  return (
    <>
      <output data-testid="where">{here.pathname + here.search}</output>
      <Outlet />
    </>
  );
}
function openPool(address: string, over: Partial<PoolPc> = {}) {
  poolPc = { calls: [], gate: null, fail: null, ...over };
  setTransport(poolTransport);
  const list = alphasRoutes.filter((route) => route.path === "/research/alphas");
  poolRouter = createMemoryRouter([{ element: <Where />, children: [...list, { path: "*", element: <p>another page</p> }] }], { initialEntries: [address] });
  return render(
    <I18nProvider>
      <I18nBridge>
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <RouterProvider router={poolRouter} />
        </QueryClientProvider>
      </I18nBridge>
    </I18nProvider>,
  );
}
const where = () => screen.getByTestId("where").textContent;
const poolCalls = () => poolPc.calls.filter((argv) => argv[0] === "alphas" && argv[1] === "pool" && !argv.includes("--no-suggest"));
const heat = () => screen.queryByRole("region", { name: "Correlation of the pool" });

describe("the pool of the ticked alphas", () => {
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  it("asks `alphas pool` for the alphas of the address and shows the pool in its own block, with its own names", async () => {
    openPool("/research/alphas?view=pool&pool=mom_demo,rev_demo");
    expect(await screen.findByText("Pool Sharpe (252-day year)")).toBeInTheDocument();
    expect(poolCalls()[0]).toEqual(["alphas", "pool", "mom_demo", "rev_demo"]);
    expect(screen.getByText("Pool return")).toBeInTheDocument();
    expect(screen.getAllByText(/^\+15\.20\s%$/).length).toBeGreaterThan(0);
    expect(screen.getByText("1.61")).toBeInTheDocument();
    expect(screen.getByText("2 alphas, equal weights, 2024-01-01 to 2024-03-03")).toBeInTheDocument();
  });

  it("draws the heat map of the correlations, the members and the suggestions from two members", async () => {
    openPool("/research/alphas?view=pool&pool=mom_demo,rev_demo");
    const grid = await screen.findByRole("region", { name: "Correlation of the pool" });
    expect(within(grid).getAllByText("-0.22").length).toBeGreaterThan(0);
    expect(screen.getByText("Most against each other: mom_demo and rev_demo, -0.22.")).toBeInTheDocument();
    const members = screen.getByRole("region", { name: "Members of the pool" });
    expect(within(members).getByText("mom_demo")).toBeInTheDocument();
    expect(within(members).getByText("rev_demo")).toBeInTheDocument();
    const suggestions = screen.getByRole("region", { name: "Suggested alphas" });
    expect(within(suggestions).getByText("carry_demo")).toBeInTheDocument();
  });

  it("shows the figures of one member and no heat map", async () => {
    openPool("/research/alphas?view=pool&pool=mom_demo");
    expect(await screen.findByText("Pool Sharpe (252-day year)")).toBeInTheDocument();
    expect(screen.getByText("One alpha is in the pool")).toBeInTheDocument();
    expect(heat()).toBeNull();
    expect(within(screen.getByRole("region", { name: "Members of the pool" })).getByText("mom_demo")).toBeInTheDocument();
    // The weighted pool needs two.
    expect(screen.queryByTestId("combiner")).toBeNull();
  });

  it("says the pool is empty, with a way to the library, and asks for nothing", async () => {
    openPool("/research/alphas?view=pool");
    expect(await screen.findByText("The pool is empty")).toBeInTheDocument();
    expect(screen.getByText("Tick alphas in the Library to add them.")).toBeInTheDocument();
    expect(poolCalls()).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Go to the Library" }));
    await waitFor(() => expect(where()).toBe("/research/alphas"), { timeout: 4000 });
    expect(screen.queryByText("The pool is empty")).toBeNull();
  });

  it("names a ticked alpha with no backtest and leaves it out", async () => {
    openPool("/research/alphas?view=pool&pool=mom_demo,none_demo");
    expect(await screen.findByText("1 ticked alpha has no backtest and is left out")).toBeInTheDocument();
    expect(screen.getByText("none_demo")).toBeInTheDocument();
  });

  it("shows the weighted pool under the heat map for two members, over the same names", async () => {
    openPool("/research/alphas?view=pool&pool=mom_demo,rev_demo");
    const combiner = await screen.findByTestId("combiner");
    await within(combiner).findByText("Risk: combined and each alpha on its own days");
    expect(poolPc.calls).toContainEqual(weightedPoolArgv(["mom_demo", "rev_demo"], "equal"));
  });

  it("adds a suggestion to the pool: the address gains it and the pool is read again with the old one on the page", async () => {
    openPool("/research/alphas?view=pool&pool=mom_demo,rev_demo");
    await screen.findByRole("region", { name: "Suggested alphas" });
    let release = (): void => undefined;
    poolPc.gate = () => new Promise<void>((resolve) => (release = resolve));
    fireEvent.click(screen.getByRole("button", { name: "Add carry_demo to the pool" }));
    await waitFor(() => expect(where()).toBe("/research/alphas?view=pool&pool=mom_demo,rev_demo,carry_demo"), { timeout: 4000 });
    // A second read keeps the figures and says Updating.
    expect(await screen.findByText("Updating", {}, { timeout: 2000 })).toBeInTheDocument();
    expect(screen.getByText("Pool Sharpe (252-day year)")).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading the pool" })).toBeNull();
    poolPc.gate = null;
    await act(async () => release());
    await waitFor(() => expect(screen.queryByText("Updating")).toBeNull());
    await waitFor(() => expect(poolCalls().at(-1)).toEqual(["alphas", "pool", "mom_demo", "rev_demo", "carry_demo"]));
    expect(await screen.findByText("3 alphas, equal weights, 2024-01-01 to 2024-03-03")).toBeInTheDocument();
  });

  it("takes a member out of the pool", async () => {
    openPool("/research/alphas?view=pool&pool=mom_demo,rev_demo");
    await screen.findByRole("region", { name: "Members of the pool" });
    fireEvent.click(screen.getByRole("button", { name: "Remove rev_demo from the pool" }));
    await waitFor(() => expect(where()).toBe("/research/alphas?view=pool&pool=mom_demo"), { timeout: 4000 });
    await waitFor(() => expect(heat()).toBeNull());
  });

  it("opens a member as the detail over the pool", async () => {
    openPool("/research/alphas?view=pool&pool=mom_demo,rev_demo");
    await screen.findByRole("region", { name: "Members of the pool" });
    fireEvent.click(screen.getByRole("button", { name: /Open alpha rev_demo/ }));
    await waitFor(() => expect(where()).toBe("/research/alphas?view=pool&pool=mom_demo,rev_demo&open=rev_demo"), { timeout: 4000 });
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("draws the figures, the chart and the members as loading parts with their names on the first read", async () => {
    let release = (): void => undefined;
    openPool("/research/alphas?view=pool&pool=mom_demo,rev_demo", { gate: () => new Promise<void>((resolve) => (release = resolve)) });
    expect(await screen.findByRole("status", { name: "Loading the pool" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading the curves" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading the members" })).toBeInTheDocument();
    release();
    await screen.findByText("Pool Sharpe (252-day year)");
    expect(screen.queryByRole("status", { name: "Loading the pool" })).toBeNull();
  });

  it("says so, with Try again, when the pool does not load", async () => {
    openPool("/research/alphas?view=pool&pool=mom_demo,rev_demo", { fail: bar("the PC says no") });
    expect(await screen.findByText("The pool did not load")).toBeInTheDocument();
    expect(screen.getByText("the PC says no")).toBeInTheDocument();
    poolPc.fail = null;
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Pool Sharpe (252-day year)")).toBeInTheDocument();
  });
});

describe("the adapter and the pool model", () => {
  it("shapes the answer of `alphas pool` into the design's view and drops what the screen does not show", () => {
    const view = poolViewOf(poolOf(["alphas", "pool", "mom_demo", "rev_demo"]));
    expect(Object.keys(view).sort()).toEqual(["alphas", "curves", "dates", "matrix", "members", "pool", "suggestions"]);
    expect(view.alphas).toEqual(["mom_demo", "rev_demo"]);
    expect(view.pool.sharpe).toBe(1.61);
  });

  it("asks for no pool of no alphas, and answers an empty view", async () => {
    setTransport(poolTransport);
    poolPc = { calls: [], gate: null, fail: null };
    const view = await createPoolApi().pool([]);
    expect(view.alphas).toEqual([]);
    expect(view.members).toEqual([]);
    expect(poolPc.calls).toEqual([]);
  });

  it("finds the members the pool left out, the chart's members and the extreme pairs", () => {
    const view = poolViewOf(poolOf(["alphas", "pool", "mom_demo", "rev_demo"]));
    expect(leftOut(["mom_demo", "x_demo"], view)).toEqual(["x_demo"]);
    expect(chartMembers(view)).toEqual(["mom_demo", "rev_demo"]);
    expect(hasGrid(view)).toBe(true);
    expect(extremePairs(view).against).toEqual({ a: "mom_demo", b: "rev_demo", value: -0.22 });
    expect(extremePairs(view).together).toBeNull();
  });
});
