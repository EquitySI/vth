import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { I18nBridge } from "../src/i18n";
import { I18nProvider } from "../src/lib/i18n";
import { alphasRoutes } from "../src/routes/alphas";
import { alphasAddressOf, alphasPlaceOf } from "../src/screens/alphas/address";
import { libraryRowOf } from "../src/screens/alphas/client";
import { alphasReducer, initialAlphasModel, pageRows, stateOf } from "../src/screens/alphas/alphasModel";

// The Alpha library in the list pattern (UX11-23) on a fake PC: Library | Pool as a segmented control, the Filter menu
// (what the backtest says), Sort, Columns, a row menu (Show its runs, Add to the pool, Copy id), the footer with its page
// size, and the period of the address sent to `alphas library --since --until`.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

const LINE = { total_return: 0.1834, sharpe_ratio: 1.42, max_drawdown: -0.0912, fee_rate: 0.0042, turnover: 12.3, win_rate: 0.54, round_trips: 132, cagr: 0.21, trades: 214 };

const row = (name: string, over: Record<string, unknown> = {}) => ({
  name,
  description: `${name} description`,
  file: `${name}.py`,
  source_hash: "96786eea6d99ed9c",
  modified: "2026-12-06T04:59:14Z",
  error: null,
  data: null,
  params: [{ name: "lookback", type: "int", default: 24, choices: null }],
  runs: 6,
  succeeded: 6,
  last_run: { id: "r_67341871", created: "2026-12-06T04:59:14Z", state: "succeeded", dataset: "sample_panel", profile: "binance_spot" },
  metrics_run: "r_67341871",
  metrics: LINE,
  best_sharpe: 1.42,
  profiles: ["binance_spot"],
  datasets: ["sample_panel"],
  ...over,
});

const untested = { runs: 0, succeeded: 0, metrics: null, metrics_run: null, last_run: null, best_sharpe: null };

const LIBRARY = [
  row("mom_demo"),
  row("rev_demo", { metrics: { ...LINE, sharpe_ratio: 0.88 }, best_sharpe: 0.88 }),
  row("fresh_demo", untested),
  row("broken_demo", { ...untested, error: "SyntaxError: line 12" }),
];

const many = (count: number) => Array.from({ length: count }, (_, at) => row(`alpha_${String(at).padStart(2, "0")}`));

interface Pc {
  library: Record<string, unknown>[];
  calls: string[][];
}

let pc: Pc;
const key = (argv: string[]) => argv.slice(0, 2).join(" ");
const libraryCalls = () => pc.calls.filter((argv) => key(argv) === "alphas library");

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    const k = key(argv);
    if (k === "alphas library") return ok({ since: null, until: null, items: pc.library });
    if (k === "alphas auto-eval") return ok({ enabled: false });
    if (k === "alphas pool") return ok({ alphas: [], runs: {}, missing: [], matrix: [], counts: [], dates: [], curves: {}, pool: null, members: [], suggestions: [], candidates: 0 });
    return fail("offline", "not served");
  },
  stream() {
    return { cancel() {}, done: Promise.resolve(ok({})) };
  },
};

function Probe() {
  const here = useLocation();
  return (
    <>
      <output data-testid="address">{here.pathname + here.search}</output>
      <Outlet />
    </>
  );
}

function open(address = "/research/alphas", library: Record<string, unknown>[] = LIBRARY) {
  pc = { library, calls: [] };
  setTransport(transport);
  const list = alphasRoutes.filter((route) => route.path === "/research/alphas");
  const router = createMemoryRouter(
    [{ element: <Probe />, children: [...list, { path: "/research/alphas/:name", element: <p>the alpha</p> }, { path: "*", element: <p>another page</p> }] }],
    { initialEntries: [address] },
  );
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
const table = () => screen.findByRole("table", { name: "Alphas" });
const shownNames = (region: HTMLElement) => [...region.querySelectorAll('tbody tr button[aria-label^="Open alpha "]')].map((button) => button.textContent);
const flag = (argv: string[] | undefined, name: string) => (argv && argv.includes(name) ? argv[argv.indexOf(name) + 1] : undefined);

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  setTransport(null);
  vi.restoreAllMocks();
});

describe("the period", () => {
  it("sends the last 7 days by default, and says so under the title", async () => {
    open();
    await table();
    const since = flag(libraryCalls()[0], "--since") ?? "";
    expect(Math.round((Date.now() - Date.parse(since)) / 86_400_000)).toBe(7);
    expect(flag(libraryCalls()[0], "--until")).toBeUndefined();
    expect(screen.getByText(/Runs of the last 7 days\./)).toBeInTheDocument();
  });

  it("sends a custom range as its two days, and all time as neither", async () => {
    open("/research/alphas?period=custom&from=2026-11-01&to=2026-11-30");
    await table();
    expect(libraryCalls()[0]).toEqual(["alphas", "library", "--since", "2026-11-01", "--until", "2026-11-30"]);
    cleanup();
    open("/research/alphas?period=all");
    await table();
    expect(libraryCalls()[0]).toEqual(["alphas", "library"]);
  });

  it("keeps the period in the address beside the search", async () => {
    open("/research/alphas?period=30d");
    await table();
    fireEvent.change(screen.getByRole("searchbox", { name: "Search alphas" }), { target: { value: "rev" } });
    await waitFor(() => expect(address()).toBe("/research/alphas?period=30d&q=rev"), { timeout: 4000 });
  });
});

describe("the toolbar", () => {
  it("switches Library and Pool with a segmented control and writes the view in the address", async () => {
    open();
    await table();
    const view = screen.getByRole("radiogroup", { name: "Alphas view" });
    expect(within(view).getByRole("radio", { name: "Library" })).toBeChecked();
    fireEvent.click(within(view).getByRole("radio", { name: "Pool" }));
    await waitFor(() => expect(address()).toBe("/research/alphas?view=pool&pool="), { timeout: 4000 });
    expect(screen.queryByRole("table", { name: "Alphas" })).toBeNull();
  });

  it("filters by what the backtest says, puts the filter in the address and clears it", async () => {
    open();
    const region = await table();
    fireEvent.click(screen.getByRole("button", { name: /^Filter/ }));
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: "No backtest" }));
    await waitFor(() => expect(address()).toBe("/research/alphas?state=untested"), { timeout: 4000 });
    expect(shownNames(region)).toEqual(["fresh_demo"]);
    fireEvent.click(screen.getByRole("button", { name: /^Filter/ }));
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: "Does not load" }));
    await waitFor(() => expect(address()).toBe("/research/alphas?state=broken"), { timeout: 4000 });
    expect(shownNames(region)).toEqual(["broken_demo"]);
  });

  it("says no alpha matches a filter, and Clear filters brings every alpha back", async () => {
    open("/research/alphas?q=zzz");
    expect(await screen.findByText("No alphas match")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    await waitFor(() => expect(address()).toBe("/research/alphas"), { timeout: 4000 });
    expect(shownNames(await table())).toHaveLength(4);
  });

  it("sorts by a column header, best Sharpe first", async () => {
    open();
    const region = await table();
    fireEvent.click(within(region).getByRole("button", { name: /^Sharpe/ }));
    await waitFor(() => expect(address()).toBe("/research/alphas?sort=sharpe_ratio&dir=desc"), { timeout: 4000 });
    expect(shownNames(region).slice(0, 2)).toEqual(["mom_demo", "rev_demo"]);
  });

  it("hides a column with the Columns menu; the name cannot be hidden", async () => {
    open();
    const region = await table();
    expect(within(region).getByRole("columnheader", { name: /^Description/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Columns/ }));
    expect(screen.getByRole("menuitemcheckbox", { name: /^Alpha/ })).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: "Description" }));
    await waitFor(() => expect(within(region).queryByRole("columnheader", { name: /^Description/ })).toBeNull());
  });

  it("puts the auto-evaluation switch under View", async () => {
    open();
    await table();
    fireEvent.click(screen.getByRole("button", { name: /^View/ }));
    expect(await screen.findByRole("menuitemcheckbox", { name: /Evaluate alphas automatically/ })).toHaveAttribute("aria-checked", "false");
  });
});

describe("the row menu", () => {
  it("offers Open, Show its runs, Add to the pool and Copy id", async () => {
    open();
    await table();
    fireEvent.click(screen.getByRole("button", { name: "Actions of mom_demo" }));
    const items = screen.getAllByRole("menuitem").map((item) => item.textContent);
    expect(items).toEqual(["OpenEnter", "Show its runs", "Add to the pool", "Copy id"]);
  });

  it("Show its runs opens the runs of the alpha", async () => {
    open();
    await table();
    fireEvent.click(screen.getByRole("button", { name: "Actions of rev_demo" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Show its runs" }));
    await waitFor(() => expect(address()).toBe("/research/runs?alpha=rev_demo"));
  });

  it("Add to the pool ticks the alpha, and the menu then offers Remove from the pool", async () => {
    open();
    await table();
    fireEvent.click(screen.getByRole("button", { name: "Actions of mom_demo" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Add to the pool" }));
    await waitFor(() => expect(address()).toBe("/research/alphas?pool=mom_demo"), { timeout: 4000 });
    expect(screen.getByRole("checkbox", { name: "Tick alpha mom_demo for the pool" })).toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Actions of mom_demo" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Remove from the pool" }));
    await waitFor(() => expect(address()).toBe("/research/alphas"), { timeout: 4000 });
  });

  it("Copy id copies the alpha's name", async () => {
    const write = vi.fn(async () => undefined);
    Object.defineProperty(window.navigator, "clipboard", { value: { writeText: write }, configurable: true });
    open();
    await table();
    fireEvent.click(screen.getByRole("button", { name: "Actions of rev_demo" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Copy id" }));
    expect(write).toHaveBeenCalledWith("rev_demo");
  });
});

describe("the footer", () => {
  it("shows 20 rows a page, pages on, and takes another page size", async () => {
    open("/research/alphas", many(45));
    const region = await table();
    expect(shownNames(region)).toHaveLength(20);
    const pages = screen.getByRole("group", { name: "Pages" });
    expect(within(pages).getByText("Rows 1 to 20 of 45")).toBeInTheDocument();
    fireEvent.click(within(pages).getByRole("button", { name: /^Next/ }));
    await waitFor(() => expect(address()).toBe("/research/alphas?page=2"), { timeout: 4000 });
    expect(shownNames(region)[0]).toBe("alpha_20");
    fireEvent.click(within(pages).getByRole("button", { name: /Rows per page$/ }));
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: "50" }));
    await waitFor(() => expect(address()).toBe("/research/alphas?size=50"), { timeout: 4000 });
    expect(shownNames(region)).toHaveLength(45);
  });
});

describe("the model and the address", () => {
  const items = LIBRARY.map((entry) => libraryRowOf(entry as never));

  it("reads and writes the filters, the page, the size and the period", () => {
    const place = alphasPlaceOf(new URLSearchParams("period=90d&state=tested&page=3&size=50"));
    expect(place).toMatchObject({ state: "tested", page: 3, size: 50, period: { kind: "quick", id: "90d" } });
    expect(alphasAddressOf(place)).toBe("/research/alphas?period=90d&state=tested&page=3&size=50");
    expect(alphasPlaceOf(new URLSearchParams("state=nope&size=7"))).toMatchObject({ state: null, size: 20 });
  });

  it("says what each alpha's backtest is, and a filter or a search goes back to the first page", () => {
    expect(items.map(stateOf)).toEqual(["tested", "tested", "untested", "broken"]);
    const paged = { ...initialAlphasModel(), page: 3 };
    expect(alphasReducer(paged, { type: "filter", state: "tested" }).page).toBe(1);
    expect(alphasReducer(paged, { type: "query", value: "x" }).page).toBe(1);
    expect(alphasReducer(paged, { type: "pageSize", size: 50 })).toMatchObject({ size: 50, page: 1 });
    expect(alphasReducer({ ...paged, state: "broken" }, { type: "clearFilters" }).state).toBeNull();
  });

  it("cuts the matching rows into pages; All is one page and a page past the end shows the last", () => {
    const model = { ...initialAlphasModel(), size: 3, page: 9 };
    expect(pageRows(items, model)).toMatchObject({ page: 2, pages: 2, matching: 4 });
    expect(pageRows(items, { ...model, size: 0 }).rows).toHaveLength(4);
    expect(pageRows(items, { ...model, state: "tested" }).matching).toBe(2);
  });
});
