import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { UpdatingMark } from "../src/design/primitives";
import { I18nBridge } from "../src/i18n";
import { I18nProvider } from "../src/lib/i18n";
import { runsRoutes } from "../src/routes/runs";
import { bodyOf, gridRowOf, gridText, progressOf, resetOptimizeApi, summaryOf } from "../src/screens/optimize/client";
import { forgetCurrencies } from "../src/screens/runs/client";

// Optimize (S-11, Spec 16 section 18.11) on a fake PC: the form over `alphas library`, `profiles list`, `metrics list` and
// `data list`; the combination count from `optimize --preview` (a FigureBar while it loads); the streamed `optimize` job;
// the run page at `/research/optimize/:id` with its trials from `runs steps` and the curves of the best ones from
// `runs export --step`; Start keeps its width and takes no second press. The form is at `/research/optimize/new`.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

const METRICS = { total_return: 0.18, sharpe_ratio: 1.4, max_drawdown: -0.09, fee_rate: 0.004, turnover: 12, win_rate: 0.54, round_trips: 132, trades: 214 };

const ALPHA = {
  name: "ema_cross",
  description: "Fast and slow EMA cross.",
  error: null,
  file: "ema_cross.py",
  best_sharpe: null,
  metrics: null,
  datasets: ["btc_1d"],
  data: null,
  last_run: { id: "r_old00000", dataset: "btc_1d" },
  params: [
    { name: "fast", type: "int", default: 8, choices: null },
    { name: "slow", type: "int", default: 21, choices: null },
  ],
};

const optimization = (over: Record<string, unknown> = {}, metrics: Record<string, unknown> = {}) => ({
  id: "o_12345678",
  kind: "optimization",
  alpha: "ema_cross",
  source_hash: "96786eea6d99ed9c",
  dataset: "btc_1d",
  profile: "binance_spot",
  state: "succeeded",
  created: "2026-12-06T04:59:14Z",
  duration_ms: 4200,
  error: null,
  dataset_fingerprint: "0c632e6881ecf70c",
  request: { alpha: "ema_cross", grid: { fast: "[8,10]", slow: "21" }, objective: "sharpe_ratio", min_trades: 10, test_frac: 0.3, range: { from: "2020-01-01", to: "2024-01-01" } },
  metrics: { objective: "sharpe_ratio", combinations: 2, eligible: 2, best_train: 1.4, best_test: 0.7, rank_correlation: 0.6, in_sample_only: false, split_time: "2023-01-01T00:00:00Z", ...metrics },
  diagnostics: null,
  events: null,
  book: null,
  ...over,
});

const step = (index: number) => ({
  id: `o_12345678#${index}`,
  curve_run: index <= 5 ? "o_12345678" : null,
  index,
  params: { fast: 6 + 2 * index, slow: 21 },
  train: 1.6 - index * 0.2,
  train_metrics: METRICS,
  test: 0.9 - index * 0.2,
  test_metrics: METRICS,
  trades: 60,
  eligible: true,
  rank: index,
});

interface Pc {
  calls: string[][];
  started: string[][];
  /** The events the streamed `optimize` gets, and the end of it. */
  emit: ((event: Record<string, unknown>) => void) | null;
  finish: ((envelope: Envelope) => void) | null;
  cancelled: number;
  /** What `optimize --preview` answers. */
  preview: () => Envelope;
  held: Awaited<ReturnType<typeof runRows>>;
  run: ReturnType<typeof optimization> | null;
  previewGate: (() => Promise<void>) | null;
  /** Holds the answer of the command (`alphas library`, `runs show`) until it is released. */
  gates: Record<string, () => Promise<void>>;
  fails: Record<string, Envelope>;
}
const runRows = () => [] as ReturnType<typeof optimization>[];

let pc: Pc;
const key = (argv: string[]) => argv.slice(0, 2).join(" ");

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    const failed = pc.fails[key(argv)];
    if (failed) return failed;
    await pc.gates[key(argv)]?.();
    if (key(argv) === "alphas library") return ok({ items: [ALPHA] });
    if (key(argv) === "profiles list") return ok({ items: [{ id: "binance_spot", valid: true, profile: { currency: "USDT" } }] });
    if (key(argv) === "metrics list") return ok({ items: [{ key: "total_return", description: "Total return" }, { key: "sharpe_ratio", description: "Sharpe" }] });
    if (key(argv) === "data list") return ok({ items: [{ id: "btc_1d", symbols: ["BTC"], start: "2020-01-01", end: "2024-01-01" }] });
    if (argv[0] === "optimize") {
      if (pc.previewGate) await pc.previewGate();
      return pc.preview();
    }
    if (key(argv) === "runs list") return ok({ total: pc.held.length, page: 1, page_size: 20, items: pc.held });
    if (key(argv) === "runs show") {
      return pc.run && pc.run.id === argv[2] ? ok({ run: pc.run, book: null }) : fail("STORE_ERROR", `run '${argv[2]}' was not found. List them with: vth runs list.`);
    }
    if (key(argv) === "runs steps") return ok({ total: 2, page: 1, page_size: 200, objective: "sharpe_ratio", steps: [step(1), step(2)] });
    if (key(argv) === "runs export") {
      const rank = Number(argv[argv.indexOf("--step") + 1]);
      const content = { datetime: ["2023-01-02T00:00:00Z", "2023-06-01T00:00:00Z", "2023-12-31T00:00:00Z"], equity: [10000, 10000 + 300 * rank, 10000 + 500 * rank] };
      return ok({ what: "equity", content: JSON.stringify(content) });
    }
    return fail("offline", "not served");
  },
  stream(argv, onEvent) {
    pc.started.push(argv);
    pc.emit = (event) => onEvent(event as never);
    const done = new Promise<Envelope>((resolve) => {
      pc.finish = resolve;
    });
    return { cancel: () => void (pc.cancelled += 1), done };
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

function open(address = "/research/optimize/new", over: Partial<Pc> = {}) {
  pc = {
    calls: [],
    started: [],
    emit: null,
    finish: null,
    cancelled: 0,
    preview: () => ok({ alpha: "ema_cross", combinations: 4, problem: null, sample: [] }),
    held: [],
    run: null,
    previewGate: null,
    gates: {},
    fails: {},
    ...over,
  };
  resetOptimizeApi();
  forgetCurrencies();
  setTransport(transport);
  router = createMemoryRouter([{ element: <Probe />, children: [...runsRoutes, { path: "*", element: <p>another page</p> }] }], { initialEntries: [address] });
  return render(
    <I18nProvider>
      <I18nBridge>
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <UpdatingMark />
          <RouterProvider router={router} />
        </QueryClientProvider>
      </I18nBridge>
    </I18nProvider>,
  );
}

const text = (value: string | null) => (value ?? "").replace(/[  ]/g, " ");
const address = () => screen.getByTestId("address").textContent;
const previews = () => pc.calls.filter((argv) => argv[0] === "optimize");
const startButton = () => screen.getByRole("button", { name: /Start optimization/ });
/** Makes the grid of `fast` a list of two values, which the form then asks the server to count. */
async function listFast(values = "8, 10") {
  const modes = await screen.findByRole("radiogroup", { name: "How to search fast" });
  fireEvent.click(within(modes).getByRole("radio", { name: "List" }));
  fireEvent.change(await screen.findByLabelText("Values"), { target: { value: values } });
}

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  setTransport(null);
  resetOptimizeApi();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("the client's translations", () => {
  it("writes the grid as `--grid` text and reads it back", () => {
    expect(gridText({ param: "fast", mode: "list", values: [8, 10] })).toBe("[8,10]");
    expect(gridText({ param: "fast", mode: "range", values: [8, 16, 2] })).toBe("8..16:2");
    expect(gridText({ param: "fast", mode: "fixed", values: [8] })).toBe("8");
    expect(gridRowOf("fast", "[8,10]")).toEqual({ param: "fast", mode: "list", values: [8, 10] });
    expect(gridRowOf("fast", "8..16:2")).toEqual({ param: "fast", mode: "range", values: [8, 16, 2] });
    expect(gridRowOf("fast", "8")).toEqual({ param: "fast", mode: "fixed", values: [8] });
  });

  it("sends the share the search keeps as `test_frac`, or the date, or no split", () => {
    const base = { alpha: "ema_cross", profile: "binance_spot", objective: "sharpe_ratio", start: "2020-01-01", end: "2024-01-01", grid: [], constraint: "", min_trades: 10, max_combos: 500, jobs: 1 };
    expect(bodyOf({ ...base, split: { mode: "fraction", value: 0.7 } }, "btc_1d")).toMatchObject({ test_frac: 0.3, dataset: "btc_1d", range: { from: "2020-01-01", to: "2024-01-01" } });
    expect(bodyOf({ ...base, split: { mode: "date", value: "2023-01-01" } }, null)).toMatchObject({ test_start: "2023-01-01" });
    expect(bodyOf({ ...base, split: { mode: "off", value: null } }, null)).toMatchObject({ no_split: true });
  });

  it("reads the progress line of the job and the overfitting summary of the run", () => {
    expect(progressOf("3/60 {'fast': 12}")).toEqual({ done: 3, total: 60, best: null, best_value: null });
    expect(progressOf("scoring")).toBeNull();
    expect(summaryOf({ objective: "sharpe_ratio", combinations: 2, in_sample_only: true })?.in_sample_only).toBe(true);
    expect(summaryOf(null)).toBeNull();
  });
});

describe("the form", () => {
  it("reads the choices of the PC and fills the form from the first alpha", async () => {
    open();
    await screen.findByRole("button", { name: /Start optimization/ });
    for (const argv of [["alphas", "library"], ["profiles", "list"], ["metrics", "list"], ["data", "list"]]) {
      expect(pc.calls.some((call) => call.join(" ") === argv.join(" "))).toBe(true);
    }
    expect(screen.getByRole("combobox", { name: /Alpha/ })).toHaveTextContent("ema_cross");
    expect(screen.getByRole("combobox", { name: /Profile/ })).toHaveTextContent("binance_spot");
    expect(screen.getByRole("combobox", { name: /Objective/ })).toHaveTextContent(/Sharpe/i);
    expect(screen.getByLabelText("Period from")).toHaveValue("2020-01-01");
    expect(screen.getByLabelText("Period to")).toHaveValue("2024-01-01");
  });

  it("draws the parts of the form while the choices load", async () => {
    let release: () => void = () => undefined;
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    open("/research/optimize/new", { gates: { "alphas library": () => held } });
    expect(await screen.findByLabelText("Loading the alphas and profiles")).toBeInTheDocument();
    expect(screen.getByLabelText("Loading the parameters")).toBeInTheDocument();
    expect(screen.getByLabelText("Loading the start")).toBeInTheDocument();
    await act(async () => release());
    await screen.findByRole("button", { name: /Start optimization/ });
  });

  it("counts the combinations with `optimize --preview`, a FigureBar until the server answers", async () => {
    let release: () => void = () => undefined;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    open();
    await screen.findByRole("button", { name: /Start optimization/ });
    await listFast();
    // Held: the figure is a bar, and Start waits.
    pc.previewGate = () => gate;
    fireEvent.change(screen.getByLabelText("Values"), { target: { value: "8, 10, 12" } });
    const figure = () => screen.getByText("Combinations", { selector: "span" }).closest("[class*=_stat_]") as HTMLElement;
    await waitFor(() => expect(figure().textContent).toContain("Loading"));
    expect(figure().querySelector("[class*=figureBar]")).not.toBeNull();
    expect(startButton()).toBeDisabled();
    await act(async () => release());
    await waitFor(() => expect(text(figure().textContent)).toMatch(/^Combinations4of at most 5,000/));
    expect(startButton()).toBeEnabled();
    expect(previews().at(-1)).toEqual(expect.arrayContaining(["--grid", "fast=[8,10,12]", "--grid", "slow=21", "--preview"]));
  });

  it("refuses a grid the server refuses, with its message, and keeps Start off", async () => {
    open("/research/optimize/new", { preview: () => ok({ alpha: "ema_cross", combinations: 0, problem: "the grid has 9000 combinations; the limit is 500", sample: [] }) });
    await screen.findByRole("button", { name: /Start optimization/ });
    await listFast();
    await screen.findByText(/the grid has 9000 combinations/i);
    expect(startButton()).toBeDisabled();
  });
});

describe("starting", () => {
  it("starts the streamed `optimize`, takes no second press and opens the run where it started", async () => {
    open("/research/optimize/new", { held: [] });
    await screen.findByRole("button", { name: /Start optimization/ });
    await listFast();
    await waitFor(() => expect(startButton()).toBeEnabled());
    const width = startButton().getBoundingClientRect().width;
    fireEvent.click(startButton());
    fireEvent.click(startButton());
    await waitFor(() => expect(pc.started).toHaveLength(1));
    // The width of the button does not change while it starts, and the second press sent nothing.
    expect(startButton().getBoundingClientRect().width).toBe(width);
    expect(startButton()).toBeDisabled();
    expect(pc.started[0]).toEqual(expect.arrayContaining(["optimize", "--alpha", "ema_cross", "--dataset", "btc_1d", "--profile", "binance_spot", "--test-frac", "0.3"]));
    expect(pc.started[0]).not.toContain("--preview");
    // The run shows up in `runs list`: the form opens it.
    const row = optimization({ state: "running", metrics: null, duration_ms: null });
    pc.held = [row];
    pc.run = row;
    await waitFor(() => expect(address()).toBe("/research/optimize/o_12345678"), { timeout: 3000 });
    expect(pc.started).toHaveLength(1);
  });

  it("says why it did not start and keeps what was typed", async () => {
    open();
    await screen.findByRole("button", { name: /Start optimization/ });
    await listFast();
    await waitFor(() => expect(startButton()).toBeEnabled());
    fireEvent.click(startButton());
    await waitFor(() => expect(pc.started).toHaveLength(1));
    await act(async () => pc.finish?.(fail("CONFIG_ERROR", "the alpha has no data")));
    await screen.findByText("The optimization did not start");
    expect(screen.getByText(/the alpha has no data/)).toBeInTheDocument();
    expect(screen.getByLabelText("Values")).toHaveValue("8, 10");
    expect(startButton()).toBeEnabled();
  });
});

describe("the optimization page", () => {
  it("follows the job's progress, then shows the result with its trials from `runs steps`", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date"], shouldAdvanceTime: true });
    open("/research/optimize/new", {});
    await screen.findByRole("button", { name: /Start optimization/ });
    await listFast();
    await waitFor(() => expect(startButton()).toBeEnabled());
    fireEvent.click(startButton());
    await waitFor(() => expect(pc.started).toHaveLength(1));
    const row = optimization({ state: "running", metrics: null, duration_ms: null, request: { ...optimization().request, grid: { fast: "[8,10]", slow: "21" } } });
    pc.held = [row];
    pc.run = row;
    await act(async () => void (await vi.advanceTimersByTimeAsync(1_000)));
    await waitFor(() => expect(address()).toBe("/research/optimize/o_12345678"), { timeout: 4000 });
    await act(async () => pc.emit?.({ event: "progress", stage: "optimize", label: "1/2 {'fast': 8}", percent: 50 }));
    const bar = await screen.findByRole("progressbar", { name: "Trials tried" });
    expect(bar).toBeInTheDocument();
    expect(screen.getByText(/1 of 2/)).toBeInTheDocument();
    // It ends: the page reads the result again and says it is Updated.
    const done = optimization();
    pc.run = done;
    pc.held = [];
    await act(async () => pc.finish?.(ok({ run_id: "o_12345678" })));
    await screen.findByText("Best of 2 trials");
    expect(pc.calls.some((argv) => key(argv) === "runs steps")).toBe(true);
    expect(pc.calls.map((argv) => argv.join(" "))).toContain("runs steps o_12345678 --sort rank --page 1 --page-size 200");
    expect(await screen.findByText("o_12345678#1")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /Test Sharpe ratio/ })).toBeInTheDocument();
    expect(await screen.findByText("Updated")).toBeInTheDocument();
  });

  it("shows a finished optimization of another window: the trials, the split and a way to start again", async () => {
    open("/research/optimize/o_12345678", { run: optimization() });
    await screen.findByText("Best of 2 trials");
    expect(await screen.findByText("o_12345678#2")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Start again" }));
    await waitFor(() => expect(address()).toBe("/research/optimize/new?alpha=ema_cross&from=o_12345678"), { timeout: 4000 });
    await screen.findByRole("button", { name: /Start optimization/ });
    expect(screen.getByText("Settings of o_12345678")).toBeInTheDocument();
  });

  it("says `in-sample only` for an optimization without a split", async () => {
    open("/research/optimize/o_12345678", { run: optimization({}, { in_sample_only: true, best_test: null, rank_correlation: null, split_time: null }) });
    await screen.findByText("Best of 2 trials");
    expect(screen.getAllByText("In-sample only").length).toBeGreaterThan(0);
  });

  it("reads a running optimization of another window again every 10 s and keeps its row", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date"], shouldAdvanceTime: true });
    open("/research/optimize/o_12345678", { run: optimization({ state: "running", metrics: null, duration_ms: null }) });
    await screen.findByRole("progressbar", { name: "Trials tried" });
    await act(async () => void (await vi.advanceTimersByTimeAsync(100)));
    const shown = () => pc.calls.filter((argv) => key(argv) === "runs show").length;
    const first = shown();
    await act(async () => void (await vi.advanceTimersByTimeAsync(10_500)));
    await waitFor(() => expect(shown()).toBe(first + 1));
    pc.run = optimization();
    await act(async () => void (await vi.advanceTimersByTimeAsync(10_500)));
    await screen.findByText("Best of 2 trials");
    const done = shown();
    await act(async () => void (await vi.advanceTimersByTimeAsync(40_000)));
    expect(shown()).toBe(done);
  });

  it("says every bar was used when the request names no period", async () => {
    open("/research/optimize/o_12345678", { run: optimization({ state: "running", metrics: null, duration_ms: null, request: { alpha: "ema_cross", grid: { fast: "[8,10]" }, objective: "sharpe_ratio" } }) });
    await screen.findByRole("progressbar", { name: "Trials tried" });
    expect(screen.getByText("Every bar of the dataset")).toBeInTheDocument();
  });

  it("says a missing optimization does not exist, and shows a failed one with its error", async () => {
    open("/research/optimize/o_gone0000");
    await screen.findByText("This optimization does not exist");
    cleanup();
    open("/research/optimize/o_12345678", { run: optimization({ state: "failed", metrics: null, error: "AlphaError: bad grid" }) });
    await screen.findByText("The optimization failed");
    expect(screen.getByText("AlphaError: bad grid")).toBeInTheDocument();
  });

  it("draws the parts of the page while the first read is on its way", async () => {
    let release: () => void = () => undefined;
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    open("/research/optimize/o_12345678", { run: optimization(), gates: { "runs show": () => held } });
    expect(await screen.findByLabelText("Loading the progress")).toBeInTheDocument();
    expect(screen.getByLabelText("Loading the trials")).toBeInTheDocument();
    await act(async () => release());
    await screen.findByText("Best of 2 trials");
  });
});
