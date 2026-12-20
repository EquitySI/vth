import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import type { MetricsBlock, StrategiesView, StrategyRow } from "../src/design/contract/strategies";
import { I18nBridge } from "../src/i18n";
import { I18nProvider, LOCALE_KEY } from "../src/lib/i18n";
import { strategiesRoutes } from "../src/routes/strategies";
import { changedRows, listAddressOf, listPlaceOf, rowsInPeriod, shownRows } from "../src/screens/strategies/model";

// Strategies (S-39, Spec 16 section 18.36) on a fake PC: the table of `strategies list` with the latest fit and where
// its versions run, the search and the sort in the address, the read every 30 s while the list is open, the empty text,
// the loading parts and the error. Filter, Columns, the row menu, the footer and the period are in strategy-list.test.tsx. Switching an account's version is not here: no call starts with `strategies assign`.

// The rows here have no `fit_in_window`: each shows its newest version, whatever the period.
vi.mock("../src/screens/research-home/PeriodControl", async (original) => ({
  ...(await original<typeof import("../src/screens/research-home/PeriodControl")>()),
  usePeriod: () => ({ kind: "quick", id: "all" }),
}));

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

const block = (sharpe: number, total: number, drawdown: number): MetricsBlock => ({
  total_return: total,
  sharpe_ratio: sharpe,
  annual_volatility: 0.142,
  max_drawdown: drawdown,
  fee_rate: 0.031,
  turnover: 9.8,
  cost_drag: 0.012,
  win_rate: 0.53,
  round_trips: 1214,
});

const CORE: StrategyRow = {
  name: "crypto_core",
  created: "2026-06-02T09:14:05Z",
  versions: 3,
  newest: {
    version: 3,
    created: "2026-12-01T08:02:11Z",
    dataset: "majors_1d",
    interval: "1d",
    profile: "binance_spot",
    members: 5,
    method: "risk_parity",
    metrics: block(1.12, 1.002, -0.163),
    warnings: 1,
    due: true,
  },
  accounts: [
    { account: "binance:main", environment: "LIVE", version: 2, since: "2026-10-04T00:00:00Z" },
    { account: "binance-sandbox:main", environment: "SANDBOX", version: 1, since: "2026-09-11T00:00:00Z" },
  ],
  paper: [{ session: "p_7c3e91d2", version: 3, since: "2026-12-01T08:30:12Z" }],
};

const TREND: StrategyRow = {
  name: "trend_only",
  created: "2026-11-12T15:40:27Z",
  versions: 1,
  newest: {
    version: 1,
    created: "2026-11-12T15:40:27Z",
    dataset: "alts_1d",
    interval: "1d",
    profile: "binance_spot",
    members: 1,
    method: "equal",
    metrics: block(0.89, 1.488, -0.33),
    warnings: 0,
    due: false,
  },
  accounts: [],
  paper: [],
};

interface Pc {
  items: StrategyRow[];
  calls: string[][];
  /** Holds the answer of `strategies list` until it is released. */
  gate: (() => Promise<void>) | null;
  failing: boolean;
}

let pc: Pc;
const listCalls = () => pc.calls.filter((argv) => argv[0] === "strategies" && argv[1] === "list");

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    if (argv[0] === "strategies" && argv[1] === "list") {
      if (pc.gate) await pc.gate();
      if (pc.failing) return fail("STORE_ERROR", "The store is busy.");
      const view: StrategiesView = { items: pc.items };
      return ok(view);
    }
    return fail("offline", "not served");
  },
  stream() {
    return { cancel() {}, done: Promise.resolve(ok({})) };
  },
};

let router: ReturnType<typeof createMemoryRouter>;

function Probe() {
  const here = useLocation();
  return (
    <>
      <output data-testid="address">{here.pathname + here.search}</output>
      <Outlet />
    </>
  );
}

function open(address = "/research/strategies", items: StrategyRow[] = [CORE, TREND], gate: Pc["gate"] = null) {
  pc = { items, calls: [], gate, failing: false };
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
const text = (value: string | null) => (value ?? "").replace(/[  ]/g, " ");
const press = (name: string | RegExp, scope: HTMLElement = document.body) => fireEvent.click(within(scope).getByRole("button", { name }));
/** A click on a header sorts by its column. */
const sortBy = (header: string) => fireEvent.click(within(screen.getByRole("table", { name: "Strategies" })).getByRole("button", { name: new RegExp(`^${header}`) }));
const names = () => screen.getAllByRole("button", { name: /open the strategy/ }).map((button) => text(button.textContent).replace(/\s*open the strategy$/, ""));
const rowOf = (name: string) => screen.getByRole("button", { name: `${name} open the strategy` }).closest("tr") as HTMLElement;

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("the list", () => {
  it("reads `strategies list` and draws a table row of each strategy with its latest fit and where its versions run", async () => {
    open();
    expect(await screen.findByRole("button", { name: /^crypto_core/ })).toBeInTheDocument();
    expect(listCalls()).toHaveLength(1);
    expect(listCalls()[0]?.slice(0, 3)).toEqual(["strategies", "list", "--since"]);
    expect(screen.getByRole("table", { name: "Strategies" })).toBeInTheDocument();
    expect(screen.getByText("@3: 5 members, risk parity, majors_1d 1d, binance_spot")).toBeInTheDocument();
    expect(screen.getByText("@1: 1 member, equal weight, alts_1d 1d, binance_spot")).toBeInTheDocument();
    expect(screen.getByText("2 strategies. Updated just now.", { exact: false })).toBeInTheDocument();
    // The five figures are the out-of-sample block the command sent.
    const core = rowOf("crypto_core");
    expect(text(core.textContent)).toContain("1.12");
    // Where its versions run: counted in the row, each account with its mode and version in the title.
    const runsOn = within(core).getByText("2 accounts, 1 paper session");
    expect(runsOn.closest("[title]")).toHaveAttribute("title", "binance:main, Live, @2; binance-sandbox:main, Sandbox, @1; Paper session p_7c3e91d2, @3");
    expect(within(core).getByText("1 warning")).toBeInTheDocument();
    expect(within(core).getByText("Refit due")).toBeInTheDocument();
    expect(within(rowOf("trend_only")).getByText("No account, no paper session")).toBeInTheDocument();
    expect(within(rowOf("trend_only")).getByText("No warnings")).toBeInTheDocument();
  });

  it("opens a strategy from its name and the builder from New strategy", async () => {
    open();
    fireEvent.click(await screen.findByRole("button", { name: /^crypto_core/ }));
    await waitFor(() => expect(address()).toBe("/research/strategies/crypto_core"));
    cleanup();
    open();
    fireEvent.click(await screen.findByRole("button", { name: "New strategy" }));
    await waitFor(() => expect(address()).toBe("/research/strategies/new"));
  });

  it("puts the search and the sort in the address, and opens from them", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date"], shouldAdvanceTime: true });
    open();
    await screen.findByRole("button", { name: /^crypto_core/ });
    expect(names()).toEqual(["crypto_core", "trend_only"]);
    fireEvent.change(screen.getByRole("searchbox", { name: "Search strategies" }), { target: { value: "alts" } });
    // A search is one entry in the address, written when the typing rests.
    expect(address()).toBe("/research/strategies");
    await act(async () => void (await vi.advanceTimersByTimeAsync(600)));
    expect(address()).toBe("/research/strategies?q=alts");
    expect(names()).toEqual(["trend_only"]);
    fireEvent.change(screen.getByRole("searchbox", { name: "Search strategies" }), { target: { value: "" } });
    await act(async () => void (await vi.advanceTimersByTimeAsync(600)));
    sortBy("Strategy");
    await act(async () => void (await vi.advanceTimersByTimeAsync(600)));
    expect(address()).toBe("/research/strategies?sort=name");
    expect(names()).toEqual(["crypto_core", "trend_only"]);
    sortBy("MDD");
    await act(async () => void (await vi.advanceTimersByTimeAsync(600)));
    expect(address()).toBe("/research/strategies?sort=drawdown");
    expect(names()).toEqual(["crypto_core", "trend_only"]);
    sortBy("Return");
    await act(async () => void (await vi.advanceTimersByTimeAsync(600)));
    expect(address()).toBe("/research/strategies?sort=return");
    expect(names()).toEqual(["trend_only", "crypto_core"]);
  });

  it("opens an address with a search and a sort in the page", async () => {
    open("/research/strategies?q=binance&sort=sharpe");
    await screen.findByRole("button", { name: /^crypto_core/ });
    expect(screen.getByRole("searchbox", { name: "Search strategies" })).toHaveValue("binance");
    expect(names()).toEqual(["crypto_core", "trend_only"]);
    expect(screen.getByRole("columnheader", { name: /^Sharpe/ })).toHaveAttribute("aria-sort", "descending");
    expect(screen.getByText("2 of 2 strategies", { exact: false })).toBeInTheDocument();
  });

  it("says so when nothing matches the search, with a way to clear it", async () => {
    open("/research/strategies?q=nothing_like_this");
    expect(await screen.findByText("No strategy matches")).toBeInTheDocument();
    press("Clear filters", screen.getByRole("table", { name: "Strategies" }));
    await waitFor(() => expect(screen.getByRole("button", { name: /^crypto_core/ })).toBeInTheDocument());
  });

  it("says what to do when there is no strategy", async () => {
    open("/research/strategies", []);
    expect(await screen.findByText("No strategies yet")).toBeInTheDocument();
    expect(screen.getByText("Combine alphas into one with New strategy.")).toBeInTheDocument();
    // The header and the empty state both offer it.
    expect(screen.getAllByRole("button", { name: "New strategy" })).toHaveLength(2);
    fireEvent.click(screen.getAllByRole("button", { name: "New strategy" })[1] as HTMLElement);
    await waitFor(() => expect(address()).toBe("/research/strategies/new"));
  });

  it("says so, with Try again, when the list does not load", async () => {
    open();
    cleanup();
    pc = { items: [CORE], calls: [], gate: null, failing: true };
    router = createMemoryRouter(strategiesRoutes, { initialEntries: ["/research/strategies"] });
    render(
      <I18nProvider>
        <I18nBridge>
          <RouterProvider router={router} />
        </I18nBridge>
      </I18nProvider>,
    );
    expect(await screen.findByText("The strategies did not load")).toBeInTheDocument();
    expect(screen.getByText("The store is busy.")).toBeInTheDocument();
    pc.failing = false;
    press("Try again");
    expect(await screen.findByRole("button", { name: /^crypto_core/ })).toBeInTheDocument();
  });
});

describe("the read every 30 s", () => {
  it("reads the list again while it is open, shows a new strategy and a new version, and says nothing of it as Updating", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date"], shouldAdvanceTime: true });
    open();
    await screen.findByRole("button", { name: /^crypto_core/ });
    const first = listCalls().length;
    await act(async () => void (await vi.advanceTimersByTimeAsync(29_000)));
    expect(listCalls().length).toBe(first);
    const newer: StrategyRow = { ...CORE, versions: 4, newest: { ...CORE.newest, version: 4 } };
    const fresh: StrategyRow = { ...TREND, name: "fresh_one", created: "2026-12-09T00:00:00Z", newest: { ...TREND.newest, created: "2026-12-09T00:00:00Z" } };
    pc.items = [newer, TREND, fresh];
    await act(async () => void (await vi.advanceTimersByTimeAsync(1_500)));
    await waitFor(() => expect(listCalls().length).toBe(first + 1));
    expect(await screen.findByText("Saved since you opened this list")).toBeInTheDocument();
    expect(screen.getByText("crypto_core has a new version; fresh_one is new")).toBeInTheDocument();
    expect(screen.getByText("@4: 5 members, risk parity, majors_1d 1d, binance_spot")).toBeInTheDocument();
    // A timed re-read shows no mark.
    expect(screen.queryByText("Updating")).toBeNull();
    await act(async () => void (await vi.advanceTimersByTimeAsync(30_500)));
    await waitFor(() => expect(listCalls().length).toBe(first + 2));
    expect(screen.queryByText("Updating")).toBeNull();
  });

  it("stops reading when the list is closed", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date"], shouldAdvanceTime: true });
    open();
    await screen.findByRole("button", { name: /^crypto_core/ });
    fireEvent.click(screen.getByRole("button", { name: "New strategy" }));
    await waitFor(() => expect(address()).toBe("/research/strategies/new"));
    const closed = listCalls().length;
    await act(async () => void (await vi.advanceTimersByTimeAsync(95_000)));
    expect(listCalls().length).toBe(closed);
  });
});

describe("loading", () => {
  it("draws the table busy, with what it loads, on the first read, then the rows", async () => {
    let release = (): void => undefined;
    open("/research/strategies", [CORE], () => new Promise<void>((resolve) => (release = resolve)));
    expect(await screen.findByRole("table", { name: "Strategies" })).toHaveAttribute("aria-busy", "true");
    expect(screen.getByText("Loading the strategies")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^crypto_core/ })).toBeNull();
    release();
    expect(await screen.findByRole("button", { name: /^crypto_core/ })).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Strategies" })).not.toHaveAttribute("aria-busy", "true");
  });

  it("keeps the rows while a re-read is on its way, with no mark for a timed one", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date"], shouldAdvanceTime: true });
    open();
    await screen.findByRole("button", { name: /^crypto_core/ });
    let release = (): void => undefined;
    pc.gate = () => new Promise<void>((resolve) => (release = resolve));
    await act(async () => void (await vi.advanceTimersByTimeAsync(31_000)));
    expect(screen.getByRole("button", { name: /^crypto_core/ })).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Strategies" })).not.toHaveAttribute("aria-busy", "true");
    expect(screen.queryByText("Updating")).toBeNull();
    pc.gate = null;
    await act(async () => release());
  });
});

describe("Vietnamese", () => {
  it("says the empty list in Vietnamese, from the catalogs of the strategies files", async () => {
    localStorage.setItem(LOCALE_KEY, "vi");
    open("/research/strategies", []);
    expect(await screen.findByText("Chưa có chiến lược")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Chiến lược mới" }).length).toBeGreaterThan(0);
  });
});

describe("no switching of a version", () => {
  it("sends no `strategies assign`, `unassign` or `history`, and offers no switch", async () => {
    open("/research/strategies?q=core");
    await screen.findByRole("button", { name: /^crypto_core/ });
    expect(screen.queryByRole("button", { name: /Switch/ })).toBeNull();
    expect(pc.calls.filter((argv) => argv[0] === "strategies" && ["assign", "unassign", "history"].includes(argv[1] ?? ""))).toEqual([]);
    expect(pc.calls.every((argv) => !(argv[0] === "strategies" && argv[1] === "assign"))).toBe(true);
  });
});

describe("the model of the list", () => {
  it("reads and writes its address with the defaults left out", () => {
    const first = { q: "", sort: "newest", flag: null, page: 1, size: 20, period: { kind: "quick", id: "7d" } } as const;
    expect(listPlaceOf(new URLSearchParams("q=core&sort=name"))).toEqual({ ...first, q: "core", sort: "name" });
    expect(listPlaceOf(new URLSearchParams("sort=bogus&flag=bogus&page=0&size=7"))).toEqual(first);
    expect(listPlaceOf(new URLSearchParams("flag=due&page=3&size=50&period=all"))).toEqual({ ...first, flag: "due", page: 3, size: 50, period: { kind: "quick", id: "all" } });
    expect(listAddressOf(first)).toBe("/research/strategies");
    expect(listAddressOf({ ...first, q: "a b", sort: "sharpe" })).toBe("/research/strategies?q=a+b&sort=sharpe");
    expect(listAddressOf({ ...first, flag: "warnings", page: 2, size: 50, period: { kind: "quick", id: "30d" } })).toBe("/research/strategies?period=30d&flag=warnings&page=2&size=50");
  });

  it("sorts by what the command sent, the largest first, and a figure that is not there last", () => {
    const none: StrategyRow = { ...TREND, name: "no_figures", newest: { ...TREND.newest, metrics: { ...TREND.newest.metrics, sharpe_ratio: null } } };
    expect(shownRows(rowsInPeriod([none, TREND, CORE]), { q: "", sort: "sharpe" }).map((row) => row.name)).toEqual(["crypto_core", "trend_only", "no_figures"]);
    expect(shownRows(rowsInPeriod([TREND, CORE]), { q: "", sort: "return" }).map((row) => row.name)).toEqual(["trend_only", "crypto_core"]);
    expect(shownRows(rowsInPeriod([TREND, CORE]), { q: "RISK PARITY", sort: "name" }).map((row) => row.name)).toEqual(["crypto_core"]);
  });

  it("marks what a re-read brought", () => {
    const newer: StrategyRow = { ...CORE, newest: { ...CORE.newest, version: 4 } };
    expect(changedRows([CORE], [newer, TREND])).toEqual({ crypto_core: "updated", trend_only: "new" });
  });
});
