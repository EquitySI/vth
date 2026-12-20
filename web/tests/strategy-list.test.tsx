import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import type { MetricsBlock, StrategyRow } from "../src/design/contract/strategies";
import { I18nBridge } from "../src/i18n";
import { I18nProvider } from "../src/lib/i18n";
import { strategiesRoutes } from "../src/routes/strategies";
import type { ListedRow } from "../src/screens/strategy-shared/client";
import { rowsInPeriod, shownRows } from "../src/screens/strategies/model";

// The dense list of strategies (UX11-24): the period goes to `strategies list --since --until` and a strategy with no fit
// inside it says "No fit in this period"; Filter (Show), Columns, the row menu (Where it runs, Open its results, Copy id)
// and the footer with its page size, each kept in the address.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

const block = (sharpe: number): MetricsBlock => ({
  total_return: 0.4,
  sharpe_ratio: sharpe,
  annual_volatility: 0.14,
  max_drawdown: -0.2,
  fee_rate: 0.03,
  turnover: 9.8,
  cost_drag: 0.01,
  win_rate: 0.53,
  round_trips: 1214,
});

function strategy(name: string, sharpe: number, more: { warnings?: number; due?: boolean; running?: boolean; fit?: boolean } = {}): ListedRow {
  const newest: StrategyRow["newest"] = {
    version: 2,
    created: "2026-12-10T08:00:00Z",
    dataset: "majors_1d",
    interval: "1d",
    profile: "binance_spot",
    members: 3,
    method: "equal",
    metrics: block(sharpe),
    warnings: more.warnings ?? 0,
    due: more.due ?? false,
  };
  return {
    name,
    created: "2026-11-01T00:00:00Z",
    versions: 2,
    newest,
    fit_in_window: more.fit === false ? null : newest,
    accounts: more.running ? [{ account: "binance:main", environment: "SANDBOX", version: 2, since: "2026-12-11T00:00:00Z" }] : [],
    paper: [],
  };
}

const CORE = strategy("crypto_core", 1.4, { warnings: 2, running: true });
const DUE = strategy("due_one", 0.9, { due: true });
const OLD = strategy("old_one", 0.5, { fit: false });

let items: ListedRow[];
let calls: string[][];
const listCalls = () => calls.filter((argv) => argv[0] === "strategies" && argv[1] === "list");

const transport: Transport = {
  async run(argv) {
    calls.push(argv);
    if (argv[0] === "strategies" && argv[1] === "list") return ok({ since: null, until: null, items });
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

function open(address = "/research/strategies", rows: ListedRow[] = [CORE, DUE, OLD]) {
  items = rows;
  calls = [];
  setTransport(transport);
  const router = createMemoryRouter([{ element: <Probe />, children: [...strategiesRoutes, { path: "*", element: <p>another page</p> }] }], { initialEntries: [address] });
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

const address = () => screen.getByTestId("address").textContent ?? "";
const table = () => screen.findByRole("table", { name: "Strategies" });
const names = () => screen.getAllByRole("button", { name: /open the strategy$/ }).map((button) => (button.textContent ?? "").trim());
const rowOf = (name: string) => screen.getByRole("button", { name: `${name} open the strategy` }).closest("tr") as HTMLElement;
const loaded = async () => {
  await table();
  await screen.findByRole("button", { name: "crypto_core open the strategy" });
};

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  setTransport(null);
  vi.restoreAllMocks();
});

describe("the period", () => {
  it("sends the period of the address to `strategies list`, the last 7 days by default", async () => {
    open();
    await loaded();
    const since = listCalls()[0]?.[3] ?? "";
    expect(listCalls()[0]?.slice(0, 3)).toEqual(["strategies", "list", "--since"]);
    expect(Date.now() - Date.parse(since)).toBeGreaterThan(6.9 * 86_400_000);
    expect(Date.now() - Date.parse(since)).toBeLessThan(7.1 * 86_400_000);
  });

  it("sends both ends of a typed range, and none for all time", async () => {
    open("/research/strategies?period=custom&from=2026-11-01&to=2026-11-30");
    await loaded();
    expect(listCalls()[0]).toEqual(["strategies", "list", "--since", "2026-11-01", "--until", "2026-11-30"]);
    cleanup();
    open("/research/strategies?period=all");
    await loaded();
    expect(listCalls()[0]).toEqual(["strategies", "list"]);
  });

  it("says No fit in this period on a strategy with no fit inside it, with dashes for its figures", async () => {
    open();
    await loaded();
    const old = rowOf("old_one");
    expect(within(old).getByText("No fit in this period")).toBeInTheDocument();
    expect(within(old).queryByText("0.5")).toBeNull();
    // the newest sort puts a strategy with no fit in the period last
    expect(names()).toEqual(["crypto_core", "due_one", "old_one"]);
  });

  it("offers to widen the period when no strategy has a fit in it", async () => {
    open("/research/strategies", [OLD]);
    expect(await screen.findByText("No fits in the last 7 days")).toBeInTheDocument();
    expect(screen.getByText("Strategies are filtered by when a fit was saved. Widen the period to see more.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Widen the period" }));
    await waitFor(() => expect(address()).toBe("/research/strategies?period=30d"));
    await waitFor(() => expect(listCalls()).toHaveLength(2));
  });
});

describe("the toolbar", () => {
  it("narrows the rows with Show in Filter and keeps it in the address", async () => {
    open();
    await loaded();
    fireEvent.click(screen.getByRole("button", { name: /^Filter/ }));
    expect(screen.getAllByRole("menuitemcheckbox").map((item) => item.textContent)).toEqual(["Has warnings", "Refit due", "Runs on an account or paper"]);
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: "Refit due" }));
    await waitFor(() => expect(names()).toEqual(["due_one"]));
    await waitFor(() => expect(address()).toBe("/research/strategies?flag=due"));
    expect(screen.getByText("1 of 3 strategies", { exact: false })).toBeInTheDocument();
  });

  it("opens with the filter of the address", async () => {
    open("/research/strategies?flag=running");
    await loaded();
    expect(names()).toEqual(["crypto_core"]);
    cleanup();
    open("/research/strategies?flag=warnings");
    await loaded();
    expect(names()).toEqual(["crypto_core"]);
  });

  it("hides a column with Columns, the name of the strategy staying", async () => {
    open();
    await loaded();
    expect(screen.getByRole("columnheader", { name: /^Runs on/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Columns/ }));
    expect(screen.getByRole("menuitemcheckbox", { name: "Strategy" })).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: "Runs on" }));
    await waitFor(() => expect(screen.queryByRole("columnheader", { name: /^Runs on/ })).toBeNull());
    expect(screen.getByRole("columnheader", { name: /^Latest fit/ })).toBeInTheDocument();
  });
});

describe("the row menu", () => {
  it("offers Open, Where it runs, Open its results and Copy id", async () => {
    open();
    await loaded();
    fireEvent.click(screen.getByRole("button", { name: "Actions of crypto_core" }));
    expect(screen.getAllByRole("menuitem").map((item) => item.textContent)).toEqual(["OpenEnter", "Where it runs", "Open its results", "Copy id"]);
  });

  it("opens where it runs and its results", async () => {
    open();
    await loaded();
    fireEvent.click(screen.getByRole("button", { name: "Actions of crypto_core" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Where it runs" }));
    await waitFor(() => expect(address()).toBe("/research/strategies/crypto_core?view=runs"));
    cleanup();
    open();
    await loaded();
    fireEvent.click(screen.getByRole("button", { name: "Actions of due_one" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Open its results" }));
    await waitFor(() => expect(address()).toBe("/research/strategies/due_one"));
  });

  it("copies the name of the strategy", async () => {
    const writeText = vi.fn(async () => undefined);
    Object.defineProperty(window.navigator, "clipboard", { value: { writeText }, configurable: true });
    open();
    await loaded();
    fireEvent.click(screen.getByRole("button", { name: "Actions of crypto_core" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Copy id" }));
    expect(writeText).toHaveBeenCalledWith("crypto_core");
  });
});

describe("the footer", () => {
  const many = Array.from({ length: 25 }, (_, index) => strategy(`s_${String(index).padStart(2, "0")}`, index / 10));

  it("pages 20 rows at a time and keeps the page and its size in the address", async () => {
    open("/research/strategies?sort=name", many);
    await screen.findByRole("button", { name: "s_00 open the strategy" });
    const pages = screen.getByRole("group", { name: "Pages" });
    expect(pages).toHaveTextContent("Rows 1 to 20 of 25");
    expect(names()).toHaveLength(20);
    fireEvent.click(within(pages).getByRole("button", { name: /^Next/ }));
    await waitFor(() => expect(names()).toEqual(["s_20", "s_21", "s_22", "s_23", "s_24"]));
    await waitFor(() => expect(address()).toBe("/research/strategies?sort=name&page=2"));
  });

  it("opens on the page and the size of the address", async () => {
    open("/research/strategies?sort=name&size=10&page=3", many);
    await screen.findByRole("button", { name: "s_20 open the strategy" });
    expect(screen.getByRole("group", { name: "Pages" })).toHaveTextContent("Rows 21 to 25 of 25");
  });
});

describe("the model", () => {
  it("shows the fit the server found in the period, and the newest version of a row read with none", () => {
    const { fit_in_window: _, ...plain } = DUE;
    const rows = rowsInPeriod([OLD, plain]);
    expect(rows.map((row) => row.fit?.version ?? null)).toEqual([null, 2]);
    expect(shownRows(rows, { q: "", sort: "sharpe", flag: "due" }).map((row) => row.name)).toEqual(["due_one"]);
    // a row with no fit has no figures: it sorts last
    expect(shownRows(rowsInPeriod([OLD, DUE]), { q: "", sort: "sharpe" }).map((row) => row.name)).toEqual(["due_one", "old_one"]);
  });
});
