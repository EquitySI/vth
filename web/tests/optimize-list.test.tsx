import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { Layout } from "../src/components/Layout";
import { I18nBridge } from "../src/i18n";
import { I18nProvider } from "../src/lib/i18n";
import { runsRoutes } from "../src/routes/runs";
import { listAddressOf, listQueryOf, newOptimizeAddress } from "../src/screens/optimize/address";
import { freshRows, shownRows } from "../src/screens/optimize/list";
import { optimizeRowOf } from "../src/screens/optimize/listClient";
import { resetOptimizeApi } from "../src/screens/optimize/client";
import { OptimizeListView, type OptimizeListViewProps } from "../src/screens/optimize/OptimizeListView";
import { forgetEarliest } from "../src/screens/research-home/PeriodControl";

// The Optimize list (`/research/optimize`, design optimize-list: ready, loading, empty, error, slow, large, realtime,
// filtered, new-optimize) on a fake PC: `runs list --kind optimization` with the period's bounds, the figures of each
// finished row's best trial from `runs steps --page-size 1`, the search, sort and page in the address, a running row read
// again every 10 s, and New optimize that opens the form of the alpha picked.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const NOW = Date.parse("2026-12-18T10:00:00Z");
const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });
const flag = (argv: string[], name: string) => (argv.includes(name) ? argv[argv.indexOf(name) + 1] : undefined);

const FIGURES = { total_return: 0.21, sharpe_ratio: 1.35, max_drawdown: -0.11, win_rate: 0.56, trades: 120 };

const row = (id: string, over: Record<string, unknown> = {}, metrics: Record<string, unknown> = {}) => ({
  id,
  kind: "optimization",
  alpha: "mom_fast",
  source_hash: null,
  dataset: "sample_panel",
  profile: "binance_spot",
  state: "succeeded",
  created: "2026-12-17T08:00:00Z",
  duration_ms: 7962,
  error: null,
  dataset_fingerprint: null,
  request: { grid: { lookback: "[5,10]" }, objective: "sharpe_ratio", test_frac: 0.3 },
  metrics: { objective: "sharpe_ratio", combinations: 12, best_train: 1.6, best_test: 0.9, best_params: { lookback: 10 }, in_sample_only: false, ...metrics },
  diagnostics: null,
  events: null,
  book: null,
  ...over,
});

type Row = ReturnType<typeof row>;

interface Pc {
  rows: Row[];
  calls: string[][];
  gate: (() => Promise<void>) | null;
  failing: boolean;
}

let pc: Pc;

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    if (argv[0] === "runs" && argv[1] === "list") {
      if (pc.gate) await pc.gate();
      if (pc.failing) return fail("STORE_ERROR", "The store is busy.");
      const since = flag(argv, "--since");
      const size = Number(flag(argv, "--page-size") ?? 20);
      const kept = pc.rows.filter((item) => (!since || Date.parse(item.created) >= Date.parse(since)) && (!argv.includes("--kind") || item.kind === flag(argv, "--kind")));
      const ordered = argv.includes("--asc") ? kept.slice().reverse() : kept;
      const page = Number(flag(argv, "--page") ?? 1);
      return ok({ total: kept.length, page, page_size: size, items: ordered.slice((page - 1) * size, page * size) });
    }
    if (argv[0] === "runs" && argv[1] === "steps") {
      const id = argv[2] ?? "";
      // A row may give its best trial its own test Sharpe ratio (`metrics.best_test` with `own_figures`).
      const stored = pc.rows.find((item) => item.id === id)?.metrics as { best_test?: number; own_figures?: boolean } | undefined;
      const test = stored?.own_figures ? { ...FIGURES, sharpe_ratio: stored.best_test ?? null } : FIGURES;
      if (pc.rows.find((item) => item.id === id)?.state === "running") {
        return ok({ total: 240, done: 61, page: 1, page_size: 1, objective: "sharpe_ratio", steps: [] });
      }
      const step = { id: `${id}#3`, curve_run: id, index: 3, params: { lookback: 10 }, train: 1.6, test: 0.9, trades: 120, eligible: true, rank: 1, error: null, train_metrics: { ...FIGURES, sharpe_ratio: 1.6 }, test_metrics: test };
      return ok({ total: 12, page: 1, page_size: 1, objective: "sharpe_ratio", steps: [step] });
    }
    if (argv[0] === "runs" && argv[1] === "show") {
      const found = pc.rows.find((item) => item.id === argv[2]);
      return found ? ok({ run: found, book: null }) : fail("STORE_ERROR", `run ${argv[2]} was not found`);
    }
    if (argv[0] === "alphas" && argv[1] === "library") return ok({ items: [{ name: "mom_fast", error: null }, { name: "mom_slow", error: null }] });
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

/** `shell`: drawn in the workspace, whose tab row carries the period picker. */
function open(address = "/research/optimize", data: Partial<Pc> = {}, shell = false) {
  pc = { rows: [row("opt_aaaa0001"), row("opt_bbbb0002", { alpha: "mom_slow", created: "2026-12-16T08:00:00Z" })], calls: [], gate: null, failing: false, ...data };
  setTransport(transport);
  const pages = [{ element: <Probe />, children: [...runsRoutes, { path: "*", element: <p>another page</p> }] }];
  const router = createMemoryRouter(shell ? [{ element: <Layout />, children: pages }] : pages, { initialEntries: [address] });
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
const text = (value: string | null) => (value ?? "").replace(/[  ]/g, " ");
const table = () => screen.findByRole("table", { name: "Optimizations" });
const listCalls = () => pc.calls.filter((argv) => argv[0] === "runs" && argv[1] === "list" && flag(argv, "--page-size") === "1000");
const rowOf = async (id: string) => (await screen.findByRole("button", { name: `${id}, open its trials` })).closest("tr") as HTMLElement;

beforeEach(() => {
  localStorage.clear();
  forgetEarliest();
  resetOptimizeApi();
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
});

afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("ready", () => {
  it("reads the optimizations of the last 7 days and draws each with its best trial", async () => {
    open(undefined, {}, true);
    const line = await rowOf("opt_aaaa0001");
    expect(listCalls()[0]).toEqual(["runs", "list", "--kind", "optimization", "--page", "1", "--page-size", "1000", "--since", "2026-12-11T10:00:00Z"]);
    const cells = [...line.querySelectorAll("td")].map((cell) => text(cell.textContent));
    expect(cells).toEqual(expect.arrayContaining(["mom_fast", "12", "Finished", "lookback=10", "1.35", "+21.0 %"]));
    // The figures of the best trial come from its own read, once per finished row.
    expect(pc.calls.filter((argv) => argv[1] === "steps").map((argv) => argv.join(" "))).toEqual([
      "runs steps opt_aaaa0001 --sort rank --page 1 --page-size 1",
      "runs steps opt_bbbb0002 --sort rank --page 1 --page-size 1",
    ]);
    expect(screen.getByText(/^2 optimizations\. Updated/)).toBeInTheDocument();
    // The period as a chip of the bar; Optimize has no period picker of its own (SH-35: Summary, Alphas, Strategies, Runs).
    expect(screen.getByRole("button", { name: "Period: Last 7 days, remove filter" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /change the period/ })).toBeNull();
  });

  it("opens with the best test Sharpe ratio first, and that sort is not written to the address", async () => {
    open("/research/optimize", {
      rows: [
        row("opt_low00001", { created: "2026-12-17T09:00:00Z" }, { best_test: 0.4, own_figures: true }),
        row("opt_high0002", { created: "2026-12-16T09:00:00Z" }, { best_test: 1.9, own_figures: true }),
      ],
    });
    await table();
    await waitFor(() => {
      const ids = [...document.querySelectorAll("tbody tr")].map((line) => line.querySelector("button")?.textContent);
      expect(ids).toEqual(["opt_high0002", "opt_low00001"]);
    });
    expect(address()).toBe("/research/optimize");
    expect(listQueryOf(new URLSearchParams()).sort).toEqual({ key: "sharpe_ratio", asc: false });
  });

  it("shows the best trial's train Sharpe ratio beside the test one", async () => {
    open();
    const line = await rowOf("opt_aaaa0001");
    const region = await table();
    expect(within(region).getByRole("columnheader", { name: /^Train Sharpe ratio/ })).toBeInTheDocument();
    await waitFor(() => expect([...line.querySelectorAll("td")].map((cell) => text(cell.textContent))).toEqual(expect.arrayContaining(["1.60", "1.35"])));
  });

  it("takes the period chip off: the list then holds all time", async () => {
    open();
    await rowOf("opt_aaaa0001");
    fireEvent.click(screen.getByRole("button", { name: "Period: Last 7 days, remove filter" }));
    await waitFor(() => expect(address()).toContain("period=all"));
    expect(screen.queryByRole("button", { name: /^Period: .*, remove filter$/ })).toBeNull();
  });

  it("opens a run's trials from its row", async () => {
    open();
    fireEvent.click(await screen.findByRole("button", { name: "opt_aaaa0001, open its trials" }));
    await waitFor(() => expect(address()).toBe("/research/optimize/opt_aaaa0001"));
  });

  it("sorts by a column and keeps the sort in the address", async () => {
    open("/research/optimize", { rows: [row("opt_low00001", {}, { best_test: 0.2 }), row("opt_high0002", {}, { best_test: 1.9 })] });
    await table();
    fireEvent.click(screen.getByRole("button", { name: /^Best objective, test/ }));
    await waitFor(() => expect(address()).toContain("sort=objective_test&dir=desc"));
    await waitFor(() => {
      const ids = [...document.querySelectorAll("tbody tr")].map((line) => line.querySelector("button")?.textContent);
      expect(ids.slice(0, 2)).toEqual(["opt_high0002", "opt_low00001"]);
    });
  });
});

describe("loading, slow and error", () => {
  it("draws the table's parts while the list is on its way, then says it is still working", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date"], shouldAdvanceTime: true });
    vi.setSystemTime(NOW);
    let release: () => void = () => undefined;
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    open("/research/optimize", { gate: () => held });
    expect(await screen.findByText("Loading the optimizations")).toBeInTheDocument();
    expect(screen.queryByText("Still working...")).toBeNull();
    await act(async () => void (await vi.advanceTimersByTimeAsync(10_500)));
    expect(await screen.findByText("Still working...")).toBeInTheDocument();
    await act(async () => release());
    await rowOf("opt_aaaa0001");
  });

  it("says the list did not load and reads it again on Try again", async () => {
    open("/research/optimize", { failing: true });
    expect(await screen.findByText("The optimizations did not load")).toBeInTheDocument();
    expect(screen.getByText("The store is busy.")).toBeInTheDocument();
    pc.failing = false;
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await rowOf("opt_aaaa0001");
  });
});

describe("empty", () => {
  it("says there is no optimization yet when the store holds none", async () => {
    open("/research/optimize", { rows: [] });
    expect(await screen.findByText("No optimizations yet")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Open the alphas" }));
    await waitFor(() => expect(address()).toBe("/research/alphas"));
  });

  /** The block that holds the empty text and what follows it. */
  const body = () => screen.getByRole("button", { name: "Open the alphas" }).closest("main")!.lastElementChild!;
  /** The view alone, with an empty store. */
  const drawn = (plugins?: ReactNode) => {
    const nothing = () => undefined;
    const props = { state: { status: "empty", data: null, error: null, stale: false, slow: false, fetched_at: null }, query: listQueryOf(new URLSearchParams()), askingNew: false, newAlpha: "" };
    const calls = { onFilter: nothing, onSortColumn: nothing, onSortBy: nothing, onPage: nothing, onPageSize: nothing, onAskNew: nothing, onNewAlpha: nothing, onCancelNew: nothing, onRetry: nothing, onOpen: nothing };
    return render(<OptimizeListView {...({ ...props, ...calls } as unknown as OptimizeListViewProps)} plugins={plugins} />);
  };

  it("shows the plugin section under the empty list", async () => {
    open("/research/optimize", { rows: [] });
    const words = await screen.findByText("No optimizations yet");
    const section = screen.getByRole("heading", { name: "Optimizer methods" });
    expect(words.compareDocumentPosition(section) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("has no section and no gap without one, and with one it stands right under the empty text", () => {
    const after = () => [...body().children].slice(1).map((one) => one.getAttribute("data-testid"));
    drawn();
    expect(after()).toEqual([]);
    cleanup();
    drawn(<p data-testid="methods">Methods</p>);
    expect(after()).toEqual(["methods"]);
  });

  it("says the period holds none and offers a wider one when older ones exist", async () => {
    open("/research/optimize", { rows: [row("opt_old00001", { created: "2026-11-25T08:00:00Z" })] });
    expect(await screen.findByText("No optimizations in the last 7 days")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Widen to last 30 days" }));
    await waitFor(() => expect(address()).toContain("period=30d"));
    await rowOf("opt_old00001");
  });
});

describe("large", () => {
  const many = Array.from({ length: 500 }, (_, at) => row(`opt_${String(at).padStart(8, "0")}`, { created: new Date(NOW - (at + 1) * 60_000).toISOString() }));

  it("holds every optimization of the period, 20 a page", async () => {
    open("/research/optimize", { rows: many });
    await rowOf("opt_00000000");
    expect(screen.getByText(/^500 optimizations\./)).toBeInTheDocument();
    expect(screen.queryByText(/Narrow the period to see older ones/)).toBeNull();
    expect(document.querySelectorAll("tbody tr")).toHaveLength(20);
    // Only the rows of the page read their best trial.
    expect(pc.calls.filter((argv) => argv[1] === "steps")).toHaveLength(20);
  });

  it("opens the last of 25 pages", async () => {
    open("/research/optimize?page=25", { rows: many });
    await rowOf("opt_00000499");
    expect(document.querySelectorAll("tbody tr")).toHaveLength(20);
  });

  it("reads on when the period holds more than one answer of the command", async () => {
    const more = Array.from({ length: 1010 }, (_, at) => row(`opt_${String(at).padStart(8, "0")}`, { created: new Date(NOW - (at + 1) * 60_000).toISOString() }));
    open("/research/optimize?page=51", { rows: more });
    await rowOf("opt_00001009");
    expect(listCalls().map((argv) => flag(argv, "--page"))).toEqual(["1", "2"]);
  });

  it("opens the page of the address", async () => {
    open("/research/optimize?page=3", { rows: many });
    await rowOf("opt_00000040");
    expect(screen.queryByRole("button", { name: "opt_00000000, open its trials" })).toBeNull();
  });
});

describe("filtered", () => {
  it("filters by alpha and search from the address and says how many match", async () => {
    open("/research/optimize?alpha=mom_slow");
    await rowOf("opt_bbbb0002");
    expect(screen.queryByRole("button", { name: "opt_aaaa0001, open its trials" })).toBeNull();
    expect(screen.getByText(/^1 optimization match\./)).toBeInTheDocument();
  });

  it("says no optimization matches and clears the filters", async () => {
    open("/research/optimize?q=nothing_like_it");
    expect(await screen.findByText("No optimizations match these filters")).toBeInTheDocument();
    // The one of the empty list, not the bar's.
    fireEvent.click(screen.getAllByRole("button", { name: "Clear filters" }).at(-1) as HTMLElement);
    await rowOf("opt_aaaa0001");
    await waitFor(() => expect(address()).toBe("/research/optimize"));
  });
});

describe("realtime", () => {
  it("reads a running optimization again every 10 s and marks it Updated when it ends", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date"], shouldAdvanceTime: true });
    vi.setSystemTime(NOW);
    open("/research/optimize", { rows: [row("opt_run00001", { state: "running", metrics: null, duration_ms: null }), row("opt_aaaa0001")] });
    const line = await rowOf("opt_run00001");
    expect(within(line).getByText("Running")).toBeInTheDocument();
    // How many of its trials it has done, from `runs steps`.
    expect(await within(line).findByText("61 of 240")).toBeInTheDocument();
    pc.rows = [row("opt_run00001"), row("opt_aaaa0001")];
    await act(async () => void (await vi.advanceTimersByTimeAsync(10_500)));
    await waitFor(() => expect(within(screen.getByRole("button", { name: "opt_run00001, open its trials" }).closest("tr") as HTMLElement).getByText("Updated")).toBeInTheDocument());
    expect(listCalls()).toHaveLength(2);
    // Nothing runs now: the list is not read again.
    await act(async () => void (await vi.advanceTimersByTimeAsync(30_000)));
    expect(listCalls()).toHaveLength(2);
  });
});

describe("an alpha's Optimize tab", () => {
  it("opens from the alpha of a row, and from the row's menu, with the row's settings when asked", async () => {
    open();
    await rowOf("opt_aaaa0001");
    fireEvent.click(screen.getByRole("button", { name: "mom_fast, its Optimize tab" }));
    await waitFor(() => expect(address()).toBe("/research/alphas/mom_fast?tab=optimize"));
    for (const [item, to] of [
      ["Open its alpha's Optimize tab", "/research/alphas/mom_fast?tab=optimize"],
      ["Change settings and start again", "/research/alphas/mom_fast?tab=optimize&from=opt_aaaa0001"],
    ] as const) {
      cleanup();
      open();
      await rowOf("opt_aaaa0001");
      fireEvent.click(screen.getByRole("button", { name: "Actions of opt_aaaa0001" }));
      fireEvent.click(await screen.findByRole("menuitem", { name: item }));
      await waitFor(() => expect(address()).toBe(to));
    }
  });

  it("says Stopped for one a person stopped", async () => {
    open("/research/optimize", { rows: [row("opt_stop0001", { state: "cancelled", metrics: null })] });
    expect(within(await rowOf("opt_stop0001")).getByText("Stopped")).toBeInTheDocument();
  });
});

describe("new optimize", () => {
  it("asks for an alpha and opens that alpha's Optimize tab", async () => {
    open();
    await rowOf("opt_aaaa0001");
    fireEvent.click(screen.getByRole("button", { name: "New optimize" }));
    const dialog = await screen.findByRole("dialog", { name: "New optimize" });
    fireEvent.click(within(dialog).getByRole("combobox", { name: /Alpha/ }));
    fireEvent.click(screen.getByRole("option", { name: "mom_slow" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Open its Optimize tab" }));
    await waitFor(() => expect(address()).toBe("/research/alphas/mom_slow?tab=optimize"));
  });

  it("sends the old address of the form with an earlier run to its alpha's Optimize tab, with its settings", async () => {
    open("/research/optimize?from=opt_aaaa0001");
    await waitFor(() => expect(address()).toBe("/research/alphas/mom_fast?tab=optimize&from=opt_aaaa0001"));
  });

  it("/research/optimize/new leads to the alpha's Optimize tab, or to the list when it names no alpha", async () => {
    open("/research/optimize/new?alpha=mom_slow&from=opt_bbbb0002");
    await waitFor(() => expect(address()).toBe("/research/alphas/mom_slow?tab=optimize&from=opt_bbbb0002"));
    cleanup();
    open("/research/optimize/new");
    await waitFor(() => expect(address()).toBe("/research/optimize"));
    cleanup();
    open("/research/optimize/new?from=opt_gone0000");
    await waitFor(() => expect(address()).toBe("/research/optimize"));
  });
});

describe("the model", () => {
  it("reads a stored optimization as a row", () => {
    const shown = optimizeRowOf(row("opt_aaaa0001", { request: { no_split: true } }, { best_test: null }) as never);
    expect(shown).toMatchObject({ id: "opt_aaaa0001", trials: 12, best_params: { lookback: 10 }, best_objective: { train: 1.6, test: null }, split: { mode: "off" } });
  });

  it("marks a row that is new or whose state changed", () => {
    const one = optimizeRowOf(row("a") as never);
    const two = optimizeRowOf(row("b", { state: "running" }) as never);
    expect(freshRows([one, two], [one, { ...two, state: "succeeded" }, optimizeRowOf(row("c") as never)])).toEqual({ b: "updated", c: "new" });
  });

  it("searches the id, the alpha and the parameters, and keeps the period in the address", () => {
    const rows = [optimizeRowOf(row("opt_a") as never), optimizeRowOf(row("opt_b", { alpha: "rev" }, { best_params: { span: 30 } }) as never)];
    const query = listQueryOf(new URLSearchParams("q=span=30"));
    expect(shownRows(rows, query).map((item) => item.id)).toEqual(["opt_b"]);
    expect(listAddressOf({ ...query, page: 2 }, "period=30d")).toBe("/research/optimize?period=30d&q=span%3D30&page=2");
    expect(newOptimizeAddress("mom", "opt_a")).toBe("/research/alphas/mom?tab=optimize&from=opt_a");
    expect(newOptimizeAddress("mom")).toBe("/research/alphas/mom?tab=optimize");
    expect(newOptimizeAddress(null, "opt_a")).toBe("/research/optimize/new?from=opt_a");
    expect(newOptimizeAddress()).toBe("/research/optimize");
  });
});
