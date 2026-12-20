import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { I18nBridge } from "../src/i18n";
import { I18nProvider } from "../src/lib/i18n";
import { alphasRoutes } from "../src/routes/alphas";
import { alphasAddressOf, alphasPlaceOf } from "../src/screens/alphas/address";
import { createAlphasApi, createUniverseApi, libraryRowOf } from "../src/screens/alphas/client";
import { LIBRARY_REREAD_MS } from "../src/screens/alphas/Alphas";
import { initialAlphasModel, visibleRows } from "../src/screens/alphas/alphasModel";

// The Alpha library (S-04) and an alpha's detail (S-05, Spec 16 sections 18.4 and 18.5) on a fake PC: the rows of
// `alphas library` with the metrics of each alpha's latest run, the search and the sort in the address, the data line of
// an alpha with a universe, the addresses of today (`?tab=pool`, `?open=<name>`), the detail's sources and its empty
// state, Add to pool, and the loading parts.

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
const NO_LINE = { total_return: null, sharpe_ratio: null, max_drawdown: null, fee_rate: null, turnover: null, win_rate: null, round_trips: null, cagr: null, trades: 0 };

const UNIVERSE = {
  bar: "1d",
  markets: ["binance_spot", "bybit_spot"],
  filter: { search: "", categories: [], top: 2, min_value: null },
  include: [],
  exclude: [],
};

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

const LIBRARY = [
  row("mom_demo"),
  row("rev_demo", { metrics: { ...LINE, sharpe_ratio: 0.88, total_return: 0.0921 }, best_sharpe: 0.88 }),
  row("nulls_demo", { metrics: NO_LINE, best_sharpe: null }),
  row("fresh_demo", { runs: 0, succeeded: 0, metrics: null, metrics_run: null, last_run: null, best_sharpe: null, datasets: [], profiles: [] }),
  row("uni_demo", { data: { universe: UNIVERSE } }),
  row("broken_demo", { error: "SyntaxError: line 12", metrics: null, metrics_run: null, runs: 0, succeeded: 0, params: [], source_hash: null, last_run: null, best_sharpe: null }),
];

const SHOW = (name: string, over: Record<string, unknown> = {}) => ({
  name,
  description: `${name} description`,
  file: `${name}.py`,
  source_hash: "96786eea6d99ed9c",
  data: null,
  lookback: 24,
  tags: ["momentum"],
  params: [
    { name: "lookback", type: "int", default: 24, choices: null },
    { name: "mode", type: "str", default: "fast", choices: ["fast", "slow"] },
  ],
  universe: null,
  ...over,
});

const run = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  kind: "backtest",
  alpha: "mom_demo",
  source_hash: "96786eea6d99ed9c",
  dataset: "sample_panel",
  profile: "binance_spot",
  state: "succeeded",
  created: "2026-12-06T04:59:14Z",
  duration_ms: 160,
  error: null,
  dataset_fingerprint: "0c632e6881ecf70c",
  request: {},
  metrics: LINE,
  diagnostics: null,
  events: null,
  book: null,
  ...over,
});

const MARKETS = [
  {
    id: "binance_spot",
    broker: "binance",
    broker_name: "Binance",
    type: "spot",
    currency: "USDT",
    symbols: [
      { symbol: "BTCUSDT", name: "Bitcoin", category: null, rank: 1, value_per_day: 9_000_000 },
      { symbol: "ETHUSDT", name: "Ether", category: null, rank: 2, value_per_day: 5_000_000 },
    ],
    default_count: 2,
    added: [],
    removed: [],
    changed: null,
    downloaded: { "1d": ["BTCUSDT", "ETHUSDT"], "1m": [] },
  },
  {
    id: "bybit_spot",
    broker: "bybit",
    broker_name: "Bybit",
    type: "spot",
    currency: "USDT",
    symbols: [
      { symbol: "BTCUSDT", name: "Bitcoin", category: null, rank: 1, value_per_day: 8_000_000 },
      { symbol: "TONUSDT", name: "Toncoin", category: null, rank: 2, value_per_day: null },
    ],
    default_count: 2,
    added: [],
    removed: [],
    changed: null,
    downloaded: { "1d": [], "1m": [] },
  },
];

interface Pc {
  library: Record<string, unknown>[];
  runs: ReturnType<typeof run>[];
  shows: Record<string, Record<string, unknown>>;
  calls: string[][];
  fails: Record<string, Envelope>;
  autoEval: boolean;
  /** Holds the answer of a command until it is released: the read that is on its way. */
  gates: Record<string, () => Promise<void>>;
}

let pc: Pc;
const key = (argv: string[]) => argv.slice(0, 2).join(" ");
const callsOf = (name: string) => pc.calls.filter((argv) => key(argv) === name);

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    const k = key(argv);
    const gate = pc.gates[k];
    if (gate) await gate();
    const failed = pc.fails[k];
    if (failed) return failed;
    if (k === "alphas library") return ok({ items: pc.library });
    if (k === "alphas auto-eval") return ok({ enabled: pc.autoEval });
    if (k === "alphas show") {
      const shown = pc.shows[argv[2] ?? ""];
      return shown ? ok(shown) : fail("ALPHA_NOT_FOUND", `no alpha named '${argv[2]}'`);
    }
    if (k === "alphas source") return ok({ name: argv[2], path: `alphas/${argv[2]}.py`, etag: "96786eea6d99ed9c", source: `@register_alpha(...)\ndef ${argv[2]}(df, lookback=24):\n    return df["close"]` });
    if (k === "runs list") {
      const rows = pc.runs.filter((r) => r.alpha === argv[argv.indexOf("--alpha") + 1]);
      return ok({ total: rows.length, page: 1, page_size: 20, items: rows.slice(0, 20) });
    }
    if (k === "runs series") return ok({ datetime: ["2024-01-02T00:00:00Z", "2024-02-01T00:00:00Z", "2024-03-01T00:00:00Z"], equity: [10000, 10400, 11834], drawdown: [0, -0.02, 0] });
    if (k === "profiles list") return ok({ items: [{ id: "binance_spot", valid: true, profile: { currency: "USDT" } }] });
    if (k === "data markets") return ok({ items: MARKETS });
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

function open(address = "/research/alphas", over: Partial<Pc> = {}) {
  pc = {
    library: LIBRARY,
    runs: [run("r_67341871"), run("r_5d1c2b3a", { metrics: { ...LINE, sharpe_ratio: 0.5, total_return: -0.04 } }), run("r_failed00", { state: "failed", metrics: null })],
    shows: Object.fromEntries(LIBRARY.map((r) => [r.name as string, SHOW(r.name as string, r.name === "uni_demo" ? { universe: UNIVERSE, data: { universe: UNIVERSE } } : {})])),
    calls: [],
    fails: {},
    autoEval: false,
    gates: {},
    ...over,
  };
  setTransport(transport);
  const list = alphasRoutes.filter((route) => route.path === "/research/alphas");
  router = createMemoryRouter(
    [
      {
        element: <Probe />,
        children: [...list, { path: "/research/alphas/:name", element: <p>the studio</p> }, { path: "/research/runs/:id", element: <p>a run</p> }, { path: "/research/datasets", element: <p>the datasets</p> }, { path: "*", element: <p>another page</p> }],
      },
    ],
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

/** The text of a cell with its non-breaking spaces as plain ones. */
const text = (value: string | null) => (value ?? "").replace(/[  ]/g, " ");
const address = () => screen.getByTestId("address").textContent;
const table = () => screen.findByRole("table", { name: "Alphas" });
const rowOf = async (name: string) => within(await table()).getByRole("button", { name: `Open alpha ${name}` }).closest("tr") as HTMLElement;
const cells = (line: HTMLElement) => [...line.querySelectorAll("td")].map((cell) => text(cell.textContent));
const dialog = () => screen.findByRole("dialog");

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("the library and the metrics of each latest run", () => {
  it("reads `alphas library` once and draws every alpha, the ones that do not load too", async () => {
    open();
    await table();
    // The period of the address (the last 7 days unless it says otherwise): each row holds the runs inside it.
    const [first] = callsOf("alphas library");
    expect(first?.slice(0, 3)).toEqual(["alphas", "library", "--since"]);
    expect(first?.[3]).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/);
    expect(first).toHaveLength(4);
    for (const name of ["mom_demo", "rev_demo", "nulls_demo", "fresh_demo", "uni_demo", "broken_demo"]) {
      expect(screen.getByText(name)).toBeInTheDocument();
    }
    expect(screen.getByText(/^6 alphas, 4 with a backtest\. Runs of the last 7 days\./)).toBeInTheDocument();
  });

  it("shows the five items of the metrics line of the latest run, and a dash for a null, never 0", async () => {
    open();
    const full = cells(await rowOf("mom_demo"));
    const at = full.indexOf("+18.3 %");
    expect(full.slice(at, at + 5)).toEqual(["+18.3 %", "1.42", "-9.1 %", "0.42 % / 12.3x", "54 % of 132"]);
    const nulls = await rowOf("nulls_demo");
    const empty = cells(nulls);
    expect(empty.slice(at, at + 5)).toEqual(["-", "-", "-", "- / -", "-"]);
    // A dash says why on hover.
    expect(within(nulls).getAllByTitle("No trades").length).toBeGreaterThan(0);
  });

  it("says No backtest for an alpha with none, and puts the load error of a file in place of its numbers", async () => {
    open();
    const none = await rowOf("fresh_demo");
    expect(within(none).getByText("No backtest")).toBeInTheDocument();
    const broken = await rowOf("broken_demo");
    expect(within(broken).getAllByText("SyntaxError: line 12").length).toBeGreaterThan(0);
    expect(within(broken).getByText("Does not load")).toBeInTheDocument();
    // The load error is listed at the top as well.
    expect(screen.getByText("1 alpha does not load")).toBeInTheDocument();
  });

  it("shows the data line of an alpha with a universe, and none for an alpha over instruments", async () => {
    open();
    expect(cells(await rowOf("uni_demo"))).toContain("binance_spot_1d +1");
    const plain = cells(await rowOf("mom_demo"));
    expect(plain.some((cell) => cell.includes("_1d"))).toBe(false);
    expect(plain).toContain("-");
  });

  it("shapes a row of `alphas library`: the universe from `data`, and no lookback or tags, which it does not serve", () => {
    const shaped = libraryRowOf(row("uni_demo", { data: { universe: UNIVERSE } }) as never);
    expect(shaped.universe).toEqual(UNIVERSE);
    expect(shaped.lookback).toBeNull();
    expect(shaped.tags).toEqual([]);
    expect(libraryRowOf(row("mom_demo", { data: { instruments: ["BTCUSDT"] } }) as never).universe).toBeNull();
    expect(libraryRowOf(row("mom_demo") as never).universe).toBeNull();
  });

  it("says No alphas with a way to New alpha when the library is empty", async () => {
    open("/research/alphas", { library: [] });
    expect(await screen.findByText("No alphas")).toBeInTheDocument();
    fireEvent.click(within(screen.getByText("No alphas").closest("div") as HTMLElement).getByRole("button", { name: "New alpha" }));
    expect(await screen.findByText("the studio")).toBeInTheDocument();
  });

  it("says so, with Try again, when the library does not load", async () => {
    open("/research/alphas", { fails: { "alphas library": fail("STORE_ERROR", "the PC says no") } });
    expect(await screen.findByText("The alphas did not load")).toBeInTheDocument();
    expect(screen.getByText("the PC says no")).toBeInTheDocument();
    pc.fails = {};
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await table();
  });
});

describe("search and sort live in the address", () => {
  it("writes a search to the address, narrows the rows and counts them", async () => {
    open();
    await table();
    fireEvent.change(screen.getByRole("searchbox", { name: "Search alphas" }), { target: { value: "rev" } });
    await waitFor(() => expect(address()).toBe("/research/alphas?q=rev"), { timeout: 4000 });
    expect(screen.queryByText("mom_demo")).toBeNull();
    expect(screen.getByText("rev_demo")).toBeInTheDocument();
    expect(screen.getByText(/^1 of 6 alphas match, 4 with a backtest\./)).toBeInTheDocument();
  });

  it("sorts by a column, turns it on a second press, and leaves the default out of the address", async () => {
    open();
    const region = await table();
    fireEvent.click(within(region).getByRole("button", { name: /^Sharpe/ }));
    await waitFor(() => expect(address()).toBe("/research/alphas?sort=sharpe_ratio&dir=desc"), { timeout: 4000 });
    const names = () => [...region.querySelectorAll("tbody tr")].map((line) => line.querySelector("th button")?.textContent);
    expect(names().slice(0, 2)).toEqual(["mom_demo", "uni_demo"]);
    fireEvent.click(within(region).getByRole("button", { name: /^Sharpe/ }));
    await waitFor(() => expect(address()).toBe("/research/alphas?sort=sharpe_ratio"), { timeout: 4000 });
    fireEvent.click(within(region).getByRole("button", { name: /^Alpha/ }));
    await waitFor(() => expect(address()).toBe("/research/alphas"), { timeout: 4000 });
  });

  it("opens an address with a search and a sort as it was, and keeps an alpha with no backtest last either way", async () => {
    open("/research/alphas?q=demo&sort=total_return&dir=desc");
    const region = await table();
    expect((screen.getByRole("searchbox", { name: "Search alphas" }) as HTMLInputElement).value).toBe("demo");
    const names = [...region.querySelectorAll("tbody tr")].map((line) => line.querySelector("th button")?.textContent);
    expect(names).toEqual(["mom_demo", "uni_demo", "rev_demo", "broken_demo", "fresh_demo", "nulls_demo"]);
  });

  it("reads and writes the view in the address without a mock: the place and the address of the model agree", () => {
    const place = alphasPlaceOf(new URLSearchParams("q=a&sort=runs&dir=desc&view=pool&pool=x,y&alpha=z"));
    expect(place).toEqual({
      query: "a",
      sort: { key: "runs", asc: false },
      tab: "pool",
      open: "z",
      pool: ["x", "y"],
      state: null,
      tags: [],
      page: 1,
      size: 20,
      period: { kind: "quick", id: "7d" },
    });
    expect(alphasAddressOf(place)).toBe("/research/alphas?q=a&sort=runs&dir=desc&view=pool&pool=x,y&alpha=z");
    expect(alphasAddressOf(initialAlphasModel())).toBe("/research/alphas");
    const items = LIBRARY.map((r) => libraryRowOf(r as never));
    expect(visibleRows(items, initialAlphasModel({ sort: { key: "sharpe_ratio", asc: true } })).rows.at(-1)?.name).toBe("nulls_demo");
  });
});

describe("the addresses of today", () => {
  it("lands `?tab=pool` on `?view=pool`, keeping the pool", async () => {
    open("/research/alphas?tab=pool&pool=mom_demo,rev_demo");
    await waitFor(() => expect(address()).toBe("/research/alphas?pool=mom_demo,rev_demo&view=pool"));
  });

  it("opens the detail of `?open=<name>` over the library", async () => {
    open("/research/alphas?open=mom_demo");
    const box = await dialog();
    expect(within(box).getByText("mom_demo")).toBeInTheDocument();
    expect(await within(box).findByText("Latest backtest")).toBeInTheDocument();
    await table();
  });

  it("opens the page of the alpha a row opens, on the PC", async () => {
    open();
    await table();
    fireEvent.click(screen.getByRole("button", { name: /Open alpha mom_demo/ }));
    await waitFor(() => expect(address()).toBe("/research/alphas/mom_demo"), { timeout: 4000 });
    expect(await screen.findByText("the studio")).toBeInTheDocument();
  });

  it("takes `open=` away when the dialog of an old link closes", async () => {
    open("/research/alphas?open=mom_demo");
    await dialog();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() => expect(address()).toBe("/research/alphas"), { timeout: 4000 });
  });
});

describe("ticking alphas for the pool", () => {
  it("puts the ticked names in the address and says how many are ticked", async () => {
    open();
    await table();
    fireEvent.click(screen.getByRole("checkbox", { name: "Tick alpha mom_demo for the pool" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Tick alpha rev_demo for the pool" }));
    await waitFor(() => expect(address()).toBe("/research/alphas?pool=mom_demo,rev_demo"), { timeout: 4000 });
    const ticked = screen.getByRole("toolbar", { name: "Selected rows" });
    expect(within(ticked).getByText("2 selected")).toBeInTheDocument();
    expect(within(ticked).getByText("Ticked for the pool, at most 40.")).toBeInTheDocument();
    fireEvent.click(within(ticked).getByRole("button", { name: /^Clear/ }));
    await waitFor(() => expect(address()).toBe("/research/alphas"), { timeout: 4000 });
  });

  it("remembers the pool for the next visit, as built", async () => {
    const first = open("/research/alphas");
    await table();
    fireEvent.click(screen.getByRole("checkbox", { name: "Tick alpha mom_demo for the pool" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Tick alpha rev_demo for the pool" }));
    await waitFor(() => expect(localStorage.getItem("vt-pool")).toBe("mom_demo,rev_demo"), { timeout: 4000 });
    first.unmount();
    open("/research/alphas");
    await waitFor(() => expect(address()).toBe("/research/alphas?pool=mom_demo,rev_demo"));
  });
});

describe("the detail of an alpha", () => {
  it("reads its five sources: show, source, the last 20 runs, the equity of the latest run and the currency of its profile", async () => {
    open("/research/alphas?open=mom_demo");
    const box = await dialog();
    await within(box).findByText("Latest backtest");
    expect(callsOf("alphas show")).toEqual([["alphas", "show", "mom_demo"]]);
    expect(callsOf("alphas source")).toEqual([["alphas", "source", "mom_demo"]]);
    expect(callsOf("runs list")).toEqual([["runs", "list", "--alpha", "mom_demo", "--page-size", "20"]]);
    expect(callsOf("runs series")).toEqual([["runs", "series", "r_67341871", "--what", "equity", "--max-points", "300"]]);
    expect(callsOf("profiles list").length).toBe(1);
    // An alpha over instruments reads no symbol list.
    expect(callsOf("data markets")).toEqual([]);
  });

  it("takes the latest backtest, not a newer optimization whose figures are empty", async () => {
    const optimization = run("r_opt00001", { kind: "optimization", metrics: { ...LINE, total_return: null, sharpe_ratio: null, max_drawdown: null } });
    open("/research/alphas?open=mom_demo", { runs: [optimization, run("r_67341871")] });
    const box = await dialog();
    expect(await within(box).findByRole("button", { name: "Open run r_67341871" })).toBeInTheDocument();
    expect(callsOf("runs series")).toEqual([["runs", "series", "r_67341871", "--what", "equity", "--max-points", "300"]]);
  });

  it("shows the description, the parameters, the source, the latest metrics and the last runs", async () => {
    open("/research/alphas?open=mom_demo");
    const box = await dialog();
    expect(await within(box).findByText("mom_demo description")).toBeInTheDocument();
    const parameters = within(box).getByRole("region", { name: "Parameters" });
    expect(cells(within(parameters).getByText("mode").closest("tr") as HTMLElement)).toEqual(["mode", "str", '"fast"', '"fast", "slow"']);
    expect(within(box).getByRole("button", { name: "Open run r_67341871" })).toBeInTheDocument();
    expect(within(box).getByText("3 runs, newest first.")).toBeInTheDocument();
    const runs = within(box).getByRole("region", { name: "Runs of mom_demo" });
    expect(within(runs).getByText("Failed")).toBeInTheDocument();
    expect(cells(within(runs).getByText("r_5d1c2b3a").closest("tr") as HTMLElement).slice(1, 4)).toEqual(["Succeeded", "-4.00 %", "0.50"]);
    expect(within(box).getByText(/register_alpha/)).toBeInTheDocument();
    expect(within(box).getByRole("img", { name: /Equity/ })).toBeInTheDocument();
  });

  it("says No backtest of this alpha yet, with Open in Studio, when it has no run", async () => {
    open("/research/alphas?open=fresh_demo", { runs: [] });
    const box = await dialog();
    expect(await within(box).findByText("No backtest of this alpha yet")).toBeInTheDocument();
    expect(callsOf("runs series")).toEqual([]);
    const empty = within(box).getByText("No backtest of this alpha yet").closest("div") as HTMLElement;
    fireEvent.click(within(empty).getByRole("button", { name: "Open in Studio" }));
    await waitFor(() => expect(address()).toBe("/research/alphas/fresh_demo?tab=code"));
  });

  it("puts the alpha in the pool address with Add to pool, and takes it out with Remove from pool", async () => {
    open("/research/alphas?open=mom_demo");
    const box = await dialog();
    await within(box).findByText("Latest backtest");
    fireEvent.click(within(box).getByRole("button", { name: "Add to pool" }));
    await waitFor(() => expect(address()).toBe("/research/alphas?pool=mom_demo&open=mom_demo"), { timeout: 4000 });
    fireEvent.click(await within(box).findByRole("button", { name: "Remove from pool" }));
    await waitFor(() => expect(address()).toBe("/research/alphas?open=mom_demo"), { timeout: 4000 });
  });

  it("opens a run and the runs of the alpha", async () => {
    open("/research/alphas?open=mom_demo");
    const box = await dialog();
    fireEvent.click(await within(box).findByRole("button", { name: "Open run r_67341871" }));
    await waitFor(() => expect(address()).toBe("/research/runs/r_67341871"));
  });

  it("says there is no such alpha, with a way back", async () => {
    open("/research/alphas?open=gone_demo");
    const box = await dialog();
    expect(await within(box).findByText("There is no alpha named gone_demo")).toBeInTheDocument();
    fireEvent.click(within(box).getByRole("button", { name: "Back to the library" }));
    await waitFor(() => expect(address()).toBe("/research/alphas"), { timeout: 4000 });
  });

  it("names the data of an alpha with a universe and sends a missing dataset to the datasets list", async () => {
    open("/research/alphas?open=uni_demo");
    const box = await dialog();
    expect(await within(box).findByText("binance_spot_1d, bybit_spot_1d")).toBeInTheDocument();
    expect(callsOf("data markets")).toEqual([["data", "markets", "list"]]);
    // top 2 of each market: BTC, ETH on Binance (held) and BTC, TON on Bybit (the dataset is not downloaded).
    expect(await within(box).findByText("2 symbols are not downloaded")).toBeInTheDocument();
    fireEvent.click(within(box).getByRole("button", { name: "Download bybit_spot_1d" }));
    await waitFor(() => expect(address()).toBe("/research/datasets?q=bybit_spot_1d"));
  });

  it("keeps the detail whole when the symbol lists do not load", async () => {
    open("/research/alphas?open=uni_demo", { fails: { "data markets": fail("NETWORK_ERROR", "no network") } });
    const box = await dialog();
    expect(await within(box).findByText("Latest backtest")).toBeInTheDocument();
    expect(within(box).queryByText(/not downloaded/)).toBeNull();
  });
});

describe("loading, updating and errors", () => {
  it("draws the loading parts of the library with their names on the first read, then the rows", async () => {
    let release = (): void => undefined;
    open("/research/alphas", { gates: { "alphas library": () => new Promise<void>((resolve) => (release = resolve)) } });
    const busy = await screen.findByRole("table", { name: "Alphas" });
    expect(busy).toHaveAttribute("aria-busy", "true");
    expect(screen.getByText("Loading the alphas")).toBeInTheDocument();
    release();
    await waitFor(() => expect(screen.getByRole("table", { name: "Alphas" })).not.toHaveAttribute("aria-busy"));
    expect(screen.getByRole("button", { name: "Open alpha mom_demo" })).toBeInTheDocument();
  });

  it("draws the detail's figures and chart as loading parts with their names, then the alpha", async () => {
    let release = (): void => undefined;
    open("/research/alphas?open=mom_demo", { gates: { "alphas show": () => new Promise<void>((resolve) => (release = resolve)) } });
    const box = await dialog();
    expect(await within(box).findByRole("status", { name: "Loading mom_demo" })).toBeInTheDocument();
    expect(within(box).getByRole("status", { name: "Loading the chart" })).toBeInTheDocument();
    release();
    expect(await within(box).findByText("Latest backtest")).toBeInTheDocument();
    expect(within(box).queryByRole("status", { name: "Loading mom_demo" })).toBeNull();
  });

  it("reads the library again by itself, keeps its rows and shows no Updating mark", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date"], shouldAdvanceTime: true });
    open();
    await table();
    const reads = () => callsOf("alphas library").length;
    const first = reads();
    let release = (): void => undefined;
    pc.gates = { "alphas library": () => new Promise<void>((resolve) => (release = resolve)) };
    pc.library = [...LIBRARY, row("late_demo")];
    await act(async () => void (await vi.advanceTimersByTimeAsync(LIBRARY_REREAD_MS + 500)));
    await waitFor(() => expect(reads()).toBe(first + 1));
    // While the read is out the rows stay, with no loading part and no mark.
    await act(async () => void (await vi.advanceTimersByTimeAsync(1_000)));
    expect(screen.getByText("mom_demo")).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading the alphas" })).toBeNull();
    expect(screen.queryByText("Updating")).toBeNull();
    pc.gates = {};
    await act(async () => release());
    expect(await screen.findByText("late_demo")).toBeInTheDocument();
  });
});

describe("the adapter", () => {
  it("reads the auto-evaluation switch with the library and sends it", async () => {
    open();
    await table();
    const api = createAlphasApi();
    pc.autoEval = true;
    expect((await api.library()).auto_eval).toBe(true);
    expect(callsOf("alphas auto-eval").length).toBeGreaterThan(0);
  });

  it("shows the library without the switch when it cannot be read", async () => {
    open("/research/alphas", { fails: { "alphas auto-eval": fail("CONFIG_ERROR", "no") } });
    await table();
    expect((await createAlphasApi().library()).auto_eval).toBe(false);
  });

  it("reads the lists of the markets from `data markets list`", async () => {
    open();
    await table();
    const markets = await createUniverseApi().markets();
    expect(markets.map((market) => market.id)).toEqual(["binance_spot", "bybit_spot"]);
  });
});
