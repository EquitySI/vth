import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import type { MarketSymbols, SymbolEntry } from "../src/design/contract/universe";
import { I18nBridge } from "../src/i18n";
import { I18nProvider } from "../src/lib/i18n";
import { datasetsRoutes } from "../src/routes/datasets";

// A broker market's symbol list (S-48, Spec 16 section 18.44): the market of `data markets list` and the state of its two
// datasets from `data list --all`, on a fake transport. No broker is reached: `find`, `set` and `reset` are answered here.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

const entry = (symbol: string, rank: number | null, value: number | null, name = `${symbol} name`): SymbolEntry => ({
  symbol,
  name,
  category: null,
  rank,
  value_per_day: value,
  source_market: "spot-usdt",
});

const MARKET: MarketSymbols = {
  id: "binance_spot",
  broker: "binance",
  broker_name: "Binance",
  type: "spot",
  currency: "USDT",
  symbols: [entry("BTCUSDT", 1, 9_000_000_000), entry("ETHUSDT", 2, 5_000_000_000), entry("SOLUSDT", 3, null), entry("TONUSDT", null, 40_000_000)],
  default_count: 100,
  added: ["TONUSDT"],
  removed: ["USDCUSDT"],
  changed: null,
  downloaded: { "1d": ["BTCUSDT", "ETHUSDT"], "1m": [] },
};

interface Pc {
  market: MarketSymbols;
  calls: string[][];
  rows: { id: string; state: string }[];
  gates: Record<string, () => Promise<void>>;
  found: SymbolEntry[];
  fails: Record<string, Envelope>;
}
let pc: Pc;

const words = (argv: string[]) => argv.slice(0, 3).join(" ");

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    const key = words(argv);
    await pc.gates[key]?.();
    if (pc.fails[key]) return pc.fails[key];
    if (key === "data markets list") return ok({ items: [pc.market, { ...pc.market, id: "bybit_spot", broker: "bybit", broker_name: "Bybit" }] });
    if (key === "data list --all") return ok({ items: pc.rows });
    if (key === "data markets find") return ok({ items: pc.found });
    if (key === "data markets set") {
      const symbols = (argv[4] ?? "").split(",");
      const known = new Map(pc.market.symbols.map((one) => [one.symbol, one]));
      const symbolsNow = symbols.map((symbol) => known.get(symbol) ?? entry(symbol, null, 1_000_000));
      const removed = ["BTCUSDT", "ETHUSDT", "USDCUSDT"].filter((symbol) => !symbols.includes(symbol));
      pc.market = { ...pc.market, symbols: symbolsNow, removed, added: symbols.filter((symbol) => !["BTCUSDT", "ETHUSDT", "USDCUSDT"].includes(symbol)), changed: "2026-12-08T09:30:00Z" };
      return ok(pc.market);
    }
    if (key === "data markets reset") {
      pc.market = { ...MARKET, symbols: [entry("BTCUSDT", 1, 9e9), entry("ETHUSDT", 2, 5e9), entry("USDCUSDT", 3, 3e9)], added: [], removed: [], changed: null };
      return ok(pc.market);
    }
    return fail("DATA_ERROR", "not served");
  },
  stream(argv) {
    pc.calls.push(argv);
    return { cancel() {}, done: Promise.resolve(ok({ dataset_id: argv[2], symbols: [] })) };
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

function open(address = "/research/datasets/lists/binance_spot", over: Partial<Pc> = {}) {
  pc = {
    market: MARKET,
    calls: [],
    rows: [
      { id: "binance_spot_1m", state: "not_downloaded" },
      { id: "binance_spot_1d", state: "downloaded" },
    ],
    gates: {},
    found: [],
    fails: {},
    ...over,
  };
  setTransport(transport);
  const router = createMemoryRouter([{ element: <Probe />, children: datasetsRoutes }], { initialEntries: [address] });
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

const table = () => screen.findByRole("table", { name: "Symbols" });
const line = async (symbol: string) => within(await table()).getByText(symbol).closest("tr") as HTMLElement;
const callsOf = (key: string) => pc.calls.filter((argv) => words(argv) === key);
const address = () => screen.getByTestId("address").textContent;
const tick = async (symbol: string) => fireEvent.click(within(await line(symbol)).getByRole("checkbox"));

beforeEach(() => vi.useRealTimers());
afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
});

describe("the header and the rows", () => {
  it("names the list, the currency and the symbols, and says the list is the default", async () => {
    open();
    expect(await screen.findByRole("heading", { name: "binance_spot symbols" })).toBeInTheDocument();
    expect(screen.getByText(/USDT, 4 symbols\. Default top 100\./)).toBeInTheDocument();
  });

  it("says when the list was changed", async () => {
    open("/research/datasets/lists/binance_spot", { market: { ...MARKET, changed: "2026-12-08T09:30:00Z" } });
    expect(await screen.findByText(/Changed on /)).toBeInTheDocument();
    expect(screen.queryByText(/Default top 100/)).toBeNull();
  });

  it("shows the traded value, a dash where it is null, Added on an added symbol and Missing where a dataset lacks it", async () => {
    open();
    const sol = await line("SOLUSDT");
    // No traded value: a dash, never 0.
    expect(within(sol).getAllByText("-").length).toBeGreaterThan(0);
    expect(within(sol).queryByText(/^0/)).toBeNull();
    const btc = await line("BTCUSDT");
    expect(within(btc).getByText(/9,000,000,000 USDT/)).toBeInTheDocument();
    expect(within(btc).queryByText("Added")).toBeNull();
    expect(within(btc).queryByText("Missing")).toBeNull();
    const ton = await line("TONUSDT");
    expect(within(ton).getByText("Added")).toBeInTheDocument();
    // 1d holds BTC and ETH only; 1m is not downloaded, so its cells say nothing is held.
    expect(within(ton).getByText("Missing")).toBeInTheDocument();
    expect(within(sol).getByText("Missing")).toBeInTheDocument();
  });

  it("gives each bar size's dataset its state, Download missing when downloaded with symbols missing, Download when it is not", async () => {
    open();
    expect(await screen.findByText("binance_spot_1d: downloaded, 2 missing")).toBeInTheDocument();
    expect(screen.getByText("binance_spot_1m: not downloaded")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download missing binance_spot_1d" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Download binance_spot_1m" }));
    await waitFor(() => expect(address()).toBe("/research/datasets?q=binance_spot_1m"));
  });

  it("lists the default's symbols that were taken out, each with Add back", async () => {
    open();
    expect(await screen.findByText("Taken off the default list")).toBeInTheDocument();
    expect(screen.getByText("USDCUSDT")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add back USDCUSDT" })).toBeInTheDocument();
  });

  it("keeps the search of the list in the address", async () => {
    open("/research/datasets/lists/binance_spot?q=eth");
    expect(await screen.findByRole("searchbox", { name: "Search the list" })).toHaveValue("eth");
    const rows = within(await table()).getAllByRole("row");
    expect(rows.some((row) => row.textContent?.includes("ETHUSDT"))).toBe(true);
    expect(within(await table()).queryByText("BTCUSDT")).toBeNull();
  });

  it("says Add symbol searches everything the plugin lists when the search finds nothing", async () => {
    open("/research/datasets/lists/binance_spot?q=zzzz");
    expect(await screen.findByText("Add symbol searches everything the plugin lists.")).toBeInTheDocument();
  });

  it("names the list in the search of Add symbol", async () => {
    open();
    await table();
    fireEvent.click(screen.getByRole("button", { name: /^Add symbol/ }));
    expect(await screen.findByText("Search the symbols of binance_spot")).toBeInTheDocument();
  });
});

describe("editing the list", () => {
  it("Remove sends the whole list without the ticked symbols, takes the market from the answer, and a double press sends once", async () => {
    open();
    await tick("ETHUSDT");
    const remove = screen.getByRole("button", { name: "Remove 1" });
    fireEvent.click(remove);
    fireEvent.click(remove);
    await waitFor(() => expect(within(screen.getByRole("table", { name: "Symbols" })).queryByText("ETHUSDT")).toBeNull());
    expect(callsOf("data markets set")).toEqual([["data", "markets", "set", "binance_spot", "BTCUSDT,SOLUSDT,TONUSDT"]]);
    // The answer says ETHUSDT is now off the default list.
    expect(await screen.findByRole("button", { name: "Add back ETHUSDT" })).toBeInTheDocument();
  });

  it("Remove shows that it works and keeps the table until the answer", async () => {
    let release = (): void => undefined;
    open("/research/datasets/lists/binance_spot", { gates: { "data markets set": () => new Promise<void>((resolve) => (release = resolve)) } });
    await tick("SOLUSDT");
    fireEvent.click(screen.getByRole("button", { name: "Remove 1" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Remove 1" })).toBeDisabled());
    expect(within(screen.getByRole("table", { name: "Symbols" })).getByText("SOLUSDT")).toBeInTheDocument();
    release();
    await waitFor(() => expect(within(screen.getByRole("table", { name: "Symbols" })).queryByText("SOLUSDT")).toBeNull());
  });

  it("Add searches the broker's symbols and lists at most 50 answers with their traded value", async () => {
    const found = Array.from({ length: 60 }, (_, i) => entry(`COIN${String(i).padStart(2, "0")}USDT`, null, 1_000_000 + i));
    open("/research/datasets/lists/binance_spot", { found });
    await table();
    fireEvent.click(screen.getByRole("button", { name: /^Add symbol/ }));
    fireEvent.change(await screen.findByRole("combobox", { name: "Search Add symbol" }), { target: { value: "coin" } });
    await waitFor(() => expect(callsOf("data markets find")).toEqual([["data", "markets", "find", "binance_spot", "coin"]]));
    const options = await screen.findAllByRole("option", { name: /COIN/ });
    expect(options).toHaveLength(50);
    expect(within(options[0] as HTMLElement).getByText(/1,000,000 USDT/)).toBeInTheDocument();
    fireEvent.click(options[1] as HTMLElement);
    await waitFor(() => expect(callsOf("data markets set")).toHaveLength(1));
    expect(callsOf("data markets set")[0]?.[4]).toBe("BTCUSDT,ETHUSDT,SOLUSDT,TONUSDT,COIN01USDT");
    expect(await within(await table()).findByText("COIN01USDT")).toBeInTheDocument();
  });

  it("marks a symbol already on the list in the search, and cannot add it again", async () => {
    open("/research/datasets/lists/binance_spot", { found: [entry("BTCUSDT", 1, 9e9)] });
    await table();
    fireEvent.click(screen.getByRole("button", { name: /^Add symbol/ }));
    fireEvent.change(await screen.findByRole("combobox", { name: "Search Add symbol" }), { target: { value: "btc" } });
    const option = await screen.findByRole("option", { name: /BTCUSDT/ });
    expect(option).toHaveAttribute("aria-disabled", "true");
    expect(within(option).getByText("On the list")).toBeInTheDocument();
  });

  it("Reset to default asks first, and sends reset only when it is confirmed", async () => {
    open();
    await table();
    fireEvent.click(screen.getByRole("button", { name: "Reset to default" }));
    const dialog = await screen.findByRole("dialog", { name: "Go back to the top 100?" });
    expect(within(dialog).getByText(/Added symbols leave the list; their bars stay in the datasets\./)).toBeInTheDocument();
    expect(within(dialog).getByText(/Taken out: TONUSDT/)).toBeInTheDocument();
    expect(callsOf("data markets reset")).toHaveLength(0);
    fireEvent.click(within(dialog).getByRole("button", { name: "Keep my list" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(callsOf("data markets reset")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Reset to default" }));
    const again = await screen.findByRole("dialog");
    const confirm = within(again).getByRole("button", { name: "Reset to default" });
    fireEvent.click(confirm);
    fireEvent.click(confirm);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(callsOf("data markets reset")).toEqual([["data", "markets", "reset", "binance_spot"]]);
    expect(await within(await table()).findByText("USDCUSDT")).toBeInTheDocument();
  });

  it("keeps Reset to default off while the list is the default", async () => {
    open(undefined, { market: { ...MARKET, added: [], removed: [], changed: null } });
    await table();
    expect(screen.getByRole("button", { name: "Reset to default" })).toBeDisabled();
  });

  it("Add back puts a taken-out symbol back on the list", async () => {
    open();
    fireEvent.click(await screen.findByRole("button", { name: "Add back USDCUSDT" }));
    await waitFor(() => expect(callsOf("data markets set")).toHaveLength(1));
    expect(callsOf("data markets set")[0]?.[4]).toBe("BTCUSDT,ETHUSDT,SOLUSDT,TONUSDT,USDCUSDT");
  });

  it("shows the refusal of a change in words and keeps the list", async () => {
    open("/research/datasets/lists/binance_spot", { fails: { "data markets set": fail("CONFIG_ERROR", "unknown symbol 'NOPE' for binance_spot") } });
    await tick("SOLUSDT");
    fireEvent.click(screen.getByRole("button", { name: "Remove 1" }));
    expect(await screen.findByText("The list was not changed")).toBeInTheDocument();
    expect(screen.getByText("unknown symbol 'NOPE' for binance_spot")).toBeInTheDocument();
    expect(within(await table()).getByText("SOLUSDT")).toBeInTheDocument();
  });

  it("disables Add at 500 symbols and says why", async () => {
    const many = Array.from({ length: 500 }, (_, i) => entry(`C${i}USDT`, i + 1, 1_000));
    open("/research/datasets/lists/binance_spot", { market: { ...MARKET, symbols: many, added: [], removed: [] } });
    await screen.findByRole("table", { name: "Symbols" });
    expect(screen.getByRole("button", { name: /^Add symbol/ })).toBeDisabled();
    expect(screen.getByText(/The list holds 500 symbols, the most a download takes\./)).toBeInTheDocument();
  });
});

describe("loading, updating and errors", () => {
  it("draws the table's loading part with its name on the first read, then the list", async () => {
    let release = (): void => undefined;
    open("/research/datasets/lists/binance_spot", { gates: { "data markets list": () => new Promise<void>((resolve) => (release = resolve)) } });
    expect(await screen.findByRole("status", { name: "Loading the symbol list" })).toBeInTheDocument();
    release();
    await table();
    expect(screen.queryByRole("status", { name: "Loading the symbol list" })).toBeNull();
  });

  it("keeps the data on a second read and says Updating after 250 ms", async () => {
    open();
    await screen.findByText("binance_spot_1d: downloaded, 2 missing");
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let release = (): void => undefined;
    pc.gates = { "data markets list": () => new Promise<void>((resolve) => (release = resolve)) };
    fireEvent.click(screen.getByRole("button", { name: "Download missing binance_spot_1d" }));
    await act(async () => vi.advanceTimersByTimeAsync(100));
    // The old rows stay, a quick answer shows nothing.
    expect(within(screen.getByRole("table", { name: "Symbols" })).getByText("BTCUSDT")).toBeInTheDocument();
    expect(screen.queryByText("Updating")).toBeNull();
    await act(async () => vi.advanceTimersByTimeAsync(400));
    expect(screen.getByText("Updating")).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "Symbols" })).getByText("BTCUSDT")).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading the symbol list" })).toBeNull();
    pc.gates = {};
    await act(async () => release());
    await waitFor(() => expect(screen.queryByText("Updating")).toBeNull());
  });

  it("says a market is unknown and offers Try again", async () => {
    open("/research/datasets/lists/nope_spot");
    expect(await screen.findByText("The symbol list did not load")).toBeInTheDocument();
    expect(screen.getByText("no market nope_spot")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("reads the state of the datasets from the files when data list --all does not answer", async () => {
    open("/research/datasets/lists/binance_spot", { fails: { "data list --all": fail("DATA_ERROR", "no") } });
    expect(await screen.findByText("binance_spot_1d: downloaded, 2 missing")).toBeInTheDocument();
    expect(screen.getByText("binance_spot_1m: not downloaded")).toBeInTheDocument();
  });
});
