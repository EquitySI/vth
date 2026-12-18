import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type CliEvent, type Envelope, type Transport, setTransport } from "../src/api/transport";
import type { MarketSymbols, SymbolEntry, Universe } from "../src/design/contract/universe";
import { I18nBridge } from "../src/i18n";
import { I18nProvider } from "../src/lib/i18n";
import { alphasRoutes } from "../src/routes/alphas";

// Alpha Studio (S-07, Spec 16 section 18.7) on a fake transport: the file in the editor, Save, Lint, Validate and the streamed
// backtest, the run setup, and the data of the alpha with Change data. The editor is a stand-in that records what it is given, so
// the fix of #623 can be proved: it takes the file as read and never the text typed.

const editor = vi.hoisted(() => ({ props: [] as { value?: string; onChange?: (text: string | undefined) => void }[] }));
vi.mock("@monaco-editor/react", () => ({
  default: (props: { value?: string; onChange?: (text: string | undefined) => void }) => {
    editor.props.push(props);
    return <div data-testid="editor" />;
  },
}));
vi.mock("../src/editor/monaco", () => ({ monaco: { KeyMod: { CtrlCmd: 1 }, KeyCode: { KeyS: 2, Enter: 3 } } }));
vi.mock("../src/editor/providers", () => ({ registerProviders: vi.fn(), setMarkers: vi.fn() }));
vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

const CODE = "@register_alpha()\ndef momo(df, lookback=24):\n    return df.close\n";
const entry = (symbol: string, rank: number): SymbolEntry => ({ symbol, name: `${symbol} name`, category: null, rank, value_per_day: 1_000_000 - rank, source_market: "spot-usdt" });
const market = (id: string, name: string, over: Partial<MarketSymbols> = {}): MarketSymbols => ({
  id,
  broker: id.split("_")[0] ?? id,
  broker_name: name,
  type: "spot",
  currency: "USDT",
  symbols: [entry("BTCUSDT", 1), entry("ETHUSDT", 2)],
  default_count: 2,
  added: [],
  removed: [],
  changed: null,
  downloaded: { "1d": ["BTCUSDT", "ETHUSDT"], "1m": [] },
  ...over,
});
const UNIVERSE: Universe = { bar: "1d", markets: ["binance_spot", "bybit_spot"], filter: { search: "", categories: [], top: null, min_value: null }, include: [], exclude: [] };

interface Pc {
  universe: Universe | null;
  markets: MarketSymbols[];
  calls: string[][];
  stdin: (string | undefined)[];
  streamed: { argv: string[]; stdin: string | undefined }[];
  gates: Record<string, () => Promise<void>>;
  fails: Record<string, Envelope>;
  answer: { profiles: string[]; currency: string | null };
  runEnds: { ok: boolean; message?: string };
  lint: unknown[];
}
let pc: Pc;
const words = (argv: string[]) => argv.slice(0, 2).join(" ");
const dataSave = (argv: string[]) => words(argv) === "alphas save" && argv.includes("--data");

const transport: Transport = {
  async run(argv, stdin) {
    pc.calls.push(argv);
    pc.stdin.push(stdin);
    const key = dataSave(argv) ? "alphas save --data" : words(argv);
    await pc.gates[key]?.();
    if (pc.fails[key]) return pc.fails[key];
    switch (key) {
      case "alphas show":
        return ok({
          name: argv[2],
          description: "momo",
          file: "momo.py",
          source_hash: "e1",
          data: pc.universe ? { universe: pc.universe } : null,
          lookback: 24,
          tags: [],
          params: [{ name: "lookback", type: "int", default: 24, choices: null }],
          universe: pc.universe,
        });
      case "alphas source":
        return ok({ name: argv[2], source: CODE, path: "alphas/momo.py", etag: "e1" });
      case "profiles list":
        return ok({
          items: [
            { id: "binance_spot", valid: true, profile: { currency: "USDT" } },
            { id: "bybit_spot", valid: true, profile: { currency: "USDT" } },
            { id: "vn_stock_hose", valid: true, profile: { currency: "VND" } },
          ],
        });
      case "data list":
        return ok({ items: [{ id: "sample_panel" }] });
      case "runs list":
        return ok({ total: 0, page: 1, page_size: 1, items: [] });
      case "runs show":
        return ok({ run: { id: argv[2], alpha: "momo", metrics: { sharpe_ratio: 1.4, total_return: 0.18 } } });
      case "data markets":
        return ok({ items: pc.markets });
      case "alphas lint":
        return ok({ ok: pc.lint.length === 0, diagnostics: pc.lint });
      case "alphas save":
        return ok({ etag: "e2", diagnostics: [], import_error: null });
      case "alphas save --data": {
        const universe = JSON.parse(argv[argv.indexOf("--data") + 1] ?? "{}").universe as Universe;
        return ok({ name: argv[2], etag: "e3", diagnostics: [], import_error: null, universe, ...pc.answer });
      }
      default:
        return fail("DATA_ERROR", `not served: ${argv.join(" ")}`);
    }
  },
  stream(argv, onEvent: (event: CliEvent) => void, stdin) {
    pc.streamed.push({ argv, stdin });
    const check = argv[0] === "check";
    const done = (async () => {
      await pc.gates[check ? "check" : "backtest"]?.();
      if (check) return ok({ causal: true, message: "No look-ahead found", rows_checked: 12 });
      if (argv[0] === "compare") {
        const line = (total: number, events: { type: string }[]) => ({ metrics: { total_return: total, cagr: total, sharpe_ratio: 1.2, max_drawdown: -0.1, trades: 7 }, events });
        return ok({ benchmark: "buy_and_hold", variants: { raw: line(0.2, []), managed: line(0.15, [{ type: "stop_loss" }]), benchmark: line(0.1, []) } });
      }
      onEvent({ event: "progress", percent: 40, stage: "run", label: "bars" });
      if (!pc.runEnds.ok) return fail("CONFIG_ERROR", pc.runEnds.message ?? "refused");
      return ok({ run_id: "r_new" });
    })();
    return { cancel() {}, done };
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

function open(address = "/research/alphas/momo?tab=code", over: Partial<Pc> = {}) {
  editor.props.length = 0;
  pc = {
    universe: UNIVERSE,
    markets: [market("binance_spot", "Binance"), market("bybit_spot", "Bybit")],
    calls: [],
    stdin: [],
    streamed: [],
    gates: {},
    fails: {},
    answer: { profiles: ["binance_spot"], currency: "USDT" },
    runEnds: { ok: true },
    lint: [],
    ...over,
  };
  setTransport(transport);
  const router = createMemoryRouter([{ element: <Probe />, children: [...alphasRoutes, { path: "/research/datasets", element: <p>the datasets</p> }] }], { initialEntries: [address] });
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

const callsOf = (key: string) => pc.calls.filter((argv) => (dataSave(argv) ? "alphas save --data" : words(argv)) === key);
const address = () => screen.getByTestId("address").textContent;
const ready = () => screen.findByTestId("editor");
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const type = (text: string) => act(() => editor.props.at(-1)?.onChange?.(text));
const profileOptions = async () => {
  fireEvent.click(screen.getByRole("combobox", { name: "Profile" }));
  const list = await screen.findByRole("listbox");
  const names = within(list).getAllByRole("option").map((option) => option.textContent);
  fireEvent.keyDown(screen.getByRole("combobox", { name: "Profile", expanded: true }), { key: "Escape" });
  return names;
};

beforeEach(() => vi.useRealTimers());
afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
});

describe("opening the file", () => {
  it("shows the file, its data as datasets and a count of symbols, and the profiles that fit the money of its markets", async () => {
    open();
    await ready();
    expect(await screen.findByRole("heading", { name: "momo" })).toBeInTheDocument();
    expect(screen.getByText("binance_spot_1d, bybit_spot_1d")).toBeInTheDocument();
    expect(screen.getByText(/^4 symbols\./)).toBeInTheDocument();
    // The VND profile does not fit two USDT markets and is not offered.
    expect(await profileOptions()).toEqual(["binance_spot", "bybit_spot"]);
    expect(screen.getByLabelText("Capital")).toHaveValue("10000");
    expect(editor.props.at(-1)?.value).toBe(CODE);
  });

  it("says there is no file for an alpha that does not exist", async () => {
    open("/research/alphas/gone?tab=code", { fails: { "alphas show": fail("ALPHA_NOT_FOUND", "no alpha named 'gone'") } });
    expect(await screen.findByText("There is no alpha named gone")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "New alpha" })).toBeInTheDocument();
  });

  it("an alpha with no universe reads a dataset it is given, and sends it with --dataset", async () => {
    open("/research/alphas/momo?tab=code", { universe: null });
    await ready();
    expect(await screen.findByText(/no data of its own/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Change data" })).toBeNull();
    fireEvent.click(await screen.findByRole("combobox", { name: "Dataset" }));
    fireEvent.click(await screen.findByRole("option", { name: "sample_panel" }));
    press("Run backtest");
    await waitFor(() => expect(pc.streamed.map((call) => call.argv[0])).toEqual(["backtest"]));
    expect(pc.streamed[0]?.argv).toEqual(expect.arrayContaining(["--alpha", "momo", "--dataset", "sample_panel"]));
  });
});

describe("the editor keeps what is typed (#623)", () => {
  it("is given the file as it was read and never the text typed, so no older text is written back over a key", async () => {
    open();
    await ready();
    await screen.findByRole("heading", { name: "momo" });
    await type("typed one");
    await type("typed one and two");
    for (const props of editor.props) {
      expect(props.value).toBe(CODE);
    }
    expect(editor.props.at(-1)?.value).toBe(CODE);
    expect(await screen.findByText("Unsaved changes")).toBeInTheDocument();
  });

  it("saves the text typed with the etag of the file, and still gives the editor the file as it was read", async () => {
    open();
    await ready();
    await screen.findByRole("heading", { name: "momo" });
    await type("typed text");
    press("Save");
    expect(await screen.findByText("Saved alphas/momo.py")).toBeInTheDocument();
    expect(callsOf("alphas save")).toEqual([["alphas", "save", "momo", "-", "--if-match", "e1"]]);
    expect(pc.stdin[pc.calls.indexOf(callsOf("alphas save")[0] ?? [])]).toBe("typed text");
    // A key typed while the save was out would be lost if the saved text were written back: the editor never gets it.
    expect(editor.props.at(-1)?.value).toBe(CODE);
    expect(screen.queryByText("Unsaved changes")).toBeNull();
  });

  it("saves once on a double press", async () => {
    let release = (): void => undefined;
    open("/research/alphas/momo?tab=code", { gates: { "alphas save": () => new Promise<void>((resolve) => (release = resolve)) } });
    await ready();
    await screen.findByRole("heading", { name: "momo" });
    await type("typed text");
    const save = screen.getByRole("button", { name: "Save" });
    fireEvent.click(save);
    fireEvent.click(save);
    await waitFor(() => expect(callsOf("alphas save")).toHaveLength(1));
    release();
    expect(await screen.findByText("Saved alphas/momo.py")).toBeInTheDocument();
    expect(callsOf("alphas save")).toHaveLength(1);
  });

  it("says the file changed on disk when the save is refused, and reads it again on Reload the file", async () => {
    open("/research/alphas/momo?tab=code", { fails: { "alphas save": fail("CONFIG_ERROR", "momo.py changed on disk since you opened it. Reload it before saving.") } });
    await ready();
    await screen.findByRole("heading", { name: "momo" });
    await type("typed text");
    press("Save");
    expect(await screen.findByText("The file changed on disk")).toBeInTheDocument();
    pc.fails = {};
    press("Reload the file");
    await waitFor(() => expect(callsOf("alphas source")).toHaveLength(2));
  });
});

describe("Change data", () => {
  it("saves the universe with --if-match, takes the profiles the answer says fit, and the file as it is now", async () => {
    open();
    await ready();
    expect(await profileOptions()).toEqual(["binance_spot", "bybit_spot"]);
    press("Change data");
    const dialog = await screen.findByRole("dialog", { name: "Data of momo" });
    fireEvent.click(within(dialog).getByRole("checkbox", { name: /^Bybit Spot/ }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Use this data" }));
    await waitFor(() => expect(callsOf("alphas save --data")).toHaveLength(1));
    const [saved] = callsOf("alphas save --data");
    expect(saved?.slice(0, 4)).toEqual(["alphas", "save", "momo", "--data"]);
    expect(saved?.slice(-2)).toEqual(["--if-match", "e1"]);
    expect(JSON.parse(saved?.[4] ?? "{}")).toEqual({ universe: { ...UNIVERSE, markets: ["binance_spot"] } });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(await screen.findByText("binance_spot_1d")).toBeInTheDocument();
    expect(await profileOptions()).toEqual(["binance_spot"]);
    // The next save uses the new etag of the file.
    await type("typed text");
    press("Save");
    await waitFor(() => expect(callsOf("alphas save")).toHaveLength(1));
    expect(callsOf("alphas save")[0]?.slice(-2)).toEqual(["--if-match", "e3"]);
  });

  it("offers no profile while the markets are of two currencies, and Run says why", async () => {
    open("/research/alphas/momo?tab=code", { answer: { profiles: [], currency: null }, markets: [market("binance_spot", "Binance"), market("dnse_stock", "DNSE", { type: "stock", currency: "VND" })] });
    await ready();
    press("Change data");
    const dialog = await screen.findByRole("dialog", { name: "Data of momo" });
    fireEvent.click(within(dialog).getByRole("checkbox", { name: /^DNSE Stocks/ }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Use this data" }));
    expect((await screen.findAllByText(/No profile fits/)).length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Run backtest" })).toBeDisabled();
  });

  it("keeps the dialog's Use this data from sending twice", async () => {
    let release = (): void => undefined;
    open("/research/alphas/momo?tab=code", { gates: { "alphas save --data": () => new Promise<void>((resolve) => (release = resolve)) } });
    await ready();
    press("Change data");
    const dialog = await screen.findByRole("dialog", { name: "Data of momo" });
    fireEvent.click(within(dialog).getByRole("checkbox", { name: /^Bybit Spot/ }));
    const use = within(dialog).getByRole("button", { name: "Use this data" });
    fireEvent.click(use);
    fireEvent.click(use);
    await waitFor(() => expect(callsOf("alphas save --data")).toHaveLength(1));
    release();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(callsOf("alphas save --data")).toHaveLength(1);
  });

  it("is off while the code has unsaved changes, since Change data rewrites the file", async () => {
    open();
    await ready();
    await screen.findByRole("heading", { name: "momo" });
    await type("typed text");
    expect(await screen.findByRole("button", { name: "Change data" })).toBeDisabled();
  });
});

describe("risk controls", () => {
  const openPanel = async () => {
    open();
    await ready();
    await screen.findByRole("heading", { name: "momo" });
    fireEvent.click(screen.getByRole("button", { name: /Risk controls/ }));
    fireEvent.change(screen.getByLabelText("Stop loss %"), { target: { value: "3" } });
  };

  it("Compare with risk controls is off until a control is set, and a run carries the controls", async () => {
    open();
    await ready();
    await screen.findByRole("heading", { name: "momo" });
    expect(screen.getByRole("button", { name: "Compare with risk controls" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: /Risk controls/ }));
    fireEvent.change(screen.getByLabelText("Stop loss %"), { target: { value: "3" } });
    expect(screen.getByRole("button", { name: "Compare with risk controls" })).toBeEnabled();
    press("Run backtest");
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    const argv = pc.streamed[0]?.argv ?? [];
    expect(JSON.parse(argv[argv.indexOf("--risk") + 1] ?? "{}")).toEqual({ stop_loss_pct: 0.03 });
  });

  it("compares raw, managed and benchmark in Result, sends no --dataset for a universe, and saves no run", async () => {
    await openPanel();
    await type("typed text");
    press("Compare with risk controls");
    expect(await screen.findByRole("columnheader", { name: "managed" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "raw" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "benchmark" })).toBeInTheDocument();
    const { argv, stdin } = pc.streamed[0] ?? { argv: [], stdin: undefined };
    expect(argv[0]).toBe("compare");
    expect(argv).not.toContain("--dataset");
    expect(stdin).toBe("typed text");
    expect(JSON.parse(argv[argv.indexOf("--risk") + 1] ?? "{}")).toEqual({ stop_loss_pct: 0.03 });
    expect(address()).toBe("/research/alphas/momo?tab=code");
  });

  it("takes no second press while the comparison is out", async () => {
    let release = () => {};
    await openPanel();
    pc.gates["backtest"] = () => new Promise<void>((resolve) => { release = resolve; });
    press("Compare with risk controls");
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    press("Compare with risk controls");
    expect(pc.streamed).toHaveLength(1);
    release();
    expect(await screen.findByRole("columnheader", { name: "managed" })).toBeInTheDocument();
  });
});

describe("running", () => {
  it("a run with a universe sends no --dataset, and reads the alpha with its code from stdin", async () => {
    open();
    await ready();
    await screen.findByRole("heading", { name: "momo" });
    await type("typed text");
    press("Run backtest");
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    const { argv, stdin } = pc.streamed[0] ?? { argv: [], stdin: undefined };
    expect(argv[0]).toBe("backtest");
    expect(argv).toEqual(expect.arrayContaining(["--alpha", "momo", "--source", "-", "--profile", "binance_spot"]));
    expect(argv).not.toContain("--dataset");
    expect(argv.join(" ")).not.toContain("--universe");
    expect(stdin).toBe("typed text");
  });

  it("writes the run into the address when it finishes, and shows its metrics", async () => {
    open();
    await ready();
    await screen.findByRole("heading", { name: "momo" });
    expect(address()).toBe("/research/alphas/momo?tab=code");
    press("Run backtest");
    await waitFor(() => expect(address()).toBe("/research/alphas/momo?tab=code&run=r_new"));
    expect(await screen.findByText("Saved as run r_new.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open run r_new" })).toBeInTheDocument();
  });

  it("reads ?run= on opening and shows that run in Result without running anything", async () => {
    open("/research/alphas/momo?run=r_old");
    await ready();
    expect(await screen.findByText("Saved as run r_old.")).toBeInTheDocument();
    expect(pc.streamed).toHaveLength(0);
    expect(address()).toBe("/research/alphas/momo?run=r_old");
    expect(pc.calls).toContainEqual(["runs", "show", "r_old"]);
  });

  it("keeps the panel in the address", async () => {
    open();
    await ready();
    await screen.findByRole("heading", { name: "momo" });
    fireEvent.click(screen.getByRole("tab", { name: "Output" }));
    await waitFor(() => expect(address()).toBe("/research/alphas/momo?tab=code&panel=output"));
  });

  it("blocks Run while Lint finds an error, and says which", async () => {
    open("/research/alphas/momo?tab=code", { lint: [{ line: 3, column: 4, severity: "error", code: "banned-import", message: "import os is banned" }] });
    await ready();
    expect(await screen.findByText(/Run backtest is off\. Fix the error under Problems first\./, undefined, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Run backtest" })).toBeDisabled();
    expect(await screen.findByText("import os is banned")).toBeInTheDocument();
    // `alphas lint` counts columns from 0, the screen from 1.
    expect(screen.getByText("3:5")).toBeInTheDocument();
  });

  it("offers the command that fetches a symbol the run needs, when the run is refused for it", async () => {
    open("/research/alphas/momo?tab=code", { runEnds: { ok: false, message: "bybit_spot_1d lacks BTCUSDT. Run: vth data refresh bybit_spot_1d" } });
    await ready();
    await screen.findByRole("heading", { name: "momo" });
    press("Run backtest");
    expect(await screen.findByText("Command: vth data refresh bybit_spot_1d")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Refresh bybit_spot_1d" }));
    await waitFor(() => expect(address()).toBe("/research/datasets?q=bybit_spot_1d"));
  });

  it("lists the chosen symbols a dataset does not hold, with the dataset to download", async () => {
    open("/research/alphas/momo?tab=code", { markets: [market("binance_spot", "Binance"), market("bybit_spot", "Bybit", { downloaded: { "1d": [], "1m": [] } })] });
    await ready();
    expect(await screen.findByText("2 symbols are not downloaded")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Download bybit_spot_1d" }));
    await waitFor(() => expect(address()).toBe("/research/datasets?q=bybit_spot_1d"));
  });

  it("validates with the causality check and shows its answer", async () => {
    open();
    await ready();
    await screen.findByRole("heading", { name: "momo" });
    press("Validate");
    expect(await screen.findByText("Validation passed")).toBeInTheDocument();
    expect(pc.streamed[0]?.argv[0]).toBe("check");
    expect(screen.getAllByText("No look-ahead found").length).toBeGreaterThan(0);
  });
});

describe("loading and updating", () => {
  it("draws the editor, the checks and the run setup as loading parts with their names on the first read", async () => {
    let release = (): void => undefined;
    open("/research/alphas/momo?tab=code", { gates: { "alphas source": () => new Promise<void>((resolve) => (release = resolve)) } });
    expect(await screen.findByRole("status", { name: "Opening the editor" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading the checks" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading the run setup" })).toBeInTheDocument();
    release();
    await ready();
    expect(screen.queryByRole("status", { name: "Opening the editor" })).toBeNull();
  });

  it("keeps the editor and the data on a second read and says Updating after 250 ms", async () => {
    open("/research/alphas/momo?tab=code", { fails: { "alphas save": fail("CONFIG_ERROR", "momo.py changed on disk since you opened it. Reload it before saving.") } });
    await ready();
    await screen.findByRole("heading", { name: "momo" });
    await type("typed text");
    press("Save");
    await screen.findByText("The file changed on disk");
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let release = (): void => undefined;
    pc.gates = { "alphas source": () => new Promise<void>((resolve) => (release = resolve)) };
    press("Reload the file");
    await act(async () => vi.advanceTimersByTimeAsync(100));
    expect(screen.getByTestId("editor")).toBeInTheDocument();
    expect(screen.queryByText("Updating")).toBeNull();
    await act(async () => vi.advanceTimersByTimeAsync(400));
    expect(screen.getByText("Updating")).toBeInTheDocument();
    expect(screen.getByTestId("editor")).toBeInTheDocument();
    expect(screen.getByText("binance_spot_1d, bybit_spot_1d")).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Opening the editor" })).toBeNull();
    pc.gates = {};
    await act(async () => release());
    await waitFor(() => expect(screen.queryByText("Updating")).toBeNull());
  });
});
