import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import type { MarketSymbols, SymbolEntry } from "../src/design/contract/universe";
import { I18nBridge } from "../src/i18n";
import { I18nProvider } from "../src/lib/i18n";
import { alphasRoutes } from "../src/routes/alphas";

// New alpha (S-07, Spec 16 section 18.7): the name, the data the alpha reads (a bar size, markets, the filter, a preview of the
// symbols it picks, each ticked off or on) and a template, on a fake transport. `alphas new` is answered here; no broker is reached.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));
vi.mock("@monaco-editor/react", () => ({ default: () => <div data-testid="editor" /> }));
vi.mock("../src/editor/monaco", () => ({ monaco: { KeyMod: { CtrlCmd: 1 }, KeyCode: { KeyS: 2, Enter: 3 } } }));
vi.mock("../src/editor/providers", () => ({ registerProviders: vi.fn(), setMarkers: vi.fn() }));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

const entry = (symbol: string, rank: number, value: number | null): SymbolEntry => ({ symbol, name: `${symbol} name`, category: null, rank, value_per_day: value, source_market: "spot-usdt" });

const BINANCE: MarketSymbols = {
  id: "binance_spot",
  broker: "binance",
  broker_name: "Binance",
  type: "spot",
  currency: "USDT",
  symbols: [entry("BTCUSDT", 1, 5_000_000_000), entry("ETHUSDT", 2, 2_000_000_000), entry("SOLUSDT", 3, 500_000_000), entry("DOGEUSDT", 4, null)],
  default_count: 4,
  added: [],
  removed: [],
  changed: null,
  downloaded: { "1d": ["BTCUSDT", "ETHUSDT"], "1m": [] },
};
const BYBIT: MarketSymbols = { ...BINANCE, id: "bybit_spot", broker: "bybit", broker_name: "Bybit", downloaded: { "1d": [], "1m": [] } };

/** A row of `data list --all`: the sample panel, and a broker market's two bar sizes with its list. */
const row = (over: Record<string, unknown>) => ({ valid: true, problems: [], symbols: [], listed: [], kind: "market", market_id: null, broker: null, broker_name: null, type: null, interval: "1d", ...over });
const SAMPLE = row({ id: "sample_panel", kind: "sample", interval: "60m", symbols: ["BNBUSDT", "BTCUSDT", "ETHUSDT"] });
const BINANCE_1D = row({ id: "binance_spot_1d", market_id: "binance_spot", broker: "binance", broker_name: "Binance", type: "spot", listed: ["BTCUSDT", "ETHUSDT"], symbols: ["BTCUSDT"] });
const BINANCE_1M = row({ id: "binance_spot_1m", market_id: "binance_spot", broker: "binance", broker_name: "Binance", type: "spot", interval: "1m", listed: ["BTCUSDT", "ETHUSDT"] });

interface Pc {
  /** The rows `data list --all` answers; without them the call is refused. */
  datasets?: unknown[];
  calls: string[][];
  gates: Record<string, () => Promise<void>>;
  taken: string[];
  fails: Record<string, Envelope>;
}
let pc: Pc;
const words = (argv: string[]) => argv.slice(0, 2).join(" ");

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    const key = words(argv);
    const shown = key === "alphas new" && argv.includes("--show");
    const gate = shown ? "alphas new --show" : key;
    await pc.gates[gate]?.();
    if (pc.fails[gate]) return pc.fails[gate];
    if (key === "alphas list") return ok({ items: pc.taken.map((name) => ({ name })) });
    if (key === "data markets") return ok({ items: [BINANCE, BYBIT] });
    if (key === "data list" && pc.datasets) return ok({ items: pc.datasets });
    if (shown) return ok({ name: argv[2], source: `# preview of ${argv[2]} (${argv[argv.indexOf("--template") + 1]})\n`, path: "x" });
    if (key === "alphas new") return ok({ name: argv[2], path: `alphas/${argv[2]}.py`, source: "", etag: "e1" });
    return fail("DATA_ERROR", "not served");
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

function open(over: Partial<Pc> = {}) {
  pc = { calls: [], gates: {}, taken: ["ema_cross"], fails: {}, ...over };
  setTransport(transport);
  const router = createMemoryRouter([{ element: <Probe />, children: [...alphasRoutes, { path: "/research/datasets", element: <p>the datasets</p> }] }], { initialEntries: ["/research/alphas/new"] });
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

const callsOf = (key: string) => pc.calls.filter((argv) => words(argv) === key && !argv.includes("--show"));
const previews = () => pc.calls.filter((argv) => words(argv) === "alphas new" && argv.includes("--show"));
const address = () => screen.getByTestId("address").textContent;
const name = () => screen.findByLabelText("Name of the alpha");
const pick = async (label: string, option: string) => {
  fireEvent.click(screen.getByRole("combobox", { name: label }));
  fireEvent.click(await screen.findByRole("option", { name: option }));
};
const tickMarket = async (label: RegExp) => fireEvent.click(await screen.findByRole("checkbox", { name: label }));

beforeEach(() => vi.useRealTimers());
afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
});

describe("what New alpha sends", () => {
  it("creates the alpha with `alphas new --data` holding the universe it shows, and opens it in Studio", async () => {
    open();
    fireEvent.change(await name(), { target: { value: "gap_fade" } });
    await tickMarket(/Binance Spot/);
    await pick("Value a day", "At least 1B");
    expect(await screen.findByText("2 symbols from 1 dataset: Binance Spot")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: /Trend/ }));
    fireEvent.click(screen.getByRole("button", { name: "Create alpha" }));
    await waitFor(() => expect(address()).toBe("/research/alphas/gap_fade?tab=code"));
    const [made] = callsOf("alphas new");
    expect(made?.slice(0, 5)).toEqual(["alphas", "new", "gap_fade", "--template", "trend"]);
    expect(made?.[5]).toBe("--data");
    expect(JSON.parse(made?.[6] ?? "{}")).toEqual({
      universe: { bar: "1d", markets: ["binance_spot"], filter: { search: "", categories: [], top: null, min_value: 1_000_000_000 }, include: [], exclude: [] },
    });
  });

  it("previews the symbols by the resolve rule, and a symbol ticked off goes to `exclude`", async () => {
    open();
    fireEvent.change(await name(), { target: { value: "gap_fade" } });
    await tickMarket(/Binance Spot/);
    await pick("First by value", "10 per market");
    // The four symbols of the list, by traded value, a null value last.
    const list = await screen.findByRole("table", { name: "Symbols found" });
    const symbols = within(list).getAllByText(/^[A-Z]+USDT$/).map((cell) => cell.textContent);
    expect(symbols).toEqual(["BTCUSDT", "ETHUSDT", "SOLUSDT", "DOGEUSDT"]);
    expect(screen.getByText("4 symbols from 1 dataset: Binance Spot")).toBeInTheDocument();
    // A symbol with no traded value shows a dash; a symbol the dataset lacks says Missing.
    const doge = within(list).getByText("DOGEUSDT").closest("tr") as HTMLElement;
    // The category and the traded value are both none.
    expect(within(doge).getAllByText("-")).toHaveLength(2);
    expect(within(doge).getByText("Missing")).toBeInTheDocument();
    fireEvent.click(within(within(list).getByText("ETHUSDT").closest("tr") as HTMLElement).getByRole("checkbox"));
    expect(await screen.findByText("3 symbols from 1 dataset: Binance Spot")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Create alpha" }));
    await waitFor(() => expect(callsOf("alphas new")).toHaveLength(1));
    const universe = JSON.parse(callsOf("alphas new")[0]?.[6] ?? "{}").universe;
    expect(universe.exclude).toEqual(["binance_spot:ETHUSDT"]);
    expect(universe.include).toEqual([]);
    expect(universe.filter.top).toBe(10);
  });

  it("offers a market whose dataset is not downloaded, marks it and shows its symbols as missing", async () => {
    open();
    fireEvent.change(await name(), { target: { value: "gap_fade" } });
    expect(await screen.findByText("4 symbols, not downloaded")).toBeInTheDocument();
    expect(screen.getByText("2 of 4 downloaded")).toBeInTheDocument();
    await tickMarket(/Bybit Spot/);
    expect(await screen.findByText("4 symbols are not downloaded")).toBeInTheDocument();
    // Download opens the dataset in the list, where its Download is.
    fireEvent.click(screen.getByRole("button", { name: "Download bybit_spot_1d" }));
    await waitFor(() => expect(address()).toBe("/research/datasets?q=bybit_spot_1d"));
  });

  it("asks the preview for the name, the template and the data, and shows the file", async () => {
    open();
    await name();
    // Before a name and symbols: the file of a stand-in name over no data.
    expect(await screen.findByText(/preview of new_alpha \(blank\)/)).toBeInTheDocument();
    fireEvent.change(await name(), { target: { value: "gap_fade" } });
    await tickMarket(/Binance Spot/);
    await pick("First by value", "10 per market");
    expect(await screen.findByText(/preview of gap_fade \(blank\)/)).toBeInTheDocument();
    const last = previews().at(-1);
    expect(last?.slice(0, 5)).toEqual(["alphas", "new", "gap_fade", "--template", "blank"]);
    expect(JSON.parse(last?.[last.indexOf("--data") + 1] ?? "{}").universe.markets).toEqual(["binance_spot"]);
  });

  it("refuses a name that exists, and keeps Create off until there is a name and a symbol", async () => {
    open();
    const field = await name();
    const create = screen.getByRole("button", { name: "Create alpha" });
    expect(create).toBeDisabled();
    expect(screen.getByText(/type a name and choose at least one symbol under Data/)).toBeInTheDocument();
    fireEvent.change(field, { target: { value: "ema_cross" } });
    expect(await screen.findByText("An alpha named ema_cross exists already. Pick another name.")).toBeInTheDocument();
    fireEvent.change(field, { target: { value: "fresh_one" } });
    expect(create).toBeDisabled();
    await tickMarket(/Binance Spot/);
    await waitFor(() => expect(create).toBeEnabled());
  });

  it("creates once on a double press, and shows the refusal of the command", async () => {
    let release = (): void => undefined;
    open({ gates: { "alphas new": () => new Promise<void>((resolve) => (release = resolve)) } });
    fireEvent.change(await name(), { target: { value: "gap_fade" } });
    await tickMarket(/Binance Spot/);
    const create = await screen.findByRole("button", { name: "Create alpha" });
    await waitFor(() => expect(create).toBeEnabled());
    fireEvent.click(create);
    fireEvent.click(create);
    await waitFor(() => expect(callsOf("alphas new")).toHaveLength(1));
    release();
    await waitFor(() => expect(address()).toBe("/research/alphas/gap_fade?tab=code"));
    expect(callsOf("alphas new")).toHaveLength(1);
  });

  it("shows why the file was not created", async () => {
    open({ fails: { "alphas new": fail("CONFIG_ERROR", "an include key 'binance_spot:NOPE' is not on the list") } });
    fireEvent.change(await name(), { target: { value: "gap_fade" } });
    await tickMarket(/Binance Spot/);
    const create = screen.getByRole("button", { name: "Create alpha" });
    await waitFor(() => expect(create).toBeEnabled());
    fireEvent.click(create);
    expect(await screen.findByText("The file was not created")).toBeInTheDocument();
    expect(screen.getByText("an include key 'binance_spot:NOPE' is not on the list")).toBeInTheDocument();
    expect(address()).toBe("/research/alphas/new");
  });
});

describe("loading and updating", () => {
  it("draws the loading parts of the templates and the preview with their names on the first read, then the form", async () => {
    let release = (): void => undefined;
    open({ gates: { "alphas list": () => new Promise<void>((resolve) => (release = resolve)) } });
    expect(await screen.findByRole("status", { name: "Loading the templates" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading the preview" })).toBeInTheDocument();
    release();
    await name();
    expect(screen.queryByRole("status", { name: "Loading the templates" })).toBeNull();
  });

  it("shows the templates while the markets list is on its way, and the picker once it answers", async () => {
    let release = (): void => undefined;
    open({ gates: { "data markets": () => new Promise<void>((resolve) => (release = resolve)) } });
    await name();
    expect(screen.getByRole("radio", { name: /Trend/ })).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading the templates" })).toBeNull();
    expect(await screen.findByRole("status", { name: "Loading the markets" })).toBeInTheDocument();
    release();
    expect(await screen.findByRole("checkbox", { name: /Binance Spot/ })).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading the markets" })).toBeNull();
  });

  it("keeps the old file on a second read of the preview and says Updating after 250 ms", async () => {
    open();
    await screen.findByText(/preview of new_alpha \(blank\)/);
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let release = (): void => undefined;
    pc.gates = { "alphas new --show": () => new Promise<void>((resolve) => (release = resolve)) };
    fireEvent.click(screen.getByRole("radio", { name: /Trend/ }));
    // The pause before the question, then the question: the old file stays and a quick answer shows nothing.
    await act(async () => vi.advanceTimersByTimeAsync(400));
    expect(screen.getByText(/preview of new_alpha \(blank\)/)).toBeInTheDocument();
    expect(screen.queryByText("Updating")).toBeNull();
    await act(async () => vi.advanceTimersByTimeAsync(400));
    expect(screen.getByText("Updating")).toBeInTheDocument();
    expect(screen.getByText(/preview of new_alpha \(blank\)/)).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading the preview" })).toBeNull();
    pc.gates = {};
    await act(async () => release());
    expect(await screen.findByText(/preview of new_alpha \(trend\)/)).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText("Updating")).toBeNull());
  });

  it("says the templates did not load and offers Try again", async () => {
    open({ fails: { "alphas list": fail("DATA_ERROR", "the PC says no") } });
    expect(await screen.findByText("The templates did not load")).toBeInTheDocument();
    expect(screen.getByText("the PC says no")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("says the markets list did not load beside the picker only, keeps the templates, and asks for the markets again on Try again", async () => {
    open({ fails: { "data markets": fail("DATA_ERROR", "cannot reach data-api.binance.vision") } });
    expect(await screen.findByText("The markets list did not load")).toBeInTheDocument();
    expect(screen.getByText("cannot reach data-api.binance.vision")).toBeInTheDocument();
    expect(screen.queryByText("The templates did not load")).toBeNull();
    expect(screen.getByRole("radio", { name: /Trend/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create alpha" })).toBeDisabled();
    const before = callsOf("alphas list").length;
    pc.fails = {};
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("checkbox", { name: /Binance Spot/ })).toBeInTheDocument();
    expect(callsOf("alphas list")).toHaveLength(before);
    expect(callsOf("data markets")).toHaveLength(2);
  });
});

describe("New alpha with no network (QA-05 N-02)", () => {
  const offline = { datasets: [SAMPLE, BINANCE_1D, BINANCE_1M], fails: { "data markets": fail("DATA_ERROR", "cannot reach data-api.binance.vision") } };

  it("lists the datasets of this PC at once, with the markets list refused, and says so beside the picker only", async () => {
    open(offline);
    expect(await screen.findByRole("checkbox", { name: /^sample_panel \(local dataset\)/ })).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /^Binance Spot/ })).toBeInTheDocument();
    expect(screen.getByText("The markets list did not load")).toBeInTheDocument();
    expect(screen.queryByText("The templates did not load")).toBeNull();
    expect(callsOf("data list")[0]).toEqual(["data", "list", "--all"]);
  });

  it("creates an alpha over a symbol of a local dataset: its instruments at the bar size of the dataset", async () => {
    open(offline);
    fireEvent.change(await name(), { target: { value: "panel_alpha" } });
    expect(screen.getByRole("button", { name: "Create alpha" })).toBeDisabled();
    await tickMarket(/^sample_panel/);
    fireEvent.click(await screen.findByRole("checkbox", { name: "Use BNBUSDT of sample_panel (local dataset)" }));
    expect(await screen.findByText("2 symbols from 1 dataset: sample_panel (local dataset)")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create alpha" })).toBeEnabled();
    fireEvent.click(screen.getByRole("button", { name: "Create alpha" }));
    await waitFor(() => expect(address()).toBe("/research/alphas/panel_alpha?tab=code"));
    const [made] = callsOf("alphas new");
    expect(made?.slice(0, 3)).toEqual(["alphas", "new", "panel_alpha"]);
    expect(JSON.parse(made?.[made.indexOf("--data") + 1] ?? "{}")).toEqual({ instruments: ["BTCUSDT", "ETHUSDT"], interval: "60m" });
  });

  it("creates an alpha over the symbols of a broker market the datasets know, as a universe", async () => {
    open(offline);
    fireEvent.change(await name(), { target: { value: "spot_alpha" } });
    await tickMarket(/^Binance Spot/);
    fireEvent.click(screen.getByRole("button", { name: "Create alpha" }));
    await waitFor(() => expect(address()).toBe("/research/alphas/spot_alpha?tab=code"));
    const [made] = callsOf("alphas new");
    expect(JSON.parse(made?.[made.indexOf("--data") + 1] ?? "{}")).toEqual({
      universe: { bar: "1d", markets: ["binance_spot"], filter: { search: "", categories: [], top: null, min_value: null }, include: [], exclude: [] },
    });
  });

  it("picking a local dataset leaves the broker markets, and picking a market leaves the local dataset", async () => {
    open(offline);
    await tickMarket(/^Binance Spot/);
    await tickMarket(/^sample_panel/);
    expect(screen.getByRole("checkbox", { name: /^sample_panel/ })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: /^Binance Spot/ })).not.toBeChecked();
    await tickMarket(/^Binance Spot/);
    expect(screen.getByRole("checkbox", { name: /^sample_panel/ })).not.toBeChecked();
  });

  it("adds the markets list when it loads, with nothing listed twice and the choice kept", async () => {
    let release = (): void => undefined;
    open({ datasets: [SAMPLE, BINANCE_1D, BINANCE_1M], gates: { "data markets": () => new Promise<void>((resolve) => (release = resolve)) } });
    await tickMarket(/^Binance Spot/);
    expect(screen.queryByRole("checkbox", { name: /^Bybit Spot/ })).toBeNull();
    expect(screen.getByText(/Reading the markets list/)).toBeInTheDocument();
    release();
    expect(await screen.findByRole("checkbox", { name: /^Bybit Spot/ })).toBeInTheDocument();
    expect(screen.getAllByRole("checkbox", { name: /^Binance Spot/ })).toHaveLength(1);
    expect(screen.getByRole("checkbox", { name: /^Binance Spot/ })).toBeChecked();
    expect(screen.getAllByRole("checkbox", { name: /^sample_panel/ })).toHaveLength(1);
    expect(screen.queryByText(/Reading the markets list/)).toBeNull();
  });

  it("keeps the picker when the datasets cannot be read and the markets list loads, and the error when both fail", async () => {
    open();
    expect(await screen.findByRole("checkbox", { name: /^Binance Spot/ })).toBeInTheDocument();
    cleanup();
    open({ fails: { "data markets": fail("DATA_ERROR", "cannot reach data-api.binance.vision"), "data list": fail("DATA_ERROR", "no") } });
    expect(await screen.findByText("The markets list did not load")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: /^Binance Spot/ })).toBeNull();
  });
});
