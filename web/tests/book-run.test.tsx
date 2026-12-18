import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { UpdatingMark } from "../src/design/primitives";
import { I18nBridge } from "../src/i18n";
import { I18nProvider } from "../src/lib/i18n";
import { runsRoutes } from "../src/routes/runs";
import { bookResultOf } from "../src/screens/book-form/bookRun";
import { forgetCurrencies } from "../src/screens/runs/client";

// The legs of a book run in its run detail (S-09, Spec 16 section 18.9; Spec 10 section 13.6) on a fake PC: the book's
// metrics and curve first, then one column for each leg with its profile, kind, metrics, rejections and events, a hedge
// leg's realized hedge ratio, and a leg whose curve fails with its error in its own column.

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
  trades: 214,
  fees_paid: 312500,
};

const STOCKS = {
  id: "stocks",
  profile: "vn_stock",
  profile_hash: "0123456789abcdef",
  kind: "stock",
  currency: "VND",
  dataset: "vn30_1d",
  dataset_fingerprint: "aaaaaaaaaaaaaaaa",
  alpha: "vn_momentum",
  params: { lookback: 20 },
  hedge: null,
  weight: 0.8,
  days: 480,
  fills: 150,
  metrics: { ...METRICS, total_return: 0.2211, sharpe_ratio: 1.31 },
  rejections: { UNSETTLED: 3 },
  events: [{ t: "2024-05-02T00:00:00Z", kind: "ex_dividend", detail: { symbol: "AAA", amount: 1200 } }],
  hedge_ratio: null,
};

const HEDGE = {
  id: "hedge",
  profile: "vn_future",
  profile_hash: "fedcba9876543210",
  kind: "future",
  currency: "VND",
  dataset: "vn30f_1d",
  dataset_fingerprint: "bbbbbbbbbbbbbbbb",
  alpha: null,
  params: null,
  hedge: { leg: "stocks", ratio: 0.9, symbol: "VN30F1M" },
  weight: 0.2,
  days: 480,
  fills: 64,
  metrics: { ...METRICS, total_return: -0.0412, sharpe_ratio: -0.4 },
  rejections: {},
  events: [{ t: "2024-06-20T00:00:00Z", kind: "roll", detail: { from: "VN30F2406", to: "VN30F2407" } }],
  hedge_ratio: { target: 0.9, mean: 0.88, min: 0.61, max: 1.04 },
};

const BOOK = {
  name: "vn_hedged",
  currency: "VND",
  common_days: 480,
  days_per_year: 250,
  metrics: METRICS,
  events: [{ t: "2024-09-02T00:00:00Z", kind: "drawdown_stop", detail: {} }],
  legs: [STOCKS, HEDGE],
  assumptions: ["Funding is paid every 8 h.", "Hedge sizing rounds half away from zero."],
};

const run = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  kind: "backtest",
  alpha: "vn_hedged",
  source_hash: "96786eea6d99ed9c",
  dataset: "vn30_1d + vn30f_1d",
  profile: "vn_stock + vn_future",
  state: "succeeded",
  created: "2026-12-06T04:59:14Z",
  duration_ms: 160,
  error: null,
  dataset_fingerprint: "0c632e6881ecf70c",
  request: { name: "vn_hedged", currency: "VND", initial_cash: 1000000000 },
  metrics: METRICS,
  diagnostics: null,
  events: null,
  book: { name: "vn_hedged", legs: 2 },
  ...over,
});

const TIMES = ["2024-01-02T00:00:00Z", "2024-02-01T00:00:00Z", "2024-03-01T00:00:00Z", "2024-04-01T00:00:00Z"];

interface Pc {
  run: ReturnType<typeof run>;
  book: unknown;
  calls: string[][];
  fails: Record<string, Envelope>;
  gate: Promise<void> | null;
}

let pc: Pc;
const key = (argv: string[]) => argv.slice(0, 2).join(" ");
const flag = (argv: string[], name: string) => (argv.includes(name) ? argv[argv.indexOf(name) + 1] : undefined);

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    const failed = pc.fails[`${key(argv)} ${flag(argv, "--leg") ?? ""}`.trim()] ?? pc.fails[key(argv)];
    if (failed) return failed;
    if (key(argv) === "runs show") {
      if (pc.gate) await pc.gate;
      return argv[2] === pc.run.id ? ok({ run: pc.run, book: pc.book }) : fail("STORE_ERROR", `run '${argv[2]}' was not found. List them with: vth runs list.`);
    }
    if (key(argv) === "runs series") {
      const leg = flag(argv, "--leg");
      if (flag(argv, "--what") === "returns") {
        return ok({ timezone: "Asia/Ho_Chi_Minh", currency: "VND", initial_cash: 1000, days: 4, date: TIMES.map((time) => time.slice(0, 10)), equity: [1000, 1040, 990, 1183.4], return: [0, 0.04, -0.0481, 0.1954] });
      }
      if (flag(argv, "--what") === "equity") {
        const scale = leg === "stocks" ? 800 : leg === "hedge" ? 200 : 1000;
        return ok({ datetime: TIMES, equity: [1, 1.04, 0.99, 1.1834].map((v) => v * scale), drawdown: [0, 0, -0.0481, 0], cash: [1, 1, 1, 1] });
      }
      return ok({ total: 0, page: 1, page_size: 25, columns: ["datetime", "symbol", "side", "qty", "price", "value", "fee", "pnl", "reason", "fill_id"], rows: [] });
    }
    if (key(argv) === "profiles list") return ok({ items: [] });
    return fail("offline", "not served");
  },
  stream() {
    return { cancel() {}, done: Promise.resolve(ok({})) };
  },
};

function open(over: Partial<Pc> = {}, id = "r_book0001") {
  pc = { run: run(id), book: BOOK, calls: [], fails: {}, gate: null, ...over };
  forgetCurrencies();
  setTransport(transport);
  const router = createMemoryRouter([{ element: <Outlet />, children: [...runsRoutes, { path: "*", element: <p>another page</p> }] }], { initialEntries: [`/research/runs/${id}`] });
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

const text = (value: string | null) => (value ?? "").replace(/[\u00a0\u202f]/g, " ");
const calls = (name: string) => pc.calls.filter((argv) => key(argv) === name);
const legCard = async (id: string) => (await screen.findByRole("heading", { level: 3, name: `Leg ${id}` })).closest("[data-tone]") as HTMLElement;

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("a book run", () => {
  it("shows the book's metrics and curve first, then one card for each leg", async () => {
    open();
    const strip = await screen.findByRole("group", { name: "Result of the book of r_book0001" });
    expect(text(strip.textContent)).toContain("+18.3 %");
    expect(text(strip.textContent)).toContain("1.42");
    expect(text(strip.textContent)).toContain("CAGR");
    expect(text(strip.textContent)).toContain("480, 250 a year, in VND");
    // The book's three curves on one axis, from its daily returns (`runs series --what returns`).
    expect(await screen.findByRole("slider", { name: "Values of Run r_book0001" })).toBeInTheDocument();
    expect(screen.getByText("Book performance")).toBeInTheDocument();
    const headings = screen.getAllByRole("heading").map((heading) => heading.textContent);
    expect(headings.indexOf("Book")).toBeGreaterThan(-1);
    expect(headings.indexOf("Book")).toBeLessThan(headings.indexOf("Legs"));
    expect(headings.indexOf("Legs")).toBeLessThan(headings.indexOf("Leg stocks"));
    expect(headings.indexOf("Leg stocks")).toBeLessThan(headings.indexOf("Leg hedge"));
    expect(screen.getByText("2 legs, each with its own profile, account and currency")).toBeInTheDocument();
    expect(screen.getByText("Book events")).toBeInTheDocument();
    // The run page has no assumptions panel (UX-08e): the book's assumptions are not drawn.
    expect(screen.queryByText("Hedge sizing rounds half away from zero.")).toBeNull();
  });

  it("reads each leg's curve with --leg and --max-points 600, and the book's daily returns", async () => {
    open();
    await screen.findByRole("group", { name: "Result of leg hedge" });
    const series = calls("runs series").map((argv) => argv.slice(2));
    expect(series).toEqual(
      expect.arrayContaining([
        ["r_book0001", "--what", "equity", "--max-points", "600"],
        ["r_book0001", "--what", "equity", "--leg", "stocks", "--max-points", "600"],
        ["r_book0001", "--what", "equity", "--leg", "hedge", "--max-points", "600"],
        ["r_book0001", "--what", "returns"],
      ]),
    );
    expect(await screen.findByRole("slider", { name: "Values of Leg stocks equity" })).toBeInTheDocument();
    expect(screen.getByRole("slider", { name: "Values of Leg hedge equity" })).toBeInTheDocument();
  });

  it("gives a leg its profile, kind, dataset, role, share, metrics, rejections and events", async () => {
    open();
    const stocks = await legCard("stocks");
    expect(within(stocks).getByText("Stock")).toBeInTheDocument();
    expect(within(stocks).getByText("vn_stock")).toBeInTheDocument();
    expect(within(stocks).getByText("vn30_1d")).toBeInTheDocument();
    expect(within(stocks).getByText("Alpha vn_momentum, lookback 20")).toBeInTheDocument();
    expect(within(stocks).getByText("80 %")).toBeInTheDocument();
    expect(within(stocks).getByText("480 days, 150 fills")).toBeInTheDocument();
    expect(text(within(stocks).getByRole("group", { name: "Result of leg stocks" }).textContent)).toContain("+22.1 %");
    expect(within(stocks).getByText("UNSETTLED")).toBeInTheDocument();
    expect(within(stocks).getByText("3 orders, sells of shares not yet settled were cut")).toBeInTheDocument();
    expect(within(stocks).getByText("Events of leg stocks")).toBeInTheDocument();
    expect(within(stocks).getByText("ex_dividend")).toBeInTheDocument();
    expect(within(stocks).queryByText("Realized hedge ratio")).toBeNull();
    const hedge = await legCard("hedge");
    expect(within(hedge).getByText("Future")).toBeInTheDocument();
    expect(within(hedge).getByText("Hedges leg stocks with VN30F1M, ratio 0.90")).toBeInTheDocument();
    expect(within(hedge).getByText("20 %")).toBeInTheDocument();
    expect(within(hedge).getByText("None.")).toBeInTheDocument();
    expect(text(within(hedge).getByRole("group", { name: "Result of leg hedge" }).textContent)).toContain("-4.1 %");
  });

  it("shows a hedge leg's realized hedge ratio: target, mean, lowest and highest as the PC answered", async () => {
    open();
    const hedge = await legCard("hedge");
    const block = within(hedge).getByText("Realized hedge ratio").parentElement as HTMLElement;
    const pairs = Array.from(block.querySelectorAll("div")).map((cell) => text(cell.textContent));
    expect(pairs).toEqual(expect.arrayContaining(["Target0.90", "Mean0.88", "Lowest0.61", "Highest1.04"]));
  });

  it("shows a dash for a hedge figure and a dataset the PC answered with null", async () => {
    const thin = { ...BOOK, legs: [STOCKS, { ...HEDGE, dataset: null, hedge_ratio: { target: 0.9, mean: null, min: null, max: 1.04 } }] };
    open({ book: thin });
    const hedge = await legCard("hedge");
    const block = within(hedge).getByText("Realized hedge ratio").parentElement as HTMLElement;
    const pairs = Array.from(block.querySelectorAll("div")).map((cell) => text(cell.textContent));
    expect(pairs).toEqual(expect.arrayContaining(["Target0.90", "Mean-", "Lowest-", "Highest1.04"]));
  });

  it("shows the error of a leg whose curve failed in its own card and keeps the book and the other leg", async () => {
    open({ fails: { "runs series hedge": fail("STORE_ERROR", "the series equity@hedge is not stored") } });
    const hedge = await legCard("hedge");
    expect(await within(hedge).findByText("The curve of leg hedge did not load")).toBeInTheDocument();
    expect(within(hedge).getByText(/the series equity@hedge is not stored/)).toBeInTheDocument();
    expect(within(hedge).getByText(/The book and the other leg are not affected/)).toBeInTheDocument();
    // The book, its curves, the other leg and this leg's metrics stay.
    expect(screen.getByRole("group", { name: "Result of the book of r_book0001" })).toBeInTheDocument();
    expect(await screen.findByRole("slider", { name: "Values of Run r_book0001" })).toBeInTheDocument();
    expect(screen.getByRole("slider", { name: "Values of Leg stocks equity" })).toBeInTheDocument();
    expect(within(hedge).getByRole("group", { name: "Result of leg hedge" })).toBeInTheDocument();
  });

  it("draws the loading parts of the run with their names on the first read, then the book", async () => {
    let release = (): void => undefined;
    open({ gate: new Promise<void>((resolve) => (release = resolve)) });
    expect(await screen.findByRole("status", { name: "Loading the metrics" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading the chart" })).toBeInTheDocument();
    release();
    await screen.findByRole("group", { name: "Result of the book of r_book0001" });
    expect(screen.queryByRole("status", { name: "Loading the metrics" })).toBeNull();
  });

  it("reads a running book run again every 10 s with no mark, then marks the book Updated when it ends", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date"], shouldAdvanceTime: true });
    open({ run: run("r_book0002", { state: "running", metrics: null, duration_ms: null, progress: 40 }), book: null }, "r_book0002");
    await screen.findByRole("progressbar", { name: "Progress of run r_book0002" });
    expect(calls("runs series")).toHaveLength(0);
    await act(async () => void (await vi.advanceTimersByTimeAsync(100)));
    await act(async () => void (await vi.advanceTimersByTimeAsync(10_500)));
    await waitFor(() => expect(calls("runs show").length).toBeGreaterThan(1));
    expect(screen.queryByText("Updating")).toBeNull();
    pc.run = run("r_book0002");
    pc.book = BOOK;
    await act(async () => void (await vi.advanceTimersByTimeAsync(10_500)));
    await screen.findByRole("group", { name: "Result of the book of r_book0002" });
    expect(await screen.findByText("Updated")).toBeInTheDocument();
    expect(screen.queryByText("Updating")).toBeNull();
  });

  it("shows a book run whose result has no legs like any run, and reads no leg", async () => {
    open({ book: { name: "vn_hedged", legs: 2, assumptions: [] } });
    expect(await screen.findByRole("group", { name: "Result of r_book0001" })).toBeInTheDocument();
    expect(screen.queryByText("Legs")).toBeNull();
    expect(calls("runs series").every((argv) => !argv.includes("--leg"))).toBe(true);
  });
});

describe("the book of `runs show`", () => {
  it("keeps what the PC answered and reads a missing part as empty, never as a figure", () => {
    const result = bookResultOf(BOOK);
    expect(result?.legs.map((leg) => leg.id)).toEqual(["stocks", "hedge"]);
    expect(result?.legs[1]?.hedge_ratio).toEqual({ target: 0.9, mean: 0.88, min: 0.61, max: 1.04 });
    expect(result?.legs[0]?.rejections).toEqual({ UNSETTLED: 3 });
    expect(result?.currency).toBe("VND");
    const bare = bookResultOf({ legs: [{ id: "a", metrics: { total_return: "x" } }] });
    expect(bare?.legs[0]).toMatchObject({ kind: "spot", dataset: null, params: null, hedge: null, hedge_ratio: null, events: [], rejections: {}, metrics: { total_return: null } });
  });

  it("is no book without legs, or with a leg that has no id", () => {
    expect(bookResultOf(null)).toBeNull();
    expect(bookResultOf({ name: "x", legs: 2 })).toBeNull();
    expect(bookResultOf({ legs: [] })).toBeNull();
    expect(bookResultOf({ legs: [{ profile: "p" }] })).toBeNull();
  });
});
