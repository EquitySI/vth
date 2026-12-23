import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { downloadArgv } from "../src/api/commands";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { I18nProvider, LOCALE_KEY, type Locale } from "../src/lib/i18n";
import { DatasetView } from "../src/pages/DatasetView";
import { Datasets } from "../src/pages/Datasets";

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail: Envelope = { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };

const market = (id: string, name: string, intervals: string[], default_scale: number | null = null) => ({
  id, name, intervals, default_scale, description: `${name} market`, currency: "USDT", domestic: false, kind: "crypto",
  profile: null, suffix: "", timezone: "UTC", tradable: true,
});
const SOURCES = [
  { id: "binance", name: "Binance", description: "", notes: [], markets: [market("spot", "Spot", ["1d", "1h"])] },
  { id: "bybit", name: "Bybit", description: "", notes: [], markets: [market("spot", "Spot", ["1d", "1h"])] },
  { id: "hyperliquid", name: "Hyperliquid", description: "", notes: [], markets: [market("perp", "Perpetual", ["1h"])] },
];
const symbol = (s: string) => ({ symbol: s, name: s, exchange: "x", kind: "crypto", tradable: true });
const SYMBOLS: Record<string, string[]> = { binance: ["BTCUSDT", "ETHUSDT"], bybit: ["BTCUSDT"], hyperliquid: ["BTC"] };

const COMPOSITE = {
  id: "majors", file: "majors.parquet", rows: 2000, symbols: ["BTCUSDT_BINANCE", "BTCUSDT_BYBIT"], interval: "1d",
  start: "2024-01-01T00:00:00Z", end: "2026-01-01T00:00:00Z", valid: true, problems: [], refreshable: true, live: false,
  source: "composite", market: "multi",
  // what `data list --all` adds (Spec 27 sections 10.6, 14.1 and 15.5)
  kind: "panel", venues: [{ source: "binance", market: "spot" }, { source: "bybit", market: "spot" }], job: null,
  state: "downloaded", memory_bytes: 224000, cached: false, error: null,
  market_id: null, broker: null, broker_name: null, type: null, listed: [],
};
const SINGLE = {
  ...COMPOSITE, id: "btc_1d", symbols: ["BTCUSDT"], source: "binance", market: "spot", kind: "venue",
  venues: [{ source: "binance", market: "spot" }],
};
const RECIPES: Record<string, unknown> = {
  majors: {
    id: "majors", source: "composite", market: "multi", interval: "1d", symbols: COMPOSITE.symbols, scale: null,
    legs: [
      { source: "binance", market: "spot", interval: "1d", scale: null, symbols: ["BTCUSDT"], symbol_map: { BTCUSDT: "BTCUSDT_BINANCE" }, assigned_symbols: ["BTCUSDT_BINANCE"] },
      { source: "bybit", market: "spot", interval: "1d", scale: 2, symbols: ["BTCUSDT"], symbol_map: { BTCUSDT: "BTCUSDT_BYBIT" }, assigned_symbols: ["BTCUSDT_BYBIT"] },
    ],
  },
  btc_1d: { id: "btc_1d", source: "binance", market: "spot", interval: "1d", symbols: ["BTCUSDT"], scale: null },
  renamed: { id: "renamed", source: "binance", market: "spot", interval: "1d", symbols: ["BTCUSDT"], symbol_map: { BTCUSDT: "BTC" }, scale: null },
};

/** What `data show` answers: the listed facts, the columns and instruments, and the recipe in the shape the page reads. */
function showOf(id: string) {
  const listed = [COMPOSITE, SINGLE, { ...SINGLE, id: "renamed", symbols: ["BTC"] }].find((item) => item.id === id);
  const recipe = RECIPES[id] as { legs?: Record<string, unknown>[]; symbols: string[]; source: string; market: string; interval: string; symbol_map?: Record<string, string>; scale: number | null };
  const legs = recipe.legs ?? [
    { source: recipe.source, market: recipe.market, symbols: recipe.symbols, symbol_map: recipe.symbol_map ?? {}, scale: recipe.scale },
  ];
  return {
    ...listed, file: `${id}.parquet`, size_bytes: 1000, modified: "2026-01-02T00:00:00Z", fingerprint: "vt1:aa",
    columns: [{ name: "close", dtype: "Float64" }], instruments: [],
    recipe: { origin: { type: "download", request: { start: null, end: null, symbols: recipe.symbols }, legs, skipped: [], live: false }, updated: null },
  };
}

let streamed: string[][] = [];

const transport: Transport = {
  async run(argv) {
    const [a, b, c] = argv;
    if (a === "sources" && b === "list") return ok({ items: SOURCES });
    if (a === "sources" && b === "groups") return ok({ items: [] });
    if (a === "sources" && b === "symbols") return ok({ items: (SYMBOLS[c!] ?? []).map(symbol) });
    if (a === "data" && b === "list") return ok({ items: [COMPOSITE, SINGLE, { ...SINGLE, id: "renamed", symbols: ["BTC"] }] });
    if (a === "data" && b === "show") return ok(showOf(c!));
    if (a === "data" && b === "query") return ok({ columns: [], rows: [], total: 0 });
    return fail;
  },
  stream(argv) {
    streamed.push(argv);
    return { cancel() {}, done: Promise.resolve(ok({ dataset_id: "x", rows: 1, symbols: [] })) };
  },
};

function renderIn(ui: ReactElement, { locale = "en" as Locale, path = "/" } = {}) {
  localStorage.setItem(LOCALE_KEY, locale);
  return render(
    <I18nProvider>
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/" element={ui} />
            <Route path="/research/datasets/:id" element={ui} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    </I18nProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
  streamed = [];
  setTransport(transport);
});

afterEach(() => {
  setTransport(null);
});

describe("download command", () => {
  const base = { dataset_id: "d", interval: "1d", start: "2024-01-01", end: null, mode: "replace" };

  it("keeps the single-source command as before", () => {
    expect(downloadArgv({ ...base, source: "binance", market: "spot", symbols: ["BTCUSDT", "ETHUSDT"], scale: null })).toEqual([
      "data", "download", "--source", "binance", "--market", "spot", "--symbols", "BTCUSDT,ETHUSDT", "--id", "d",
      "--interval", "1d", "--start", "2024-01-01", "--mode", "replace",
    ]);
  });

  it("passes a symbol map as --symbol-map RAW=NAME", () => {
    const argv = downloadArgv({ ...base, source: "vietnam", market: "futures", symbols: ["VN30F1M", "X=Y"], symbol_map: { VN30F1M: "VN30", "X=Y": "XY" }, scale: 100000 });
    expect(argv.join(" ")).toContain("--scale 100000 --symbol-map VN30F1M=VN30 --symbol-map X=Y=XY");
  });

  it("passes legs as one JSON option without --source, --market, --symbols or --scale", () => {
    const legs = [
      { source: "binance", market: "spot", symbols: ["BTCUSDT"], symbol_map: { BTCUSDT: "A" } },
      { source: "bybit", market: "spot", symbols: ["BTCUSDT"], scale: 2 },
    ];
    const argv = downloadArgv({ ...base, legs, scale: 5 });
    expect(argv.slice(0, 4)).toEqual(["data", "download", "--legs", JSON.stringify(legs)]);
    for (const option of ["--source", "--market", "--symbols", "--scale", "--symbol-map"]) expect(argv).not.toContain(option);
    expect(argv).toContain("--id");
  });
});

// ---- provenance in Datasets and DatasetView ---------------------------------------------------

describe("multi-source provenance", () => {
  it("labels a composite dataset in the list as a panel", async () => {
    renderIn(<Datasets />);
    const line = (await screen.findByRole("button", { name: "Open majors" })).closest("tr") as HTMLElement;
    expect(within(line).getByText("Panel")).toBeInTheDocument();
    expect(screen.getAllByText("OHLCV")).toHaveLength(2);
  });

  it("shows each leg with its vendor symbols and dataset names", async () => {
    renderIn(<DatasetView />, { path: "/research/datasets/majors" });
    const table = await screen.findByRole("table", { name: "Sources and symbol names" });
    const rows = within(table).getAllByRole("row").map((r) => r.textContent);
    expect(rows.slice(1)).toEqual(["binance / spotBTCUSDTBTCUSDT_BINANCE-", "bybit / spotBTCUSDTBTCUSDT_BYBIT2"]);
    expect(screen.getByText(/^Panel, 1d/)).toBeInTheDocument();
    expect(screen.getByText(/A panel of 2 venues: binance spot, bybit spot/)).toBeInTheDocument();
  });

  it("shows the symbol map of a renamed single-source dataset", async () => {
    renderIn(<DatasetView />, { path: "/research/datasets/renamed" });
    const table = await screen.findByRole("table", { name: "Sources and symbol names" });
    expect(within(table).getAllByRole("row").map((r) => r.textContent).slice(1)).toEqual(["binance / spotBTCUSDTBTC-"]);
  });

  it("shows no multi-source provenance for a plain single-source dataset: one source, no rename", async () => {
    renderIn(<DatasetView />, { path: "/research/datasets/btc_1d" });
    await screen.findByRole("heading", { name: "btc_1d" });
    const table = await screen.findByRole("table", { name: "Sources and symbol names" });
    expect(within(table).getAllByRole("row").map((r) => r.textContent).slice(1)).toEqual(["binance / spotBTCUSDTBTCUSDT-"]);
    expect(screen.getByText(/^OHLCV bars, 1d/)).toBeInTheDocument();
    expect(screen.queryByText(/A panel of/)).toBeNull();
  });
});
