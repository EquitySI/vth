import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { dismissJob, useJobs } from "../src/api/jobs";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { I18nBridge } from "../src/i18n";
import { I18nProvider } from "../src/lib/i18n";
import { datasetsRoutes } from "../src/routes/datasets";

// The download form (S-14, Spec 16 section 18.14) for a venue that is no broker market: its address, its loading parts, its
// validation before it sends, the busy start that takes no second press, and a cancel that leaves the dataset as it was.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code: "offline", message } });

const market = (id: string, name: string, intervals: string[]) => ({
  id, name, intervals, default_scale: null, description: `${name} market`, currency: "USDT", domestic: false, kind: "crypto",
  profile: null, suffix: "", timezone: "UTC", tradable: true,
});
const SOURCES = [
  { id: "dnse", name: "DNSE", description: "", notes: [], markets: [{ ...market("hose", "HOSE stocks", ["1d", "1h"]), domestic: true }] },
  { id: "okx", name: "OKX", description: "", notes: [], markets: [market("spot-usdt", "Spot", ["1d", "1m"])] },
  { id: "binance", name: "Binance", description: "", notes: [], markets: [market("spot", "Spot", ["1d", "1h"])] },
  { id: "dex", name: "DEX pools", description: "", notes: [], markets: [market("pools", "Pools", ["1d", "1h"])] },
];
const SYMBOLS: Record<string, string[]> = { dnse: ["FPT", "VNM"], okx: ["BTC-USDT", "ETH-USDT"], binance: ["BTCUSDT"] };

interface Pc {
  streamed: string[][];
  calls: string[][];
  cancelled: string[][];
  sources: (() => Promise<void>) | null;
  symbols: (() => Promise<void>) | null;
  ends: (() => void)[];
}

let pc: Pc;

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    const [a, b, c] = argv;
    if (a === "sources" && b === "list") {
      if (pc.sources) await pc.sources();
      return ok({ items: SOURCES });
    }
    if (a === "sources" && b === "groups") return ok({ items: [] });
    if (a === "sources" && b === "symbols") {
      if (pc.symbols) await pc.symbols();
      return ok({ items: (SYMBOLS[c!] ?? []).map((symbol) => ({ symbol, name: symbol, exchange: "x", kind: "crypto", tradable: true })) });
    }
    return fail("not served");
  },
  stream(argv) {
    pc.streamed.push(argv);
    let settle = (_envelope: Envelope): void => undefined;
    const done = new Promise<Envelope>((resolve) => (settle = resolve));
    pc.ends.push(() => settle(ok({ dataset_id: "x", rows: 1, symbols: [] })));
    return {
      cancel() {
        pc.cancelled.push(argv);
        settle({ ok: false, schema: "vt.error.v1", error: { code: "CANCELLED", message: "cancelled" } });
      },
      done,
    };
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

function open(address = "/research/datasets/download", over: Partial<Pc> = {}) {
  pc = { streamed: [], calls: [], cancelled: [], sources: null, symbols: null, ends: [], ...over };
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

const address = () => screen.getByTestId("address").textContent;
const submit = () => screen.getByRole("button", { name: /^Download/ });
const symbolBox = async (symbol: string) => {
  const [shown] = await screen.findAllByText(symbol, { selector: "label > span.font-medium" });
  return within(shown!.closest("label")!).getByRole("checkbox");
};

beforeEach(() => {
  localStorage.clear();
});

afterEach(async () => {
  cleanup();
  const jobs = renderHook(() => useJobs());
  // A download that ends starts its live feed (the default): end every stream until none is left.
  await waitFor(() => {
    pc.ends.splice(0).forEach((end) => end());
    expect(jobs.result.current.every((job) => job.state !== "running" && job.state !== "queued")).toBe(true);
  });
  jobs.result.current.forEach((job) => dismissJob(job.id));
  jobs.unmount();
  setTransport(null);
  vi.restoreAllMocks();
});

describe("the form's first read", () => {
  it("draws loading parts with their names while the sources and the symbols load", async () => {
    let releaseSources = (): void => undefined;
    let releaseSymbols = (): void => undefined;
    open("/research/datasets/download", {
      sources: () => new Promise<void>((resolve) => (releaseSources = resolve)),
      symbols: () => new Promise<void>((resolve) => (releaseSymbols = resolve)),
    });
    expect(await screen.findByRole("status", { name: "Loading the sources" })).toBeInTheDocument();
    releaseSources();
    expect(await screen.findByRole("status", { name: "Loading the symbols" })).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading the sources" })).toBeNull();
    releaseSymbols();
    expect(await symbolBox("FPT")).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading the symbols" })).toBeNull();
    // DNSE and HOSE first: the symbol list of the first source and market is read as soon as they are there
    expect(pc.calls.find((argv) => argv[1] === "symbols")?.slice(0, 5)).toEqual(["sources", "symbols", "dnse", "--market", "hose"]);
  });

  it("says so, with Try again, when the sources do not load", async () => {
    open();
    cleanup();
    const failing: Transport = { ...transport, run: async (argv) => (argv[0] === "sources" && argv[1] === "list" ? fail("the PC says no") : transport.run(argv)) };
    setTransport(failing);
    render(
      <I18nProvider>
        <I18nBridge>
          <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
            <RouterProvider router={createMemoryRouter([{ element: <Probe />, children: datasetsRoutes }], { initialEntries: ["/research/datasets/download"] })} />
          </QueryClientProvider>
        </I18nBridge>
      </I18nProvider>,
    );
    expect(await screen.findByText("The sources did not load")).toBeInTheDocument();
    expect(screen.getByText("the PC says no")).toBeInTheDocument();
  });
});

describe("the form's address", () => {
  it("starts from `source`, `market` and `interval`, and keeps the form's choices in the address", async () => {
    open("/research/datasets/download?source=okx&market=spot-usdt&interval=1m");
    expect(await symbolBox("BTC-USDT")).toBeInTheDocument();
    expect(screen.getByLabelText("Interval")).toHaveValue("1m");
    expect(screen.getByLabelText("Dataset name")).toHaveValue("okx_spot-usdt_1m");
    expect(address()).toBe("/research/datasets/download?source=okx&market=spot-usdt&interval=1m");
    fireEvent.click(screen.getByRole("button", { name: /Binance/ }));
    await symbolBox("BTCUSDT");
    await waitFor(() => expect(address()).toBe("/research/datasets/download?source=binance&market=spot"));
  });

  it("leaves a value at the form's start out of the address", async () => {
    open();
    await symbolBox("FPT");
    expect(address()).toBe("/research/datasets/download");
  });

  it("goes back to the list of datasets", async () => {
    open();
    await symbolBox("FPT");
    fireEvent.click(screen.getByRole("button", { name: "Datasets" }));
    await waitFor(() => expect(address()).toBe("/research/datasets"));
  });
});

describe("typed tickers", () => {
  const typed = async (text: string) => {
    fireEvent.change(await screen.findByPlaceholderText("Or type tickers: FPT, VCB, HPG"), { target: { value: text } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    fireEvent.click(screen.getByRole("checkbox", { name: /Keep it live/ }));
    fireEvent.click(submit());
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    const argv = pc.streamed[0]!;
    return argv[argv.indexOf("--symbols") + 1];
  };

  it("keeps the case of a DEX pool id: a base58 address is case-sensitive", async () => {
    open("/research/datasets/download?source=dex&market=pools&interval=1d");
    const pool = "solana:58oQChx4yWmvKdwLLZzBi4ChoCc2fqCUWBkwMihLYQo2";
    expect(await typed(` ${pool} `)).toBe(pool);
  });

  it("upper-cases a ticker typed for any other source", async () => {
    open("/research/datasets/download?source=okx&market=spot-usdt&interval=1d");
    expect(await typed("btc-usdt")).toBe("BTC-USDT");
  });
});

describe("validates before it sends", () => {
  it("keeps Download off until a symbol is picked, and while the dataset has no name", async () => {
    open();
    expect(submit()).toBeDisabled();
    fireEvent.click(await symbolBox("FPT"));
    expect(submit()).toBeEnabled();
    fireEvent.change(screen.getByLabelText("Dataset name"), { target: { value: "" } });
    expect(submit()).toBeDisabled();
    expect(pc.streamed).toHaveLength(0);
  });

  it("sends one `data download` with the source, market, symbols and name it shows", async () => {
    open("/research/datasets/download?source=okx&market=spot-usdt&interval=1d");
    fireEvent.click(await symbolBox("ETH-USDT"));
    fireEvent.click(screen.getByRole("checkbox", { name: /Keep it live/ }));
    fireEvent.click(submit());
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    const argv = pc.streamed[0]!;
    expect(argv.slice(0, 8)).toEqual(["data", "download", "--source", "okx", "--market", "spot-usdt", "--symbols", "ETH-USDT"]);
    expect(argv[argv.indexOf("--id") + 1]).toBe("okx_spot-usdt_1d");
  });

  it("takes no second press while the download runs: a double press sends one `data download`", async () => {
    open();
    fireEvent.click(await symbolBox("FPT"));
    const button = submit();
    fireEvent.click(button);
    fireEvent.click(button);
    await waitFor(() => expect(pc.streamed.length).toBeGreaterThan(0));
    expect(pc.streamed).toHaveLength(1);
    expect(button).toHaveAttribute("aria-busy", "true");
  });
});

describe("a cancelled download leaves the dataset as it was", () => {
  it("says so and runs nothing that writes", async () => {
    open();
    fireEvent.click(await symbolBox("FPT"));
    fireEvent.click(submit());
    const panel = await screen.findByLabelText("download progress");
    expect(within(panel).getByRole("progressbar", { name: "Progress of the download of dnse_hose_1d" })).toBeInTheDocument();
    fireEvent.click(within(panel).getByRole("button", { name: "Stop" }));
    expect(pc.cancelled).toHaveLength(1);
    expect(await within(panel).findByText("The partial download was discarded. dnse_hose_1d is as it was.")).toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: "Stop" })).toBeNull();
    expect(pc.streamed).toHaveLength(1);
    expect(submit()).toBeEnabled();
  });
});
