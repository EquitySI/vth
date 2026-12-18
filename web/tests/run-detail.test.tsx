import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { I18nBridge } from "../src/i18n";
import { I18nProvider } from "../src/lib/i18n";
import { runsRoutes } from "../src/routes/runs";
import { forgetCurrencies } from "../src/screens/runs/client";
import { UpdatingMark } from "../src/design/primitives";

// The run detail (S-09, Spec 16 section 18.9) on a fake PC: the metrics line, the equity and drawdown curves from
// `runs series --max-points 600` with their pointer values, the optimization steps from `runs steps`, the setup and the
// checks as rows, the split rule, a book run like any run, a failed and a running run, the delete question and the
// loading parts of D-135.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

const METRICS = {
  total_return: 0.1834,
  sharpe_ratio: 1.42,
  max_drawdown: -0.0912,
  fee_rate: 0.0042,
  turnover: 12.3,
  win_rate: 0.54,
  round_trips: 132,
  cagr: 0.21,
  sortino_ratio: 2.1,
  calmar_ratio: 2.3,
  profit_factor: 1.8,
  max_drawdown_days: 41,
  fees_paid: 312.5,
  trades: 214,
};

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
  request: { alpha: "mom_demo", params: { window: 20 }, initial_cash: 10000, fill_at: "next_open", slippage_bps: 2 },
  metrics: METRICS,
  diagnostics: { bars: 1200, symbols: 3, interval: "1d", checked: true, check_bars: 300, rule_counts: { max_weight: 4 }, rejection_counts: {} },
  events: null,
  book: null,
  ...over,
});

const step = (index: number, over: Record<string, unknown> = {}) => ({
  index,
  params: { window: 10 * index },
  train: 1.5 - index * 0.1,
  train_metrics: { ...METRICS, sharpe_ratio: 1.5 - index * 0.1 },
  test: 0.8 - index * 0.1,
  test_metrics: { ...METRICS, sharpe_ratio: 0.8 - index * 0.1 },
  trades: 60,
  eligible: true,
  rank: index,
  ...over,
});

const TIMES = ["2024-01-02T00:00:00Z", "2024-02-01T00:00:00Z", "2024-03-01T00:00:00Z", "2024-04-01T00:00:00Z"];
const FILL = (id: number) => ["2024-01-03T00:00:00Z", "BTCUSDT", "BUY", 0.5, 42000, 21000, 8.4, null, "entry", `f${id}`];

interface Pc {
  run: ReturnType<typeof run>;
  book: unknown;
  calls: string[][];
  fails: Record<string, Envelope>;
  gate: (() => Promise<void>) | null;
  steps: ReturnType<typeof step>[];
  trades: number;
  deleted: string[];
}

let pc: Pc;
const key = (argv: string[]) => argv.slice(0, 2).join(" ");
const flag = (argv: string[], name: string) => (argv.includes(name) ? argv[argv.indexOf(name) + 1] : undefined);

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    const failed = pc.fails[key(argv)];
    if (failed) return failed;
    if (pc.gate && key(argv) === "runs show") await pc.gate();
    if (key(argv) === "runs show") {
      return argv[2] === pc.run.id ? ok({ run: pc.run, book: pc.book }) : fail("STORE_ERROR", `run '${argv[2]}' was not found. List them with: vth runs list.`);
    }
    if (key(argv) === "runs series") {
      if (flag(argv, "--what") === "equity") {
        return ok({ datetime: TIMES, equity: [10000, 10400, 9900, 11834], drawdown: [0, 0, -0.0481, 0], cash: [1, 1, 1, 1] });
      }
      const page = Number(flag(argv, "--page") ?? 1);
      const size = Number(flag(argv, "--page-size") ?? 25);
      const all = Array.from({ length: pc.trades }, (_, index) => FILL(index + 1));
      return ok({
        total: pc.trades,
        page,
        page_size: size,
        columns: ["datetime", "symbol", "side", "qty", "price", "value", "fee", "pnl", "reason", "fill_id"],
        rows: all.slice((page - 1) * size, page * size),
      });
    }
    if (key(argv) === "runs steps") {
      const page = Number(flag(argv, "--page") ?? 1);
      return ok({ total: pc.steps.length, page, page_size: 25, objective: "sharpe_ratio", steps: pc.steps });
    }
    if (key(argv) === "profiles list") return ok({ items: [{ id: "binance_spot", profile: { currency: "USDT" } }] });
    if (key(argv) === "runs delete") {
      pc.deleted.push(argv[2] ?? "");
      return ok({ deleted: argv[2] });
    }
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

function open(over: Partial<Pc> = {}, address?: string) {
  pc = { run: run("r_aaaaaaaa"), book: null, calls: [], fails: {}, gate: null, steps: [], trades: 60, deleted: [], ...over };
  forgetCurrencies();
  setTransport(transport);
  router = createMemoryRouter([{ element: <Probe />, children: [...runsRoutes, { path: "*", element: <p>another page</p> }] }], {
    initialEntries: [address ?? `/research/runs/${pc.run.id}`],
  });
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
const calls = (name: string) => pc.calls.filter((argv) => key(argv) === name);
const metricOfLabel = (strip: HTMLElement, label: string) => {
  const term = within(strip).getByText(label);
  return text(term.parentElement?.textContent ?? "");
};

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("a finished backtest", () => {
  it("reads the run, the curve at 600 points and the first page of trades", async () => {
    open();
    await screen.findByText("Equity and drawdown");
    expect(calls("runs show")[0]).toEqual(["runs", "show", "r_aaaaaaaa"]);
    expect(calls("runs series").map((argv) => argv.slice(2))).toEqual(
      expect.arrayContaining([
        ["r_aaaaaaaa", "--what", "equity", "--max-points", "600"],
        ["r_aaaaaaaa", "--what", "trades", "--page", "1", "--page-size", "25"],
      ]),
    );
  });

  it("draws the metrics line of the run, a dash for a null", async () => {
    open();
    const strip = await screen.findByRole("group", { name: "Result of r_aaaaaaaa" });
    expect(text(strip.textContent)).toContain("+18.3 %");
    expect(text(strip.textContent)).toContain("1.42");
    expect(text(strip.textContent)).toContain("-9.1 %");
    expect(text(strip.textContent)).toContain("54 % of 132");
    cleanup();
    open({ run: run("r_aaaaaaaa", { metrics: { ...METRICS, sharpe_ratio: null, cagr: null } }) });
    const nulls = await screen.findByRole("group", { name: "Result of r_aaaaaaaa" });
    expect(metricOfLabel(nulls, "CAGR")).toContain("-");
  });

  it("reads equity and drawdown under the pointer, with the currency of the profile", async () => {
    open();
    const equity = await screen.findByRole("slider", { name: "Values of Equity" });
    const live = (control: HTMLElement) => text(control.parentElement?.querySelector('[aria-live="polite"]')?.textContent ?? "");
    expect(live(equity)).toBe("");
    fireEvent.keyDown(equity, { key: "End" });
    expect(live(equity)).toMatch(/Equity 11,834(\.00)? USDT/);
    fireEvent.keyDown(equity, { key: "ArrowLeft" });
    expect(live(equity)).toMatch(/Equity 9,900(\.00)? USDT/);
    const drawdown = screen.getByRole("slider", { name: "Values of Drawdown" });
    fireEvent.keyDown(drawdown, { key: "End" });
    fireEvent.keyDown(drawdown, { key: "ArrowLeft" });
    expect(live(drawdown)).toMatch(/Drawdown -4\.8 %/);
    expect(screen.getByText(/1,200 bars drawn as 4 points/)).toBeInTheDocument();
  });

  it("shows the trades and reads the next page when it is pressed", async () => {
    open();
    const trades = await screen.findByRole("region", { name: "Trades" });
    expect(within(trades).getAllByText("BTCUSDT").length).toBe(25);
    expect(text(screen.getByText(/^Fills 1 to 25 of 60$/).textContent)).toBe("Fills 1 to 25 of 60");
    fireEvent.click(screen.getByRole("button", { name: /^Next/ }));
    await screen.findByText("Fills 26 to 50 of 60");
    expect(calls("runs series").at(-1)?.slice(2)).toEqual(["r_aaaaaaaa", "--what", "trades", "--page", "2", "--page-size", "25"]);
  });

  it("says the setup and the checks as rows", async () => {
    open();
    const request = (await screen.findByText("Request")).closest("section, div") as HTMLElement;
    expect(request).not.toBeNull();
    for (const label of ["Alpha", "Dataset", "Profile", "Parameters", "Starting cash", "Fills at", "Slippage"]) {
      expect(screen.getAllByText(label).length).toBeGreaterThan(0);
    }
    expect(screen.getByText("window 20")).toBeInTheDocument();
    expect(screen.getByText("Passed on 300 bars")).toBeInTheDocument();
    expect(screen.getByText("max_weight 4")).toBeInTheDocument();
    expect(screen.getByText("0c632e6881ecf70c")).toBeInTheDocument();
  });

  it("opens the alpha in the library and runs it again from this run", async () => {
    open();
    await screen.findByText("Equity and drawdown");
    fireEvent.click(screen.getAllByRole("button", { name: /mom_demo/ })[0] as HTMLElement);
    await waitFor(() => expect(address()).toBe("/research/alphas?open=mom_demo"), { timeout: 4000 });
  });
});

describe("a book run", () => {
  it("shows its book-level metrics and curve like any run, with no section of legs", async () => {
    open({ run: run("r_book0000", { alpha: "book", book: { name: "Cash and carry", legs: 2 } }), book: { name: "Cash and carry", legs: 2, assumptions: ["Funding is paid every 8 h."] } });
    const strip = await screen.findByRole("group", { name: "Result of r_book0000" });
    expect(text(strip.textContent)).toContain("+18.3 %");
    expect(await screen.findByRole("slider", { name: "Values of Equity" })).toBeInTheDocument();
    expect(screen.queryByText(/Legs of/)).toBeNull();
    expect(screen.queryByRole("button", { name: /Retry leg|Try the leg/ })).toBeNull();
    expect(calls("runs series").every((argv) => !argv.includes("--leg"))).toBe(true);
  });
});

describe("a failed run", () => {
  it("shows its error and keeps the request", async () => {
    open({ run: run("r_failed00", { state: "failed", metrics: null, diagnostics: null, error: "AlphaError: lookback must be positive" }) });
    await screen.findByText("The run failed");
    expect(screen.getByText("AlphaError: lookback must be positive")).toBeInTheDocument();
    expect(screen.getByText("This run has no metrics: it stopped before it finished.")).toBeInTheDocument();
    expect(screen.getByLabelText("Request as sent to the engine")).toBeInTheDocument();
    expect(calls("runs series")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: /Run again/ }));
    await waitFor(() => expect(address()).toBe("/research/alphas/mom_demo?from=r_failed00"), { timeout: 4000 });
  });
});

describe("a running run", () => {
  it("shows its progress and reads the run again every 10 s, then stops when it ends", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date"], shouldAdvanceTime: true });
    open({ run: run("r_running0", { state: "running", metrics: null, diagnostics: null, duration_ms: null, progress: 40, events: [{ t: "2026-12-06T05:00:00Z", kind: "started" }] }) });
    await screen.findByRole("progressbar", { name: "Progress of run r_running0" });
    expect(calls("runs show")).toHaveLength(1);
    // Let the screen see that the run is going, so its 10 s timer is set.
    await act(async () => void (await vi.advanceTimersByTimeAsync(100)));
    await act(async () => void (await vi.advanceTimersByTimeAsync(10_500)));
    await waitFor(() => expect(calls("runs show")).toHaveLength(2));
    // A timed read leaves no mark.
    expect(screen.queryByText("Updating")).toBeNull();
    pc.run = run("r_running0");
    await act(async () => void (await vi.advanceTimersByTimeAsync(10_500)));
    await screen.findByRole("group", { name: "Result of r_running0" });
    const reads = calls("runs show").length;
    await act(async () => void (await vi.advanceTimersByTimeAsync(40_000)));
    expect(calls("runs show")).toHaveLength(reads);
  });
});

describe("an optimization", () => {
  const optimization = (over: Record<string, unknown> = {}, metrics: Record<string, unknown> = {}) =>
    run("o_12345678", {
      kind: "optimization",
      metrics: { objective: "sharpe_ratio", combinations: 3, in_sample_only: false, best_train: 1.4, best_test: 0.7, rank_correlation: 0.6, split_time: "2024-06-01T00:00:00Z", ...metrics },
      ...over,
    });

  it("reads the steps with `runs steps` and shows them with their out-of-sample columns", async () => {
    open({ run: optimization(), steps: [step(1), step(2), step(3)] });
    const table = await screen.findByRole("region", { name: "Optimization steps" });
    expect(calls("runs steps")[0]?.slice(2)).toEqual(["o_12345678", "--sort", "rank", "--page", "1", "--page-size", "25"]);
    expect(within(table).getAllByRole("row").length).toBeGreaterThanOrEqual(4);
    expect(within(table).getAllByText("Out-of-sample").length).toBe(3);
    expect(within(table).getAllByText("In-sample").length).toBe(3);
    expect(calls("runs series")).toHaveLength(0);
  });

  it("says `in-sample only` when the split is off, and never shows training without test columns otherwise", async () => {
    open({
      run: optimization({}, { in_sample_only: true, best_test: null, rank_correlation: null, split_time: null }),
      steps: [step(1, { test: null, test_metrics: null }), step(2, { test: null, test_metrics: null })],
    });
    const alone = await screen.findByRole("region", { name: "Optimization steps" });
    expect(within(alone).queryByText("Out-of-sample")).toBeNull();
    expect(screen.getAllByText(/In-sample only/).length).toBeGreaterThan(0);
    expect(screen.getByText("In-sample only: there is no out-of-sample line because the split is off.")).toBeInTheDocument();
    cleanup();
    open({ run: optimization(), steps: [step(1), step(2)] });
    const table = await screen.findByRole("region", { name: "Optimization steps" });
    expect(screen.queryByText("In-sample only: there is no out-of-sample line because the split is off.")).toBeNull();
    // Every in-sample line has its out-of-sample line beside it: never training alone.
    expect(within(table).getAllByText("In-sample").length).toBe(within(table).getAllByText("Out-of-sample").length);
  });
});

describe("delete", () => {
  it("asks first, and a double press sends exactly one `runs delete`", async () => {
    open();
    await screen.findByText("Equity and drawdown");
    fireEvent.click(screen.getByRole("button", { name: /^Delete/ }));
    const dialog = await screen.findByRole("dialog");
    expect(calls("runs delete")).toHaveLength(0);
    const confirm = within(dialog).getByRole("button", { name: "Delete run" });
    fireEvent.click(confirm);
    fireEvent.click(confirm);
    await waitFor(() => expect(address()).toBe("/research/runs"), { timeout: 4000 });
    expect(pc.deleted).toEqual(["r_aaaaaaaa"]);
    expect(calls("runs delete")[0]).toEqual(["runs", "delete", "r_aaaaaaaa", "--yes"]);
  });

  it("sends nothing when the question is cancelled", async () => {
    open();
    await screen.findByText("Equity and drawdown");
    fireEvent.click(screen.getByRole("button", { name: /^Delete/ }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(calls("runs delete")).toHaveLength(0);
  });
});

describe("a run that is not there, and a server that does not answer", () => {
  it("says the run no longer exists", async () => {
    open({}, "/research/runs/r_gone0000");
    await screen.findByText("This run no longer exists");
    expect(screen.getByRole("button", { name: "Open Runs" })).toBeInTheDocument();
  });

  it("shows the error and tries again", async () => {
    open({ fails: { "runs show": fail("offline", "The server did not answer.") } });
    await screen.findByText("The run did not load");
    pc.fails = {};
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await screen.findByText("Equity and drawdown");
  });
});

describe("loading parts (D-135, Spec 16 section 17.6)", () => {
  it("draws the named parts of the first read: figures, chart, trades table and setup rows", async () => {
    let release: () => void = () => undefined;
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    open({ gate: () => held });
    expect(await screen.findByLabelText("Loading the metrics")).toBeInTheDocument();
    expect(screen.getByLabelText("Loading the chart")).toBeInTheDocument();
    expect(screen.getByLabelText("Loading the trades")).toBeInTheDocument();
    expect(screen.getByLabelText("Loading the setup and checks")).toBeInTheDocument();
    await act(async () => release());
    await screen.findByText("Equity and drawdown");
    expect(screen.queryByLabelText("Loading the chart")).toBeNull();
  });
});
