import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { RouterProvider, createMemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { I18nBridge } from "../src/i18n";
import { TERMS } from "../src/i18n/terms";
import { translate } from "../src/i18n/translate";
import { I18nProvider, LOCALE_KEY, type Locale } from "../src/lib/i18n";
import { datasetsRoutes } from "../src/routes/datasets";

// The datasets list and the download form in both languages: English stays the default, the Vietnamese follows `vt-locale`,
// and every text of the screens has a Vietnamese entry unless it is a quant, trading or platform term or data.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });

const HELD = { file: "x.parquet", size_bytes: 1_840_221, modified: "2026-12-06T09:00:00Z", fingerprint: "vt1:ab", rows: 8736 };
const NOT_HELD = { file: null, size_bytes: null, modified: null, fingerprint: null, rows: null, start: null, end: null, symbols: [] };
const BASE = {
  valid: true, problems: [], interval: "1d", start: "2024-01-01T01:00:00Z", end: "2024-06-30T00:00:00Z", refreshable: true, live: false,
  job: null, error: null, source: "binance", market: "spot-usdt", venues: [{ source: "binance", market: "spot-usdt" }],
  market_id: null, broker: null, broker_name: null, type: null, listed: [],
};
const MARKET = { kind: "market", market_id: "okx_spot", broker: "okx", broker_name: "OKX", type: "spot", listed: ["BTC-USDT", "ETH-USDT"] };
const ITEMS = [
  { ...BASE, ...HELD, id: "btc_1d", kind: "venue", symbols: ["BTCUSDT"], state: "downloaded", memory_bytes: 978_432, cached: true },
  { ...BASE, ...HELD, id: "sample_panel", kind: "sample", source: null, market: null, venues: [], symbols: ["ALPHA"], state: "downloaded", memory_bytes: 112_000, cached: false },
  { ...BASE, ...NOT_HELD, ...MARKET, id: "okx_spot_1d", state: "not_downloaded", refreshable: false, memory_bytes: null, cached: false },
  { ...BASE, ...NOT_HELD, ...MARKET, id: "okx_spot_1m", interval: "1m", state: "failed", error: "cannot reach okx.com: timed out", refreshable: false, memory_bytes: null, cached: false },
  { ...BASE, ...HELD, id: "acme.vn_1d", kind: "venue", symbols: ["FPT"], state: "downloaded", memory_bytes: 1_000, cached: false, tier: "community", owner: "acme", plugin: "acme/vn" },
  { ...BASE, ...NOT_HELD, id: "dnse_stock_1d", kind: "market", source: "dnse", market: null, venues: [{ source: "dnse", market: "hose" }], market_id: "dnse_stock", broker: "dnse", broker_name: "DNSE", type: "stock", listed: [], state: "not_downloaded", refreshable: false, memory_bytes: null, cached: false },
];
const SOURCES = [
  { id: "dnse", name: "DNSE", description: "", notes: [], markets: [{ id: "hose", name: "HOSE stocks", intervals: ["1d"], default_scale: null, description: "HOSE", currency: "VND", domestic: true, kind: "stock", profile: null, suffix: "", timezone: "Asia/Ho_Chi_Minh", tradable: true }] },
];

const CACHE = {
  budget_bytes: 500_000_000, budget_from: "default", machine_bytes: 17_179_869_184, total_bytes: 146_000_000,
  processes: [{
    pid: 41822, kind: "server", answering: true, started: "2026-12-07T07:58:02Z", updated: "2026-12-07T07:58:02Z",
    budget_bytes: 500_000_000, used_bytes: 146_000_000, hits: 12, misses: 3, evictions: 0, too_large: 1, load_ms: 40,
    entries: [{ dataset: "btc_1d", bytes: 146_000_000 }],
  }],
};
const CONFIG = { cache_budget_mb: 500, sql_memory_mb: 256, sql_timeout_s: 10, from: { cache_budget_mb: "default", sql_memory_mb: "env", sql_timeout_s: "default" } };

const transport: Transport = {
  async run(argv) {
    if (argv[0] === "data" && argv[1] === "list") return ok({ items: ITEMS });
    if (argv.join(" ") === "data cache status") return ok(CACHE);
    if (argv.join(" ") === "config show") return ok(CONFIG);
    if (argv[0] === "sources" && argv[1] === "list") return ok({ items: SOURCES });
    if (argv[0] === "sources" && argv[1] === "groups") return ok({ items: [] });
    if (argv[0] === "sources" && argv[1] === "symbols") return ok({ items: [{ symbol: "FPT", name: "FPT Corp", exchange: "HOSE", kind: "stock", tradable: true }] });
    return { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
  },
  stream() {
    return { cancel() {}, done: new Promise(() => undefined) };
  },
};

function renderAt(locale: Locale, address: string) {
  localStorage.setItem(LOCALE_KEY, locale);
  return render(
    <I18nProvider>
      <I18nBridge>
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <RouterProvider router={createMemoryRouter(datasetsRoutes, { initialEntries: [address] })} />
        </QueryClientProvider>
      </I18nBridge>
    </I18nProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
  setTransport(transport);
});

afterEach(() => {
  cleanup();
  setTransport(null);
});

const NAMED = ["aria-label", "title", "placeholder", "alt", "data-label"];
const PHRASES = [...TERMS].sort((a, b) => b.length - a.length).map((term) => new RegExp(`(?<![\\p{L}\\p{N}_-])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_-])`, "giu"));

function textsOf(root: ParentNode): string[] {
  const found = new Set<string>();
  const walker = document.createTreeWalker(root as Node, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = (node.textContent ?? "").replace(/\s+/g, " ").trim();
    if (text !== "" && !node.parentElement?.closest("[translate=no], script, style")) found.add(text);
  }
  for (const element of root.querySelectorAll<HTMLElement>("*")) {
    if (element.closest("[translate=no]")) continue;
    for (const name of NAMED) {
      const value = element.getAttribute(name)?.trim();
      if (value) found.add(value);
    }
  }
  return [...found];
}

function exempt(text: string): boolean {
  const rest = PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text);
  if (!/\p{L}/u.test(rest)) return true;
  // "File" is kept in English by the catalog, as in a terminal.
  return text === "File" || /^(Ctrl|Cmd|Alt|Shift|Esc|Enter|Tab|[A-Z])( [A-Z0-9]+)*$/.test(text);
}

/** The texts with no Vietnamese entry that are not data or terms. A row's id, venue and error are data. */
function missing(texts: readonly string[], data: readonly string[]): string[] {
  return texts.filter((text) => !exempt(text) && !data.some((item) => text.includes(item)) && translate(text, "vi") === text).sort();
}

// "Panel" and "Server {n} MB" read the same in Vietnamese: their entries keep the word.
const DATA = ["Panel", "Server 146 MB", "dnse", "okx", "acme.vn_1d", "acme", "41822", "1d", "1m", "binance", "spot-usdt", "YYYY-MM-DD", "btc_1d", "sample_panel", "okx_spot_1d", "okx_spot_1m", "dnse_stock_1d", "okx spot-usdt", "binance spot-usdt", "dnse hose", "cannot reach okx.com", "FPT", "HOSE", "BTC-USDT", "OKX", "Binance"];

describe("English stays the default", () => {
  it("Datasets", async () => {
    renderAt("en", "/research/datasets");
    expect(await screen.findByRole("button", { name: "Download new data" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Sample data" })).toBeTruthy();
    expect(await screen.findByText("btc_1d")).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: "Memory" })).toBeTruthy();
  });

  it("the download form", async () => {
    renderAt("en", "/research/datasets/download");
    expect(await screen.findByRole("heading", { level: 1, name: "Download new data" })).toBeTruthy();
    expect(await screen.findByText("FPT")).toBeTruthy();
  });
});

describe("Vietnamese", () => {
  it("Datasets: the title, the actions, the columns and the row states", async () => {
    renderAt("vi", "/research/datasets");
    expect(await screen.findByRole("button", { name: "Tải dữ liệu mới" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Dữ liệu mẫu" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Nhập tệp" })).toBeTruthy();
    expect(await screen.findByText("btc_1d")).toBeTruthy();
    for (const name of ["Sàn", "Bộ nhớ", "Trạng thái"]) expect(screen.getByRole("columnheader", { name }), name).toBeTruthy();
    expect(screen.getAllByText("Chưa tải").length).toBeGreaterThan(0);
    expect(screen.getByText("Lỗi")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: translate("Actions of {}", "vi").replace("{}", "okx_spot_1d") }));
    expect(await screen.findByRole("menuitem", { name: "Tải xuống" })).toBeTruthy();
  });

  it("the import form", async () => {
    renderAt("vi", "/research/datasets");
    fireEvent.click(await screen.findByRole("button", { name: "Nhập tệp" }));
    const form = await screen.findByRole("dialog");
    expect(within(form).getByRole("textbox", { name: translate("Source", "vi") })).toBeTruthy();
    expect(within(form).getByRole("textbox", { name: translate("Market", "vi") })).toBeTruthy();
  });

  it("the download form", async () => {
    renderAt("vi", "/research/datasets/download");
    expect(await screen.findByRole("heading", { level: 1, name: "Tải dữ liệu mới" })).toBeTruthy();
    expect(await screen.findByText("FPT")).toBeTruthy();
  });
});

describe("every text of the screens has a Vietnamese entry", () => {
  it("the list, with its dialogs", async () => {
    renderAt("en", "/research/datasets");
    await screen.findByText("btc_1d");
    const texts = textsOf(document.body);
    fireEvent.click(screen.getByRole("button", { name: "Actions of okx_spot_1d" }));
    await screen.findAllByRole("menuitem");
    texts.push(...textsOf(document.body));
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    fireEvent.click(screen.getByRole("button", { name: "Actions of btc_1d" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Delete" }));
    await screen.findByRole("dialog");
    texts.push(...textsOf(document.body));
    fireEvent.click(screen.getByRole("button", { name: "Keep it" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: "Symbol lists" }));
    await screen.findAllByRole("menuitem");
    texts.push(...textsOf(document.body));
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    fireEvent.click(screen.getByRole("button", { name: "Import a file" }));
    await screen.findByRole("dialog");
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Import" }));
    texts.push(...textsOf(document.body));
    expect(missing(texts, DATA)).toEqual([]);
  });

  it("the list's Filter menu, a community dataset and the Storage panel with its Clear question", async () => {
    renderAt("en", "/research/datasets?panel=storage");
    await screen.findByText("acme.vn_1d");
    await screen.findByText(/^Data in memory/);
    fireEvent.click(screen.getByRole("button", { name: /^Filter/ }));
    await screen.findByRole("menu");
    const texts = textsOf(document.body);
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    await screen.findByRole("dialog", { name: "Clear the cache?" });
    texts.push(...textsOf(document.body));
    expect(missing(texts, DATA)).toEqual([]);
  });

  it("the download form", async () => {
    renderAt("en", "/research/datasets/download");
    await screen.findByText("FPT");
    // The form's other texts are the pages' `t()` catalog (web/src/locales); the screen's own words are the design's.
    const own = textsOf(document.body).filter((text) => ["Download new data", "Datasets", "Loading the sources", "Loading the symbols", "Updating"].includes(text));
    expect(missing(own, DATA)).toEqual([]);
  });

  it("the download form of a market's dataset", async () => {
    renderAt("en", "/research/datasets/download?dataset=okx_spot_1d");
    await screen.findByRole("button", { name: "Check" });
    expect(missing(textsOf(document.body), DATA)).toEqual([]);
  });
});
