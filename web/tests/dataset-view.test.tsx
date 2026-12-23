import { readFileSync } from "node:fs";
import { join } from "node:path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { barSeconds, barsOf, dataBarsArgv, dataQueryArgv, dataSqlArgv, startLive } from "../src/api/datasets";
import { dismissJob, useJobs } from "../src/api/jobs";
import { type CliEvent, type Envelope, type Transport, setTransport } from "../src/api/transport";
import type { DatasetDetail } from "../src/design/contract/datasets";
import { I18nBridge } from "../src/i18n";
import { TERMS } from "../src/i18n/terms";
import { translate } from "../src/i18n/translate";
import { I18nProvider } from "../src/lib/i18n";
import { datasetsRoutes } from "../src/routes/datasets";
import { exploreAddress, parseExploreAddress } from "../src/screens/dataset-detail/address";
import { addFilter, draftError, draftFor, requestFilter } from "../src/screens/dataset-detail/filters";
import { legsOf } from "../src/screens/dataset-detail/FactsPanel";
import { datasetTitle } from "../src/screens/datasets/format";
import { emptyTitle } from "../src/screens/dataset-detail/FilterPane";
import { editorText } from "../src/screens/dataset-detail/model";

// The dataset page (S-13, Spec 16 section 18.13) on a fake transport: the header with the kind and the bar size, the
// Venue block and how it was made, Table, Chart and SQL each from its address, a filter as `--filters`, the SQL text in
// the address only when it runs, Cancel, the seven reasons of `data sql`, the loading parts, and a second read.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string, details?: Record<string, unknown>): Envelope => ({
  ok: false,
  schema: "vt.error.v1",
  error: { code, message, ...(details ? { details } : {}) },
});

const COLUMNS = [
  { name: "datetime", dtype: "Datetime(time_unit='ns', time_zone='UTC')" },
  { name: "symbol", dtype: "String" },
  { name: "open", dtype: "Float64" },
  { name: "high", dtype: "Float64" },
  { name: "low", dtype: "Float64" },
  { name: "close", dtype: "Float64" },
  { name: "volume", dtype: "Float64" },
];
const INSTRUMENTS = [
  { name: "BTCUSDT", source: "binance", market: "spot-usdt", vendor_symbol: "BTCUSDT", unit: "USDT", scale: 1 },
  { name: "ETHUSDT", source: "binance", market: "spot-usdt", vendor_symbol: "ETHUSDT", unit: "USDT", scale: 1 },
];
const NO_MARKET = { market_id: null, broker: null, broker_name: null, type: null, listed: [] as string[] };
const FILE = { file: "majors_60m.parquet", size_bytes: 1_840_221, modified: "2026-12-06T09:00:00Z", fingerprint: "vt1:0c63", rows: 8736 };

const detail = (over: Partial<DatasetDetail> & { id: string }): DatasetDetail =>
  ({
    ...FILE, valid: true, problems: [], symbols: ["BTCUSDT", "ETHUSDT"], interval: "60m", start: "2024-01-01T01:00:00Z",
    end: "2024-06-30T00:00:00Z", source: "binance", market: "spot-usdt", refreshable: true, live: false, kind: "venue",
    venues: [{ source: "binance", market: "spot-usdt" }], columns: COLUMNS, instruments: INSTRUMENTS, memory_bytes: 978_432, cached: true,
    recipe: {
      origin: {
        type: "download", request: { start: "2024-01-01T00:00:00Z", end: "2024-06-30T00:00:00Z", symbols: ["BTCUSDT", "ETHUSDT"] },
        legs: [{ source: "binance", market: "spot-usdt", symbols: ["BTCUSDT", "ETHUSDT"], symbol_map: {}, scale: null }], skipped: [], live: false,
      },
      updated: "2026-12-06T09:00:00Z",
    },
    ...NO_MARKET, ...over,
  }) as DatasetDetail;

const MAJORS = detail({ id: "majors_60m" });
const IMPORTED = detail({
  id: "my_import", kind: "import", source: null, market: null, venues: [], interval: "1d", refreshable: false, recipe: null,
  instruments: [{ name: "BTCUSDT", source: null, market: null, vendor_symbol: null, unit: null, scale: null }],
});
const PANEL = detail({
  id: "mixed", kind: "panel", source: "composite", market: "multi", interval: "1d",
  venues: [{ source: "binance", market: "spot-usdt" }, { source: "bybit", market: "spot-usdt" }],
  symbols: ["BTCUSDT_BINANCE", "BTCUSDT_BYBIT"],
  instruments: [
    { name: "BTCUSDT_BINANCE", source: "binance", market: "spot-usdt", vendor_symbol: "BTCUSDT", unit: "USDT", scale: 1 },
    { name: "BTCUSDT_BYBIT", source: "bybit", market: "spot-usdt", vendor_symbol: "BTCUSDT", unit: "USDT", scale: 2 },
  ],
  recipe: {
    origin: {
      type: "download",
      legs: [
        { source: "binance", market: "spot-usdt", symbols: ["BTCUSDT"], symbol_map: { BTCUSDT: "BTCUSDT_BINANCE" }, scale: null },
        { source: "bybit", market: "spot-usdt", symbols: ["BTCUSDT"], symbol_map: { BTCUSDT: "BTCUSDT_BYBIT" }, scale: 2 },
      ],
    },
  },
});
const BROKEN = detail({ id: "broken", valid: false, problems: ["2 rows have high below low", "datetime is not sorted"] });
const SAMPLE = detail({ id: "sample_panel", kind: "sample", source: null, market: null, venues: [], refreshable: false, recipe: null });
const MARKET = detail({
  id: "binance_spot_1d", kind: "market", interval: "1d", market_id: "binance_spot", broker: "binance", broker_name: "Binance", type: "spot",
  symbols: ["BTCUSDT", "ETHUSDT"], listed: ["BTCUSDT", "ETHUSDT", "SOLUSDT"],
});

const listRow = (d: DatasetDetail) => ({ ...d, job: null, state: "downloaded", error: null });
const NOT_DOWNLOADED = {
  ...listRow(detail({ id: "okx_spot_1d", kind: "market", interval: "1d", source: "okx", venues: [{ source: "okx", market: "spot-usdt" }], market_id: "okx_spot", broker: "okx", broker_name: "OKX", type: "spot", listed: ["BTC-USDT", "ETH-USDT"] })),
  file: null, size_bytes: null, modified: null, fingerprint: null, rows: null, start: null, end: null, symbols: [], state: "not_downloaded",
  memory_bytes: null, cached: false, refreshable: false,
};
const DETAILS: DatasetDetail[] = [MAJORS, IMPORTED, PANEL, BROKEN, SAMPLE, MARKET];
const LIST: unknown[] = [...DETAILS.map(listRow), NOT_DOWNLOADED];

const ROWS = Array.from({ length: 50 }, (_, at) => [`2024-01-01T${String(at % 24).padStart(2, "0")}:00:00Z`, "BTCUSDT", 42000 + at, 42100 + at, 41900 + at, 42050 + at, 1500.5]);
const STATS = {
  dataset: "majors_60m", rows: 8736,
  columns: [{ name: "close", dtype: "Float64", nulls: 0, mean: 29561.2, std: 26681.9, min: 2196.4, p25: 10000, median: 25000, p75: 40000, max: 73577.4 }],
  per_symbol: [
    {
      symbol: "BTCUSDT", rows: 4368, start: "2024-01-01T01:00:00Z", end: "2024-06-30T00:00:00Z", first_close: 42283.58, last_close: 62678, min_close: 38706.3,
      max_close: 73577.4, mean_volume: 1530.2, avg_value_traded: 85_680_000, zero_volume_bars: 0, volatility_per_bar: 0.0062, max_drawdown: -0.2165,
      gaps: 0, largest_gap_seconds: 3600, total_return: 0.4823,
    },
  ],
};
const CONFIG = { cache_budget_mb: 500, sql_memory_mb: 256, sql_timeout_s: 10, from: { cache_budget_mb: "default", sql_memory_mb: "default", sql_timeout_s: "default" } };
const SQL_ANSWER = {
  dataset: "majors_60m", sql: "SELECT count(*) AS bars FROM data", columns: [{ name: "bars", type: "BIGINT" }], rows: [[8736]], offset: 0, limit: 100,
  more: false, elapsed_ms: 18, truncated_cells: 0, limits: { timeout_s: 10, memory_mb: 256, max_rows: 1000 },
};

interface Pc {
  calls: string[][];
  streamed: string[][];
  cancelled: number;
  /** Held before `data list` answers. */
  gate: (() => Promise<void>) | null;
  /** Held before the answer of another command (`data query`, `data bars`), by its first two words. */
  hold: Record<string, () => Promise<void>>;
  /** `data query` fails with this message. */
  failQuery: string | null;
  /** What a `data refresh` job streams until it ends. */
  refresh: () => Promise<Envelope>;
  /** How `data sql` ends: an envelope, or a promise of one (a query that runs until it is cancelled). */
  sql: () => Promise<Envelope>;
  /** `data query` answers with this many rows. */
  total: (argv: string[]) => number;
  bars: Record<string, unknown>;
  barsTotal: number;
}

let pc: Pc;
const key = (argv: string[]) => argv.slice(0, 2).join(" ");

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    await pc.hold[key(argv)]?.();
    if (key(argv) === "data list") {
      if (pc.gate) await pc.gate();
      return ok({ items: LIST });
    }
    if (key(argv) === "data show") {
      const found = DETAILS.find((item) => item.id === argv[2]);
      return found ? ok({ ...found, missing: [] }) : fail("DATA_ERROR", `dataset '${argv[2]}' not found`);
    }
    if (key(argv) === "data query") {
      if (pc.failQuery) return fail("DATA_ERROR", pc.failQuery);
      const total = pc.total(argv);
      return ok({ columns: COLUMNS.map((c) => c.name), dtypes: COLUMNS.map((c) => c.dtype), rows: total === 0 ? [] : ROWS, total, offset: 0, limit: 50 });
    }
    if (key(argv) === "data bars") return ok(pc.bars);
    if (key(argv) === "data stats") return ok(STATS);
    if (key(argv) === "config show") return ok(CONFIG);
    return fail("UNEXPECTED", argv.join(" "));
  },
  stream(argv: string[], onEvent: (event: CliEvent) => void) {
    pc.streamed.push(argv);
    onEvent({ event: "start", call_id: "c1" });
    return { cancel: () => void (pc.cancelled += 1), done: key(argv) === "data refresh" ? pc.refresh() : key(argv).startsWith("data live") ? new Promise<Envelope>(() => undefined) : pc.sql() };
  },
};

const bucket = (count: number) => ({
  datetime: Array.from({ length: count }, (_, at) => `2024-01-${String(at + 1).padStart(2, "0")}T00:00:00Z`),
  open: Array.from({ length: count }, (_, at) => 100 + at),
  high: Array.from({ length: count }, (_, at) => 110 + at),
  low: Array.from({ length: count }, (_, at) => 90 + at),
  close: Array.from({ length: count }, (_, at) => 105 + at),
  volume: Array.from({ length: count }, () => 1000),
});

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

function open(address: string, partial: Partial<Pc> = {}) {
  pc = {
    calls: [], streamed: [], cancelled: 0, gate: null, failQuery: null, hold: {}, refresh: async () => ok({ dataset_id: "majors_60m" }), sql: async () => ok(SQL_ANSWER), total: () => 8736, bars: bucket(10), barsTotal: 10, ...partial,
  };
  setTransport(transport);
  router = createMemoryRouter([{ element: <Probe />, children: datasetsRoutes }], { initialEntries: [address] });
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
const sent = (name: string) => pc.calls.filter((argv) => key(argv) === name);
/** Wait until the fake PC has been asked for a command. */
const asked = (name: string, times = 1) => waitFor(() => expect(sent(name).length).toBeGreaterThanOrEqual(times));
const heading = (name: string) => screen.findByRole("heading", { level: 1, name });

beforeEach(() => {
  localStorage.clear();
});

afterEach(async () => {
  cleanup();
  const jobs = renderHook(() => useJobs());
  jobs.result.current.forEach((job) => dismissJob(job.id));
  jobs.unmount();
  setTransport(null);
  vi.restoreAllMocks();
});

describe("the header", () => {
  it("names what it holds and the bar size", async () => {
    open("/research/datasets/majors_60m");
    await heading("majors_60m");
    expect(screen.getByText(/^OHLCV bars, 60m ·/)).toBeInTheDocument();
  });

  it("says the Kind in the facts, and neither a broker nor a market type", async () => {
    open("/research/datasets/binance_spot_1d");
    await heading("binance_spot_1d");
    const kind = screen.getByText("Kind", { selector: "dt, dt *" }).closest("dt") as HTMLElement;
    expect(kind.nextElementSibling).toHaveTextContent("OHLCV");
    expect(screen.queryByText("Broker")).toBeNull();
    expect(screen.queryByText("Market type")).toBeNull();
  });

  it("says Panel for a download of several venues, and lists every venue and instrument", async () => {
    open("/research/datasets/mixed");
    await heading("mixed");
    expect(screen.getByText(/^Panel, 1d ·/)).toBeInTheDocument();
    expect(screen.getByText("A panel of 2 venues: binance spot-usdt, bybit spot-usdt.")).toBeInTheDocument();
    const venue = screen.getByRole("table", { name: "Instruments" });
    const rows = within(venue).getAllByRole("row").map((row) => row.textContent);
    expect(rows.slice(1)).toEqual(["BTCUSDT_BINANCEbinance spot-usdtBTCUSDTUSDT1", "BTCUSDT_BYBITbybit spot-usdtBTCUSDTUSDT2"]);
  });

  it("shows the instruments of a venue: name, venue, vendor symbol, unit and scale", async () => {
    open("/research/datasets/majors_60m");
    await heading("majors_60m");
    const venue = screen.getByRole("table", { name: "Instruments" });
    expect(within(venue).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual(["Name", "Venue", "Vendor symbol", "Unit", "Scale"]);
    expect(within(venue).getAllByRole("row")[1]?.textContent).toBe("BTCUSDT" + "binance spot-usdt" + "BTCUSDT" + "USDT" + "1");
  });

  it("shows how it was made from the recipe's origin, with each leg's symbol names", async () => {
    open("/research/datasets/mixed");
    await heading("mixed");
    const table = screen.getByRole("table", { name: "Sources and symbol names" });
    expect(within(table).getAllByRole("row").map((row) => row.textContent).slice(1)).toEqual([
      "binance / spot-usdtBTCUSDTBTCUSDT_BINANCE-",
      "bybit / spot-usdtBTCUSDTBTCUSDT_BYBIT2",
    ]);
    expect(screen.getByText("Downloaded from a source")).toBeInTheDocument();
  });

  it("says a file without a recipe has none", async () => {
    open("/research/datasets/my_import");
    await heading("my_import");
    expect(screen.getByText(/This file has no recipe/)).toBeInTheDocument();
  });

  it("shows the problems of an invalid dataset above the rows", async () => {
    open("/research/datasets/broken");
    await heading("broken");
    expect(await screen.findByText("This dataset is invalid: 2 problems found")).toBeInTheDocument();
    expect(screen.getByText("2 rows have high below low")).toBeInTheDocument();
    expect(screen.getByText("datetime is not sorted")).toBeInTheDocument();
  });

  it("says a dataset that is gone no longer exists, with the server's words", async () => {
    open("/research/datasets/nothing_here");
    expect(await screen.findByText("This dataset no longer exists")).toBeInTheDocument();
    expect(screen.getByText("dataset 'nothing_here' not found")).toBeInTheDocument();
  });

  it("opens a dataset with no file on Not downloaded yet, with no views", async () => {
    open("/research/datasets/okx_spot_1d");
    expect(await screen.findByText("Not downloaded yet")).toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: "Table" })).toBeNull();
    press("Download");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(sent("data show")).toHaveLength(0);
  });
});

describe("Table", () => {
  it("asks `data query` for the first 50 rows, and says where it is", async () => {
    open("/research/datasets/majors_60m");
    expect(await screen.findByText("Rows 1 to 50 of 8,736.")).toBeInTheDocument();
    expect(sent("data query")[0]).toEqual(["data", "query", "majors_60m", "--offset", "0", "--limit", "50"]);
    expect(screen.getByRole("table", { name: "Rows of the dataset" })).toBeInTheDocument();
  });

  it("reads the columns, symbols, period, filter, sort and page from its address", async () => {
    open("/research/datasets/majors_60m?symbols=BTCUSDT&from=2024-03-01&to=2024-03-31&columns=datetime,close&filter=close:gt:40000&sort=volume&dir=desc&page=2");
    await screen.findByText(/Rows 51 to 100 of 8,736 matching/);
    expect(sent("data query")[0]).toEqual([
      "data", "query", "majors_60m", "--columns", "datetime,close", "--symbols", "BTCUSDT", "--from", "2024-03-01", "--to", "2024-03-31",
      "--filters", '[{"column":"close","op":"gt","value":"40000"}]', "--sort", "volume", "--desc", "--offset", "50", "--limit", "50",
    ]);
  });

  it("turns a filter into `--filters` and keeps it in the address", async () => {
    open("/research/datasets/majors_60m");
    await screen.findByText("Rows 1 to 50 of 8,736.");
    fireEvent.change(screen.getByRole("textbox", { name: "Value" }), { target: { value: "40000" } });
    press("Add filter");
    await waitFor(() => expect(address()).toBe("/research/datasets/majors_60m?filter=close:gt:40000"));
    await waitFor(() => expect(sent("data query")).toHaveLength(2));
    const second = sent("data query")[1] ?? [];
    expect(second[second.indexOf("--filters") + 1]).toBe('[{"column":"close","op":"gt","value":"40000"}]');
    expect(screen.getByText("close above 40,000")).toBeInTheDocument();
  });

  it("refuses a filter whose value is not a number, under the field", async () => {
    open("/research/datasets/majors_60m");
    await screen.findByText("Rows 1 to 50 of 8,736.");
    fireEvent.change(screen.getByRole("textbox", { name: "Value" }), { target: { value: "abc" } });
    press("Add filter");
    expect(await screen.findByText("Write a number, such as 40000.")).toBeInTheDocument();
    expect(address()).toBe("/research/datasets/majors_60m");
  });

  it("sorts by a header and turns the pages, from the first page again after a change", async () => {
    open("/research/datasets/majors_60m");
    await screen.findByText("Rows 1 to 50 of 8,736.");
    press("Next page");
    await waitFor(() => expect(address()).toBe("/research/datasets/majors_60m?page=2"));
    fireEvent.click(await screen.findByRole("button", { name: /^close/ }));
    await waitFor(() => expect(address()).toBe("/research/datasets/majors_60m?sort=close"));
  });

  it("says No rows for a symbol that has none", async () => {
    open("/research/datasets/majors_60m?symbols=SOLUSDT", { total: () => 0 });
    expect(await screen.findByText("No rows for SOLUSDT")).toBeInTheDocument();
    expect(screen.getByText("0 matching rows. The dataset holds 8,736.")).toBeInTheDocument();
  });

  it("says No rows match these filters when the filters are what empties it", async () => {
    open("/research/datasets/majors_60m?filter=close:gt:90000000", { total: () => 0 });
    expect(await screen.findByText("No rows match these filters.")).toBeInTheDocument();
  });

  it("shows the message of a failed read under the filters, which keep what was written, and tries again", async () => {
    open("/research/datasets/majors_60m?filter=nope:gt:1", { failQuery: "column 'nope' is not in the dataset" });
    expect(await screen.findByText("The rows did not load")).toBeInTheDocument();
    expect(screen.getByText("column 'nope' is not in the dataset")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add filter" })).toBeInTheDocument();
    expect(screen.getByText("nope above 1")).toBeInTheDocument();
    pc.failQuery = null;
    press("Try again");
    expect(await screen.findByText(/Rows 1 to 50 of 8,736 matching/)).toBeInTheDocument();
  });
});

describe("Chart", () => {
  it("asks `data bars` for the symbol and the period, and draws the candles", async () => {
    open("/research/datasets/majors_60m?view=chart&symbol=ETHUSDT&from=2024-03-01&to=2024-03-31");
    expect(await screen.findByRole("img", { name: /^ETHUSDT price and volume from/ })).toBeInTheDocument();
    expect(sent("data bars")[0]).toEqual([
      "data", "bars", "majors_60m", "--symbol", "ETHUSDT", "--from", "2024-03-01", "--to", "2024-03-31", "--max-points", "1000",
    ]);
    expect(sent("data query")).toHaveLength(1);
    expect(sent("data query")[0]).toContain("ETHUSDT");
  });

  it("starts on the dataset's first symbol", async () => {
    open("/research/datasets/majors_60m?view=chart");
    expect(await screen.findByRole("img", { name: /^BTCUSDT price and volume from/ })).toBeInTheDocument();
    expect(sent("data bars")[0]).toContain("BTCUSDT");
  });

  it("draws the first picked symbol, switches between the picked ones in tabs, and counts the bars", async () => {
    open("/research/datasets/majors_60m?view=chart&symbols=ETHUSDT%2CBTCUSDT");
    expect(await screen.findByRole("img", { name: /^ETHUSDT price and volume from/ })).toBeInTheDocument();
    expect(screen.getByText("8,736 bars")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "BTCUSDT" }));
    await waitFor(() => expect(address()).toBe("/research/datasets/majors_60m?view=chart&symbols=ETHUSDT,BTCUSDT&symbol=BTCUSDT"));
    expect(await screen.findByRole("img", { name: /^BTCUSDT price and volume from/ })).toBeInTheDocument();
  });

  it("replaces the history entry for a symbol pick, so Back leaves the page", async () => {
    open("/research/datasets/majors_60m?view=chart&symbols=ETHUSDT%2CBTCUSDT");
    fireEvent.click(await screen.findByRole("tab", { name: "BTCUSDT" }));
    await waitFor(() => expect(address()).toMatch(/symbol=BTCUSDT$/));
    expect(router.state.historyAction).toBe("REPLACE");
  });

  it("leaves the bar size as it is in every language", async () => {
    open("/research/datasets/majors_60m?view=chart");
    expect((await screen.findByText("Bar 60m")).closest("[translate=no]")).not.toBeNull();
  });

  it("keeps the symbols picked in the bar when the view changes", async () => {
    open("/research/datasets/majors_60m?symbols=ETHUSDT");
    await screen.findByText(/Rows 1 to 50 of 8,736 matching/);
    fireEvent.click(screen.getByRole("radio", { name: "Chart" }));
    expect(await screen.findByRole("img", { name: /^ETHUSDT price and volume from/ })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "ETHUSDT" })).toBeNull();
  });

  it("says No rows for a symbol the dataset does not hold", async () => {
    open("/research/datasets/majors_60m?view=chart&symbol=XRPUSDT", { bars: { datetime: [], open: [], high: [], low: [], close: [], volume: [] }, total: () => 0 });
    expect(await screen.findByText("No rows for XRPUSDT")).toBeInTheDocument();
  });

  it("keeps Table and Chart as they were when a view is chosen, and writes the view in the address", async () => {
    open("/research/datasets/majors_60m?filter=close:gt:40000");
    await screen.findByText(/Rows 1 to 50 of 8,736 matching/);
    fireEvent.click(screen.getByRole("radio", { name: "Chart" }));
    await waitFor(() => expect(address()).toBe("/research/datasets/majors_60m?view=chart"));
    fireEvent.click(screen.getByRole("radio", { name: "Table" }));
    await waitFor(() => expect(address()).toBe("/research/datasets/majors_60m?filter=close:gt:40000"));
  });
});

describe("SQL", () => {
  it("shows the box's limits from the settings and its starter query, and runs nothing until Run", async () => {
    open("/research/datasets/majors_60m?view=sql");
    expect(await screen.findByText("Read-only. One SELECT over the table data, this dataset only. Up to 10 s and 256 MB.")).toBeInTheDocument();
    expect(sent("config show")).toHaveLength(1);
    expect(pc.streamed).toHaveLength(0);
  });

  it("puts the text in the address when it runs, not at each key", async () => {
    open("/research/datasets/majors_60m?view=sql");
    const editor = await screen.findByRole("textbox", { name: "Query" });
    fireEvent.change(editor, { target: { value: "SELECT count(*) AS bars FROM data" } });
    expect(address()).toBe("/research/datasets/majors_60m?view=sql");
    expect(pc.streamed).toHaveLength(0);
    press("Run");
    await waitFor(() => expect(address()).toBe("/research/datasets/majors_60m?view=sql&sql=SELECT+count%28*%29+AS+bars+FROM+data"));
    expect(await screen.findByText("1 row in 18 ms.")).toBeInTheDocument();
    expect(pc.streamed).toEqual([["data", "sql", "majors_60m", "SELECT count(*) AS bars FROM data", "--offset", "0", "--limit", "100"]]);
    expect(screen.getByRole("table", { name: "Result of the query" })).toBeInTheDocument();
  });

  it("runs with Ctrl+Enter", async () => {
    open("/research/datasets/majors_60m?view=sql");
    const editor = await screen.findByRole("textbox", { name: "Query" });
    fireEvent.change(editor, { target: { value: "SELECT 1" } });
    fireEvent.keyDown(editor, { key: "Enter", ctrlKey: true });
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
  });

  it("runs the query of the address when it opens, and keeps it after a reload of the same address", async () => {
    open("/research/datasets/majors_60m?view=sql&sql=SELECT%20count(*)%20AS%20bars%20FROM%20data");
    expect(await screen.findByText("1 row in 18 ms.")).toBeInTheDocument();
    expect((screen.getByRole("textbox", { name: "Query" }) as HTMLTextAreaElement).value).toBe("SELECT count(*) AS bars FROM data");
  });

  it("sends one `data sql` for a double press on Run", async () => {
    let finish: (envelope: Envelope) => void = () => undefined;
    open("/research/datasets/majors_60m?view=sql", { sql: () => new Promise((resolve) => (finish = resolve)) });
    const editor = await screen.findByRole("textbox", { name: "Query" });
    fireEvent.change(editor, { target: { value: "SELECT 1" } });
    const run = screen.getByRole("button", { name: "Run" });
    fireEvent.click(run);
    fireEvent.click(run);
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    await act(async () => finish(ok(SQL_ANSWER)));
    expect(pc.streamed).toHaveLength(1);
  });

  it("shows Running with Cancel while it runs, and Cancel cancels the running call", async () => {
    open("/research/datasets/majors_60m?view=sql&sql=SELECT%201", { sql: () => new Promise(() => undefined) });
    expect(await screen.findByText("Running...")).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Running the query" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Run" })).toBeDisabled();
    press(/^Cancel/);
    expect(pc.cancelled).toBe(1);
    expect(await screen.findByText("Cancelled. The query was not finished.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Run" })).toBeEnabled();
  });

  it.each([
    ["not_select", "Only one SELECT statement can run here.", "Not run: this view only reads"],
    ["syntax", 'Parser Error: syntax error at or near "FORM"', "The query failed"],
    ["forbidden", "This query reaches outside the dataset. Only the table data can be read.", "Not run: it reads outside the dataset"],
    ["timeout", "The query ran longer than 10 s. Narrow it, or raise the limit in the data settings.", "The query ran too long"],
    ["memory", "The query needed more than 256 MB. Narrow it, or raise the limit in the data settings.", "The query needed too much memory"],
    ["too_long", "The query is longer than 2,000 characters.", "Not run: the query is too long"],
    ["unsupported", "SQL is not available on this system yet.", "Not run: SQL is not available here"],
  ])("shows the refusal `%s` with the engine's words, and keeps the text", async (reason, message, title) => {
    open("/research/datasets/majors_60m?view=sql&sql=SELECT%20oops", { sql: async () => fail("SQL_ERROR", message, { reason, dataset: "majors_60m" }) });
    expect(await screen.findByText(title)).toBeInTheDocument();
    expect(screen.getByText(message)).toBeInTheDocument();
    expect((screen.getByRole("textbox", { name: "Query" }) as HTMLTextAreaElement).value).toBe("SELECT oops");
  });

  it("disables Run on a system where SQL is unsupported, and leaves Table and Chart as they were", async () => {
    open("/research/datasets/majors_60m?view=sql&sql=SELECT%201", { sql: async () => fail("SQL_ERROR", "SQL is not available on this system yet.", { reason: "unsupported" }) });
    expect(await screen.findByText("SQL is not available on this system yet.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Run" })).toBeDisabled();
    fireEvent.keyDown(screen.getByRole("textbox", { name: "Query" }), { key: "Enter", ctrlKey: true });
    expect(pc.streamed).toHaveLength(1);
    fireEvent.click(screen.getByRole("radio", { name: "Chart" }));
    expect(await screen.findByRole("img", { name: /^BTCUSDT price and volume from/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: "Table" }));
    expect(await screen.findByText("Rows 1 to 50 of 8,736.")).toBeInTheDocument();
  });

  it("pages a result by 100 rows", async () => {
    open("/research/datasets/majors_60m?view=sql&sql=SELECT%201", { sql: async () => ok({ ...SQL_ANSWER, more: true }) });
    await screen.findByText(/^Rows 1 to 1 in 18 ms/);
    press("Next page");
    await waitFor(() => expect(address()).toBe("/research/datasets/majors_60m?view=sql&sql=SELECT+1&page=2"));
    await waitFor(() => expect(pc.streamed).toHaveLength(2));
    expect(pc.streamed[1]).toEqual(["data", "sql", "majors_60m", "SELECT 1", "--offset", "100", "--limit", "100"]);
  });
});

describe("the views share the address", () => {
  it("keeps the picked symbols and the period in the SQL address, and a view change replaces the history entry", async () => {
    open("/research/datasets/majors_60m?symbols=BTCUSDT&from=2024-03-01");
    await screen.findByRole("radio", { name: "SQL" });
    fireEvent.click(screen.getByRole("radio", { name: "SQL" }));
    await waitFor(() => expect(address()).toBe("/research/datasets/majors_60m?view=sql&symbols=BTCUSDT&from=2024-03-01"));
    expect(router.state.historyAction).toBe("REPLACE");
    fireEvent.click(screen.getByRole("radio", { name: "Chart" }));
    await waitFor(() => expect(address()).toBe("/research/datasets/majors_60m?view=chart&symbols=BTCUSDT&from=2024-03-01"));
    expect(router.state.historyAction).toBe("REPLACE");
    expect(exploreAddress("x", { ...parseExploreAddress(new URLSearchParams("view=sql&symbols=A,B&to=2024-01-31")), sql: "SELECT 1" })).toBe("/research/datasets/x?view=sql&symbols=A,B&to=2024-01-31&sql=SELECT+1");
  });
});

describe("loading", () => {
  it("draws the dataset as a detail and its rows as a table, with their names, then the page", async () => {
    let release = (): void => undefined;
    open("/research/datasets/majors_60m", { gate: () => new Promise<void>((resolve) => (release = resolve)) });
    expect(screen.getByRole("status", { name: "Loading the dataset" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading the rows" })).toBeInTheDocument();
    await asked("data list");
    await act(async () => release());
    expect(await screen.findByText("Rows 1 to 50 of 8,736.")).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading the dataset" })).toBeNull();
  });

  it("draws the rows as a table while they load, under the filters that are already there", async () => {
    let release = (): void => undefined;
    open("/research/datasets/majors_60m", { hold: { "data query": () => new Promise<void>((resolve) => (release = resolve)) } });
    // The page is there, with its filters, and only the rows are still on their way.
    expect(await screen.findByRole("button", { name: "Add filter" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading the rows" })).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading the dataset" })).toBeNull();
    await asked("data query");
    await act(async () => release());
    expect(await screen.findByText("Rows 1 to 50 of 8,736.")).toBeInTheDocument();
  });

  it("draws the chart while its bars load", async () => {
    let release = (): void => undefined;
    open("/research/datasets/majors_60m?view=chart", { hold: { "data bars": () => new Promise<void>((resolve) => (release = resolve)) } });
    expect(await screen.findByRole("status", { name: "Loading the bars" })).toBeInTheDocument();
    await asked("data bars");
    await act(async () => release());
    expect(await screen.findByRole("img", { name: /^BTCUSDT price and volume from/ })).toBeInTheDocument();
  });

  it("draws the query's result as a table while it runs", async () => {
    open("/research/datasets/majors_60m?view=sql&sql=SELECT%201", { sql: () => new Promise(() => undefined) });
    expect(await screen.findByRole("status", { name: "Running the query" })).toBeInTheDocument();
  });

  it("keeps the rows on the page and says Updating while a filter's answer is on the way", async () => {
    open("/research/datasets/majors_60m");
    await screen.findByText("Rows 1 to 50 of 8,736.");
    let release = (): void => undefined;
    pc.hold["data query"] = () => new Promise<void>((resolve) => (release = resolve));
    fireEvent.change(screen.getByRole("textbox", { name: "Value" }), { target: { value: "40000" } });
    press("Add filter");
    expect(await screen.findByText("Updating", {}, { timeout: 2000 })).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Rows of the dataset" })).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading the rows" })).toBeNull();
    delete pc.hold["data query"];
    await act(async () => release());
    await waitFor(() => expect(screen.queryByText("Updating")).toBeNull());
  });

  it("keeps the dataset on the page and says Updating when an update of it ends and it is read again", async () => {
    let end: (envelope: Envelope) => void = () => undefined;
    open("/research/datasets/majors_60m", { refresh: () => new Promise((resolve) => (end = resolve)) });
    await screen.findByText("Rows 1 to 50 of 8,736.");
    press("Update majors_60m");
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    expect(pc.streamed[0]).toEqual(["data", "refresh", "majors_60m"]);
    let release = (): void => undefined;
    pc.gate = () => new Promise<void>((resolve) => (release = resolve));
    await act(async () => end(ok({ dataset_id: "majors_60m" })));
    expect(await screen.findByText("Updating", {}, { timeout: 2000 })).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Rows of the dataset" })).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading the dataset" })).toBeNull();
    pc.gate = null;
    await act(async () => release());
    await waitFor(() => expect(screen.queryByText("Updating")).toBeNull());
    expect(await screen.findByText(/^majors_60m was updated: 8,736 rows/)).toBeInTheDocument();
  });
});

describe("what holds the page's controls busy", () => {
  const views = () => screen.getByRole("radiogroup", { name: "How to look at the rows" });

  it("keeps the picked view busy until its bars are there, and not for the statistics", async () => {
    let release = (): void => undefined;
    open("/research/datasets/majors_60m", { hold: { "data stats": () => new Promise<void>(() => undefined), "data bars": () => new Promise<void>((resolve) => (release = resolve)) } });
    await screen.findByText("Rows 1 to 50 of 8,736.");
    // The statistics never answer here: nothing waits for them.
    expect(views()).not.toHaveAttribute("aria-busy");
    fireEvent.click(screen.getByRole("radio", { name: "Chart" }));
    await waitFor(() => expect(views()).toHaveAttribute("aria-busy", "true"), { timeout: 3000 });
    await asked("data bars");
    await act(async () => release());
    await waitFor(() => expect(views()).not.toHaveAttribute("aria-busy"), { timeout: 3000 });
  });
});

describe("the coverage bar", () => {
  it("takes its 24 px in the layout, so it never lies over the row above or below", () => {
    const css = readFileSync(join(process.cwd(), "src/design/primitives/coveragebar.module.css"), "utf8");
    const rule = (selector: string) => css.slice(css.indexOf(`${selector} {`), css.indexOf("}", css.indexOf(`${selector} {`)));
    expect(rule(".hit")).toContain("height: var(--target-min)");
    expect(rule(".hit[data-touch]")).toContain("height: var(--target-touch)");
    expect(css).not.toMatch(/margin-block/);
  });
});

describe("a live feed", () => {
  it("marks the dataset Live while the feed of it runs, and not another's", async () => {
    open("/research/datasets/majors_60m");
    await heading("majors_60m");
    expect(screen.queryByText("Live", { exact: true })).toBeNull();
    await act(async () => void startLive("another_dataset"));
    expect(screen.queryByText("Live", { exact: true })).toBeNull();
    await act(async () => void startLive("majors_60m"));
    expect(await screen.findAllByText("Live", { exact: true })).not.toHaveLength(0);
  });
});

describe("the pure parts", () => {
  it("reads and writes an address, leaving a default out", () => {
    const query = new URLSearchParams("view=sql&sql=SELECT%201&page=3&facts=hidden");
    const view = parseExploreAddress(query);
    expect(view).toMatchObject({ view: "sql", sql: "SELECT 1", page: 3, factsHidden: true });
    expect(exploreAddress("a b", view)).toBe("/research/datasets/a%20b?view=sql&sql=SELECT+1&page=3&facts=hidden");
    expect(exploreAddress("x", parseExploreAddress(new URLSearchParams()))).toBe("/research/datasets/x");
    expect(parseExploreAddress(new URLSearchParams("filter=close:gt:4:5&filter=bad&sort=close&dir=desc")).filters).toEqual([{ column: "close", op: "gt", value: "4:5" }]);
  });

  it("writes a filter as `--filters`: a list for `in` and `between`, null with no value", () => {
    expect(requestFilter({ column: "symbol", op: "in", value: "A, B" })).toEqual({ column: "symbol", op: "in", value: ["A", "B"] });
    expect(requestFilter({ column: "close", op: "between", value: "1,2" })).toEqual({ column: "close", op: "between", value: ["1", "2"] });
    expect(requestFilter({ column: "close", op: "is_null", value: "" })).toEqual({ column: "close", op: "is_null", value: null });
    expect(addFilter([{ column: "symbol", op: "in", value: "A" }], { column: "symbol", op: "in", value: "B", attempted: false })).toEqual([{ column: "symbol", op: "in", value: "A,B" }]);
    expect(draftError(COLUMNS, { ...draftFor(COLUMNS, "close"), value: "x" })).toBe("Write a number, such as 40000.");
  });

  it("builds the argv of the three reads", () => {
    expect(dataQueryArgv("d", { columns: [], symbols: [], from: null, to: null, filters: [], sort: null, offset: 0, limit: 50 })).toEqual(["data", "query", "d", "--offset", "0", "--limit", "50"]);
    expect(dataBarsArgv("d", { symbol: "A", from: null, to: null, max_points: 60 })).toEqual(["data", "bars", "d", "--symbol", "A", "--max-points", "60"]);
    expect(dataSqlArgv("d", { sql: "SELECT 1; --", offset: 100, limit: 100 })).toEqual(["data", "sql", "d", "SELECT 1; --", "--offset", "100", "--limit", "100"]);
  });

  it("works out a bucket's first time and count from the bar size", () => {
    expect(barSeconds("60m")).toBe(3600);
    expect(barSeconds("1d")).toBe(86_400);
    expect(barSeconds("weird")).toBeNull();
    // 25 bars of 60 minutes at 10 points: buckets of 3 bars, the last one holding 1.
    const raw = { ...bucket(9) };
    const bars = barsOf(raw, 25, 10, "A", "d", "60m", "USDT");
    expect(bars.points.map((point) => point.bars)).toEqual([3, 3, 3, 3, 3, 3, 3, 3, 1]);
    expect(bars.points[0]).toMatchObject({ t: "2023-12-31T22:00:00Z", t_last: "2024-01-01T00:00:00Z" });
    expect(bars.points[8]).toMatchObject({ t: "2024-01-09T00:00:00Z", t_last: "2024-01-09T00:00:00Z" });
    expect(bars.unit).toBe("USDT");
  });

  it("names the title of an empty table, and the header of a dataset", () => {
    expect(emptyTitle(["A", "B"], false)).toBe("No rows for A, B");
    expect(emptyTitle(["A"], true)).toBe("No rows match these filters.");
    expect(datasetTitle(MAJORS)).toBe("OHLCV bars, 60m");
    expect(datasetTitle(IMPORTED)).toBe("OHLCV bars, 1d");
    expect(datasetTitle(SAMPLE)).toBe("Generated sample, 60m");
  });

  it("reads the legs of an older recipe and of a renamed single-source one", () => {
    expect(legsOf(null)).toEqual([]);
    expect(legsOf({ legs: [{ source: "a", market: "b", symbols: ["X"] }] })).toHaveLength(1);
    expect(legsOf({ source: "binance", market: "spot", symbols: ["BTCUSDT"], symbol_map: { BTCUSDT: "BTC" } })).toEqual([
      { source: "binance", market: "spot", symbols: ["BTCUSDT"], symbol_map: { BTCUSDT: "BTC" } },
    ]);
  });

  it("starts the editor on what was typed over this address, else the query that ran, else a first query", () => {
    expect(editorText({ typed: { from: "a", text: "b" } }, "a", "s")).toBe("b");
    expect(editorText({ typed: { from: "x", text: "b" } }, "a", "s")).toBe("a");
    expect(editorText({ typed: null }, "", "s")).toBe("s");
  });
});


// ---- Vietnamese ---------------------------------------------------------------------------------

const PHRASES = [...TERMS].sort((a, b) => b.length - a.length).map((term) => new RegExp(`(?<![\\p{L}\\p{N}_-])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_-])`, "giu"));

/** The texts of the page with no Vietnamese entry: terms, numbers and data are exempt, as in `i18n-coverage.test.ts`. */
function untranslated(root: ParentNode): string[] {
  const found = new Set<string>();
  const walker = document.createTreeWalker(root as Node, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = (node.textContent ?? "").replace(/\s+/g, " ").trim();
    if (text !== "" && !node.parentElement?.closest("[translate=no], script, style")) found.add(text);
  }
  for (const element of root.querySelectorAll<HTMLElement>("*")) {
    if (element.closest("[translate=no]")) continue;
    for (const name of ["aria-label", "title", "placeholder", "alt", "data-label"]) {
      const value = element.getAttribute(name)?.trim();
      if (value) found.add(value);
    }
  }
  const exempt = (text: string) => !/\p{L}/u.test(PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text));
  // Data is shown as it is: ids, symbols, columns, the file and its fingerprint, the venue and the address of the probe.
  // The symbol picker names itself from parts that have entries ("All symbols, Symbols"); the bar size, the chart's
  // spans (1D, 1W) and Fit stay as they are in Vietnamese.
  const data = /^((All symbols|\d+ symbols?), Symbols$|Bar \d+[mhd]$|1[DW]$|Fit$|\/research\/datasets\/|majors_60m|mixed|broken|my_import|okx_spot_1d|vt1:|[A-Z]+USDT|symbol [A-Z]+USDT|(Panel: )?(binance|bybit|okx)\b|(binance|bybit) \/ |(open|high|low|close|volume|datetime|symbol)$|Float64$|String$|SELECT |\d+ rows have |datetime is not |(File|Fingerprint|Max|Panel|Query|Datetime \(ns, UTC\))$|\d+[mhdKM]?$)/;
  return [...found].filter((text) => !exempt(text) && !data.test(text) && translate(text, "vi") === text).sort();
}

describe("Vietnamese", () => {
  it.each([
    ["Table", "/research/datasets/majors_60m"],
    ["Chart", "/research/datasets/majors_60m?view=chart"],
    ["SQL", "/research/datasets/majors_60m?view=sql"],
    ["a panel", "/research/datasets/mixed"],
    ["an import", "/research/datasets/my_import"],
    ["a file with problems", "/research/datasets/broken"],
    ["a market not downloaded", "/research/datasets/okx_spot_1d"],
  ])("has an entry for every text of the page: %s", async (_name, at) => {
    open(at);
    await waitFor(() => expect(screen.queryByRole("status", { name: /^Loading/ })).toBeNull());
    await waitFor(() => expect(screen.queryByRole("heading", { level: 1 })).not.toBeNull());
    if (at.endsWith("view=sql")) {
      press("Run");
      await screen.findByText("1 row in 18 ms.");
    }
    await new Promise((done) => setTimeout(done, 100));
    expect(untranslated(document.body)).toEqual([]);
  });

  const refused = (reason: string) => ({ sql: async () => fail("SQL_ERROR", "A message of the engine.", { reason, dataset: "majors_60m" }) });
  it.each([
    ["not_select", "Not run: this view only reads"],
    ["syntax", "The query failed"],
    ["forbidden", "Not run: it reads outside the dataset"],
    ["timeout", "The query ran too long"],
    ["memory", "The query needed too much memory"],
    ["too_long", "Not run: the query is too long"],
    ["unsupported", "Not run: SQL is not available here"],
  ])("has an entry for the title of the refusal `%s`", async (reason, title) => {
    open("/research/datasets/majors_60m?view=sql&sql=SELECT%20oops", refused(reason));
    await screen.findByText(title);
    expect(untranslated(document.body).filter((text) => text !== "A message of the engine.")).toEqual([]);
  });

  it.each([
    ["no rows for a symbol", "/research/datasets/majors_60m?symbols=SOLUSDT", { total: (): number => 0 }, "No rows for SOLUSDT"],
    ["no rows on the chart", "/research/datasets/majors_60m?view=chart&symbol=XRPUSDT", { bars: { datetime: [], open: [], high: [], low: [], close: [], volume: [] }, total: (): number => 0 }, "No rows for XRPUSDT"],
  ])("has an entry for every text of the page with %s", async (_name, at, partial, text) => {
    open(at, partial as Partial<Pc>);
    await screen.findByText(text);
    expect(untranslated(document.body)).toEqual([]);
  });
});
