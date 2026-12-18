import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { downloadArgv } from "../src/api/commands";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { I18nProvider, LOCALE_KEY, type Locale } from "../src/lib/i18n";
import { en } from "../src/locales/en";
import { vi as viMessages } from "../src/locales/vi";
import { DatasetView } from "../src/pages/DatasetView";
import { Datasets } from "../src/pages/Datasets";
import { type BatchRow, batchLegs, batchProblems, batchRequest, Download, panelName, templateName } from "../src/pages/Download";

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

const row = (source: string, symbol: string, name = symbol, over: Partial<BatchRow> = {}): BatchRow => ({
  source, market: "spot", symbol, name, scale: null, ...over,
});

describe("panel names", () => {
  it("keeps the vendor symbol as it is and upper-cases a new name", () => {
    expect(panelName(row("dex", "eth:0xAbC"))).toBe("eth:0xAbC");
    expect(panelName(row("binance", "BTCUSDT", "  btc_spot "))).toBe("BTC_SPOT");
    expect(panelName(row("binance", "BTCUSDT", " BTCUSDT "))).toBe("BTCUSDT");
  });

  it("fills {symbol}_{source} as a name the download accepts", () => {
    expect(templateName("BTCUSDT", "binance")).toBe("BTCUSDT_BINANCE");
    expect(templateName("eth:0xAbC", "dex")).toBe("ETH_0XABC_DEX");
    expect(templateName("@107", "hyperliquid")).toBe("107_HYPERLIQUID");
    expect(templateName("X".repeat(70), "okx")).toHaveLength(64);
  });
});

describe("batch problems", () => {
  it("finds no problem in distinct names", () => {
    expect(batchProblems([row("binance", "BTCUSDT"), row("bybit", "ETHUSDT")])).toEqual([null, null]);
  });

  it("marks every row that shares a panel name, ignoring case and spaces of new names", () => {
    const rows = [row("binance", "BTCUSDT"), row("bybit", "BTCUSDT"), row("okx", "BTC-USDT", " btcusdt "), row("okx", "ETH-USDT")];
    expect(batchProblems(rows)).toEqual(["collision", "collision", "collision", null]);
  });

  it("marks an empty or unsafe new name as invalid", () => {
    const rows = [row("binance", "BTCUSDT", ""), row("bybit", "BTCUSDT", "btc usdt!"), row("okx", "ETH", "_ETH"), row("dex", "eth:0xAbC")];
    expect(batchProblems(rows)).toEqual(["invalid", "invalid", "invalid", null]);
  });
});

describe("batch request", () => {
  it("groups rows into one leg per source, market and scale, mapping only renamed symbols", () => {
    const rows = [
      row("binance", "BTCUSDT", "btc_binance"),
      row("bybit", "BTCUSDT", "BTC_BYBIT"),
      row("binance", "ETHUSDT"),
      row("vietnam", "VN30F1M", "VN30F1M", { market: "futures", scale: 100000 }),
    ];
    expect(batchLegs(rows)).toEqual([
      { source: "binance", market: "spot", symbols: ["BTCUSDT", "ETHUSDT"], symbol_map: { BTCUSDT: "BTC_BINANCE" } },
      { source: "bybit", market: "spot", symbols: ["BTCUSDT"], symbol_map: { BTCUSDT: "BTC_BYBIT" } },
      { source: "vietnam", market: "futures", symbols: ["VN30F1M"], scale: 100000 },
    ]);
  });

  it("splits one market into two legs when the scales differ", () => {
    const legs = batchLegs([row("vietnam", "A", "A", { scale: 1 }), row("vietnam", "B", "B", { scale: 2 })]);
    expect(legs.map((l) => [l.symbols, l.scale])).toEqual([[["A"], 1], [["B"], 2]]);
  });

  it("sends one leg as a single-source request and several as legs", () => {
    expect(batchRequest([row("binance", "BTCUSDT", "BTC")])).toEqual({
      source: "binance", market: "spot", symbols: ["BTCUSDT"], symbol_map: { BTCUSDT: "BTC" }, scale: null,
    });
    expect(batchRequest([row("binance", "BTCUSDT", "A"), row("bybit", "BTCUSDT", "B")])).toEqual({
      legs: [
        { source: "binance", market: "spot", symbols: ["BTCUSDT"], symbol_map: { BTCUSDT: "A" } },
        { source: "bybit", market: "spot", symbols: ["BTCUSDT"], symbol_map: { BTCUSDT: "B" } },
      ],
    });
  });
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

// ---- the Download page ------------------------------------------------------------------------

const submitButton = () => screen.getByRole("button", { name: /^Download/ });
const batchCard = () => screen.getByRole("region", { name: /Batch/ });
const nameInput = (symbol: string, source: string) => screen.getByRole("textbox", { name: `name of ${symbol} from ${source}` });
const downloadCall = () => streamed.find((argv) => argv[1] === "download");

/** The checkbox of a listed symbol (its label also holds the symbol's name). */
async function checkbox(symbol: string) {
  const [shown] = await screen.findAllByText(symbol, { selector: "label > span.font-medium" });
  return within(shown!.closest("label")!).getByRole("checkbox");
}

async function stage(source: string, symbols: string[]) {
  fireEvent.click(await screen.findByRole("button", { name: new RegExp(source) }));
  for (const s of symbols) fireEvent.click(await checkbox(s));
  fireEvent.click(screen.getByRole("button", { name: "Add to batch" }));
}

describe("Download page batch", () => {
  it("stages symbols of several venues and blocks a name collision until it is resolved", async () => {
    renderIn(<Download />);
    await stage("Binance", ["BTCUSDT"]);
    await stage("Bybit", ["BTCUSDT"]);

    const card = batchCard();
    expect(within(card).getAllByRole("row")).toHaveLength(3);
    expect(within(card).getAllByText("BTCUSDT is used by more than one symbol")).toHaveLength(2);
    expect(submitButton()).toBeDisabled();
    expect(screen.getByText("Resolve 2 name problems before downloading.")).toBeInTheDocument();

    fireEvent.click(within(card).getByRole("button", { name: "Apply {symbol}_{source} to all" }));
    expect(nameInput("BTCUSDT", "binance")).toHaveValue("BTCUSDT_BINANCE");
    expect(nameInput("BTCUSDT", "bybit")).toHaveValue("BTCUSDT_BYBIT");
    expect(within(card).queryByText(/used by more than one symbol/)).toBeNull();
    expect(submitButton()).toBeEnabled();

    const resets = within(card).getAllByRole("button", { name: "Reset to raw symbol" });
    fireEvent.click(resets[0]!);
    fireEvent.click(resets[1]!);
    expect(submitButton()).toBeDisabled();
  });

  it("renames a symbol inline and submits legs with each symbol_map", async () => {
    renderIn(<Download />);
    await stage("Binance", ["BTCUSDT", "ETHUSDT"]);
    await stage("Bybit", ["BTCUSDT"]);
    fireEvent.change(nameInput("BTCUSDT", "bybit"), { target: { value: " btc_bybit " } });
    fireEvent.click(within(batchCard()).getAllByRole("button", { name: "Apply {symbol}_{source}" })[0]!);
    fireEvent.change(screen.getByLabelText("Dataset name"), { target: { value: "majors" } });

    fireEvent.click(submitButton());
    await waitFor(() => expect(downloadCall()).toBeDefined());
    const argv = downloadCall()!;
    expect(argv).not.toContain("--source");
    expect(argv[argv.indexOf("--id") + 1]).toBe("majors");
    expect(JSON.parse(argv[argv.indexOf("--legs") + 1]!)).toEqual([
      { source: "binance", market: "spot", symbols: ["BTCUSDT", "ETHUSDT"], symbol_map: { BTCUSDT: "BTCUSDT_BINANCE" } },
      { source: "bybit", market: "spot", symbols: ["BTCUSDT"], symbol_map: { BTCUSDT: "BTC_BYBIT" } },
    ]);
  });

  it("keeps the dataset name while browsing another source with a batch", async () => {
    renderIn(<Download />);
    await stage("Binance", ["BTCUSDT"]);
    fireEvent.change(screen.getByLabelText("Dataset name"), { target: { value: "majors" } });
    fireEvent.click(screen.getByRole("button", { name: /Bybit/ }));
    await checkbox("BTCUSDT");
    expect(screen.getByLabelText("Dataset name")).toHaveValue("majors");
  });

  it("blocks an invalid name", async () => {
    renderIn(<Download />);
    await stage("Binance", ["BTCUSDT"]);
    fireEvent.change(nameInput("BTCUSDT", "binance"), { target: { value: "btc usdt!" } });
    expect(within(batchCard()).getByText(/not a valid name/)).toBeInTheDocument();
    expect(submitButton()).toBeDisabled();
    fireEvent.change(nameInput("BTCUSDT", "binance"), { target: { value: "" } });
    expect(submitButton()).toBeDisabled();
  });

  it("adds a feed once and removes a row", async () => {
    renderIn(<Download />);
    await stage("Binance", ["BTCUSDT"]);
    await stage("Binance", ["BTCUSDT", "ETHUSDT"]);
    const card = batchCard();
    expect(within(card).getAllByRole("row")).toHaveLength(3);
    fireEvent.click(within(card).getByRole("button", { name: "remove ETHUSDT from binance" }));
    expect(within(card).getAllByRole("row")).toHaveLength(2);
  });

  it("blocks a batch whose market has no bars of the chosen interval", async () => {
    renderIn(<Download />);
    await stage("Binance", ["BTCUSDT"]);
    await stage("Hyperliquid", ["BTC"]);
    fireEvent.click(screen.getByRole("button", { name: /Binance/ }));
    await checkbox("BTCUSDT");
    fireEvent.change(screen.getByLabelText("Interval"), { target: { value: "1d" } });
    expect(screen.getByText("hyperliquid / perp has no 1d bars.")).toBeInTheDocument();
    expect(submitButton()).toBeDisabled();
  });

  it("sends a one-venue batch as a single-source download with --symbol-map", async () => {
    renderIn(<Download />);
    await stage("Binance", ["BTCUSDT"]);
    fireEvent.change(nameInput("BTCUSDT", "binance"), { target: { value: "btc" } });
    fireEvent.click(submitButton());
    await waitFor(() => expect(downloadCall()).toBeDefined());
    const argv = downloadCall()!.join(" ");
    expect(argv).toContain("--source binance --market spot --symbols BTCUSDT");
    expect(argv).toContain("--symbol-map BTCUSDT=BTC");
    expect(argv).not.toContain("--legs");
  });

  it("still downloads picked symbols of one source directly without a batch", async () => {
    renderIn(<Download />);
    fireEvent.click(await screen.findByRole("button", { name: /Binance/ }));
    fireEvent.click(await checkbox("ETHUSDT"));
    expect(screen.queryByRole("region", { name: /Batch/ })).toBeNull();
    fireEvent.click(submitButton());
    await waitFor(() => expect(downloadCall()).toBeDefined());
    const argv = downloadCall()!;
    expect(argv.slice(0, 8)).toEqual(["data", "download", "--source", "binance", "--market", "spot", "--symbols", "ETHUSDT"]);
    expect(argv).not.toContain("--legs");
    expect(argv).not.toContain("--symbol-map");
  });

  it("says which picked symbols are not in the batch yet", async () => {
    renderIn(<Download />);
    await stage("Binance", ["BTCUSDT"]);
    fireEvent.click(await checkbox("ETHUSDT"));
    expect(screen.getByText("Not in the batch yet: 1 selected. Press Add to batch to include them.")).toBeInTheDocument();
  });
});

// ---- provenance in Datasets and DatasetView ---------------------------------------------------

describe("multi-source provenance", () => {
  it("labels a composite dataset in the list", async () => {
    renderIn(<Datasets />);
    const cell = await screen.findByText("Panel: binance spot, bybit spot");
    expect(cell.closest("span[title]")).toHaveAttribute("title", "binance spot, bybit spot");
    expect(screen.getAllByText("binance spot")).toHaveLength(2);
  });

  it("shows each leg with its vendor symbols and dataset names", async () => {
    renderIn(<DatasetView />, { path: "/research/datasets/majors" });
    const table = await screen.findByRole("table", { name: "Sources and symbol names" });
    const rows = within(table).getAllByRole("row").map((r) => r.textContent);
    expect(rows.slice(1)).toEqual(["binance / spotBTCUSDTBTCUSDT_BINANCE-", "bybit / spotBTCUSDTBTCUSDT_BYBIT2"]);
    expect(screen.getByText(/^Panel: binance spot, bybit spot, 1d/)).toBeInTheDocument();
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
    expect(screen.getByText(/^binance spot, 1d/)).toBeInTheDocument();
    expect(screen.queryByText(/A panel of/)).toBeNull();
  });
});

describe("Vietnamese texts", () => {
  const KEYS = Object.keys(en).filter((k) => k.startsWith("download.batch") || k.startsWith("datasets.multi") || k.startsWith("datasetView.legs")) as (keyof typeof en)[];

  it("translate the batch texts and keep quant terms in English", () => {
    expect(KEYS.length).toBeGreaterThan(3);
    for (const key of ["download.batchAbout", "download.batchPending", "datasets.multiSourceTitle", "datasetView.legsTitle"] as const) {
      expect(viMessages[key], key).not.toBe(en[key]);
    }
    for (const key of KEYS) expect(viMessages[key].trim(), key).not.toBe("");
    expect(viMessages["download.batchAbout"]).toContain("dataset");
    expect(viMessages["download.applyTemplate"]).toContain("{symbol}_{source}");
  });

  it("render the batch in Vietnamese", async () => {
    renderIn(<Download />, { locale: "vi" });
    fireEvent.click(await screen.findByRole("button", { name: /Binance/ }));
    fireEvent.click(await checkbox("BTCUSDT"));
    fireEvent.click(screen.getByRole("button", { name: viMessages["download.addToBatch"] }));
    expect(screen.getByRole("region")).toHaveAccessibleName("Batch · 1 symbols");
    expect(screen.getByRole("columnheader", { name: "Tên trong dataset" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Dùng {symbol}_{source}" })).toBeInTheDocument();
  });
});
