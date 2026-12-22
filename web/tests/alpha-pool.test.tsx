import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { I18nBridge } from "../src/i18n";
import { I18nProvider } from "../src/lib/i18n";
import { alphasRoutes } from "../src/routes/alphas";
import { createPoolApi, poolViewOf } from "../src/screens/alpha-pool/client";
import { POOL_REREAD_MS } from "../src/screens/alpha-pool/AlphaPool";
import { chartMembers, extremePairs, hasGrid, leftOut } from "../src/screens/alpha-pool/poolModel";

// The Alpha pool (S-06, Spec 16 section 18.6) on a fake PC: `alphas pool` for the ticked alphas, the pool's figures in
// their own block, the correlation heat map from two members, the members and the suggestions, the empty pool and the pool
// of one member, the loading parts and "Updating" on a second read.

vi.mock("../src/components/Chart", () => ({ Chart: () => <div data-testid="chart" /> }));
vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const okPool = (data: unknown) => ({ ok: true, schema: "vt.alphas.pool.v1", data });

afterEach(() => {
  setTransport(null);
  vi.useRealTimers();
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
  /** A member whose newest backtest is another run than the fixture's. */
  runs: Record<string, string>;
}
let poolPc: PoolPc;
const poolTransport: Transport = {
  async run(argv) {
    poolPc.calls.push(argv);
    if (argv[0] === "alphas" && argv[1] === "pool") {
      if (poolPc.gate) await poolPc.gate();
      if (poolPc.fail) return poolPc.fail;
      const answer = poolOf(argv);
      return okPool({ ...answer, runs: { ...answer.runs, ...poolPc.runs }, members: answer.members.map((m) => ({ ...m, run: poolPc.runs[m.alpha] ?? m.run })) });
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
  poolPc = { calls: [], gate: null, fail: null, runs: {}, ...over };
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
const poolCalls = () => poolPc.calls.filter((argv) => argv[0] === "alphas" && argv[1] === "pool");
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
    // The words are beside the grid, in one row that does not wrap.
    const words = screen.getByText("Most against each other: mom_demo and rev_demo, -0.22.");
    const row = [...document.querySelectorAll<HTMLElement>("div")].filter((box) => box.contains(grid) && box.contains(words)).at(-1);
    expect(row?.style.flexDirection).toBe("row");
    expect(row?.style.flexWrap).toBe("nowrap");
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

  it("asks only for the pool: the weighted pool the design does not have is gone", async () => {
    openPool("/research/alphas?view=pool&pool=mom_demo,rev_demo");
    await screen.findByRole("region", { name: "Correlation of the pool" });
    expect(poolPc.calls.filter((argv) => argv.includes("--weights"))).toEqual([]);
    expect(screen.queryByText(/Inverse Vol/)).toBeNull();
  });

  it("reads the pool again by itself, and says which member has a new backtest", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    openPool("/research/alphas?view=pool&pool=mom_demo,rev_demo");
    await screen.findByRole("region", { name: "Correlation of the pool" });
    expect(screen.queryByText(/^The pool was recomputed/)).toBeNull();
    poolPc.runs = { rev_demo: "r_99999999" };
    await act(async () => vi.advanceTimersByTimeAsync(POOL_REREAD_MS + 100));
    expect(await screen.findByText("The pool was recomputed: rev_demo has a new backtest")).toBeInTheDocument();
    expect(poolCalls().length).toBeGreaterThan(1);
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

  it("opens the page of a member", async () => {
    openPool("/research/alphas?view=pool&pool=mom_demo,rev_demo");
    await screen.findByRole("region", { name: "Members of the pool" });
    fireEvent.click(screen.getByRole("button", { name: /Open alpha rev_demo/ }));
    await waitFor(() => expect(where()).toBe("/research/alphas/rev_demo"), { timeout: 4000 });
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
    poolPc = { calls: [], gate: null, fail: null, runs: {} };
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
