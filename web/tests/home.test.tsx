import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { viewOfStatus } from "../src/api/examples";
import { createHomeApi, recentRunOf } from "../src/api/home";
import { setTransport, type Envelope, type Transport } from "../src/api/transport";
import { actionEntries, screenEntries } from "../src/components/workspace/paletteEntries";
import { routeTableOf } from "../src/components/workspace/routeTable";
import type { AlertsCounts } from "../src/design/contract/alerts";
import { apiError } from "../src/design/contract/common";
import type { ExamplesApi, ExamplesResult, JobCounts, LiveAccount, OverviewApi, PaperSummary, RecentRun } from "../src/design/contract/overview";
import { UpdatingMark } from "../src/design/primitives";
import { areaRoutes } from "../src/routes";
import { homeRoutes } from "../src/routes/home";
import { examplesFlow } from "../src/screens/generate-examples/flow";
import { Overview } from "../src/screens/overview/Overview";
import { NowProvider } from "../src/screens/shared/clock";
import { placeOf, sectionsOf } from "../src/screens/workspace/places";

// ---- the answers of the commands, as a fixture ----------------------------------------------------------------------
const NOW = new Date("2026-12-10T12:00:00Z");

const LIVE: LiveAccount[] = [
  { key: "binance:main", environment: "SANDBOX", status: "live" },
  { key: "okx:alt", environment: "LIVE", status: "halted" },
  { key: "bybit:desk", environment: "SANDBOX", status: "needs_auth" },
];

const PAPER: PaperSummary = { state: "running", session_id: "p_1", alpha: "demo_momentum", equity: 8578.57, drawdown: -0.1709, last_bar: "2026-12-10T11:00:00Z" };

const JOBS: JobCounts = { running: 2, queued: 1 };

/** Five runs as `runs list` answers them: the second has a Sharpe and a turnover that could not be computed. */
const RUNS: RecentRun[] = [
  { id: "r_67341871", kind: "backtest", alpha: "demo_momentum", state: "succeeded", created: "2026-12-10T11:00:00Z", total_return: 0.1834, sharpe_ratio: 1.42, max_drawdown: -0.0912, fee_rate: 0.0042, turnover: 12.3, win_rate: 0.54, round_trips: 132 },
  { id: "r_2", kind: "backtest", alpha: "demo_trend", state: "succeeded", created: "2026-12-10T10:00:00Z", total_return: 0.0, sharpe_ratio: null, max_drawdown: 0.0, fee_rate: 0.0, turnover: null, win_rate: null, round_trips: 0 },
  { id: "r_3", kind: "backtest", alpha: "demo_blend", state: "failed", created: "2026-12-09T10:00:00Z", total_return: null, sharpe_ratio: null, max_drawdown: null, fee_rate: null, turnover: null, win_rate: null, round_trips: null },
  { id: "r_4", kind: "optimization", alpha: "demo_reversion", state: "succeeded", created: "2026-12-08T10:00:00Z", total_return: -0.05, sharpe_ratio: -0.3, max_drawdown: -0.2, fee_rate: 0.01, turnover: 150, win_rate: 0.4, round_trips: 10 },
  { id: "r_5", kind: "backtest", alpha: "demo_momentum", state: "running", created: "2026-12-07T10:00:00Z", total_return: null, sharpe_ratio: null, max_drawdown: null, fee_rate: null, turnover: null, win_rate: null, round_trips: null },
];

const status = (over: Partial<ExamplesStatusShape> = {}) =>
  viewOfStatus({ generated: false, at: null, done: 0, failed: 0, running: false, guide: null, ...over });
type ExamplesStatusShape = Parameters<typeof viewOfStatus>[0];

function fakeExamples(over: Partial<ExamplesApi> = {}): ExamplesApi {
  return { status: async () => status(), generate: vi.fn(() => new Promise<ExamplesResult>(() => undefined)), ...over };
}

/** The reads of Home from a fixture; each can be replaced. */
function fakeApi(over: Partial<OverviewApi & { alerts: () => Promise<AlertsCounts> }> = {}): OverviewApi & { alerts: () => Promise<AlertsCounts> } {
  return {
    alerts: async () => ({ unread: 5, worst: "critical", newest: "al_1047" }),
    counts: async () => ({ alphas: 4, runs: 12, datasets: 2 }),
    recentRuns: async () => RUNS,
    paper: async () => PAPER,
    live: async () => LIVE,
    jobs: async () => JOBS,
    examples: fakeExamples(),
    ...over,
  };
}

/** A promise that is settled from outside: a read the test holds back. */
function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}

// Home (Spec 16 section 18.3): three figures, the live accounts, the five latest runs with their metrics line, the ways
// into the other views and the empty home. Each source loads, and fails, on its own.

beforeEach(() => {
  examplesFlow.dispatch({ type: "reset" });
  examplesFlow.pending = null;
});
afterEach(() => vi.useRealTimers());

function renderHome(api: OverviewApi & { alerts: () => Promise<AlertsCounts> } = fakeApi(), props: Partial<Parameters<typeof Overview>[0]> = {}) {
  const calls = { open: vi.fn(), generate: vi.fn(), jobs: vi.fn() };
  const view = render(
    <NowProvider now={NOW}>
      <UpdatingMark />
      <Overview api={api} now={() => NOW.toISOString()} onOpen={calls.open} onShowJobs={calls.jobs} {...props} />
    </NowProvider>,
  );
  return { ...calls, ...view };
}

const figures = () => within(screen.getByRole("list", { name: "Now" }));
const loaded = () => screen.findByRole("list", { name: "Now" });

describe("the figures", () => {
  it("shows Live accounts, Paper, Jobs running and Unread alerts from the commands' answers", async () => {
    renderHome();
    await waitFor(() => expect(figures().getByRole("button", { name: /^Live accounts/ })).toHaveTextContent("3"));
    expect(figures().getByRole("button", { name: /^Live accounts/ })).toHaveTextContent("1 trading, 1 halted, 1 needs sign-in");
    expect(figures().getByRole("button", { name: /^Paper/ })).toHaveTextContent("Running");
    expect(figures().getByRole("button", { name: /^Paper/ })).toHaveTextContent("equity 8,578.57, drawdown -17.09 %");
    expect(figures().getByRole("button", { name: /^Jobs running/ })).toHaveTextContent("2");
    expect(figures().getByRole("button", { name: /^Jobs running/ })).toHaveTextContent("1 queued");
    expect(figures().getAllByRole("listitem")).toHaveLength(4);
  });

  it("writes the figures as the commands answered, with no total across accounts or currencies", async () => {
    // Two paper equities of two currencies are never added: the figure is the one session's own number.
    renderHome(fakeApi({ paper: async () => ({ ...PAPER, equity: 120.5, drawdown: 0 }) }));
    await loaded();
    expect(await screen.findByText(/equity 120.50, drawdown 0.00 %/)).toBeInTheDocument();
    expect(screen.queryByText(/total equity|combined/i)).toBeNull();
  });

  it("opens Live, Paper and the jobs list from the figures", async () => {
    const { open, jobs } = renderHome(fakeApi(), { liveAddress: "/live" });
    await waitFor(() => expect(figures().getByRole("button", { name: /^Jobs running/ })).toHaveTextContent("2"));
    fireEvent.click(figures().getByRole("button", { name: /^Live accounts/ }));
    fireEvent.click(figures().getByRole("button", { name: /^Paper/ }));
    fireEvent.click(figures().getByRole("button", { name: /^Jobs running/ }));
    expect(open).toHaveBeenNthCalledWith(1, "/live");
    expect(open).toHaveBeenNthCalledWith(2, "/research/runs?kind=paper");
    expect(jobs).toHaveBeenCalledTimes(1);
  });

  it("follows the jobs of the shell without a read", async () => {
    const view = renderHome(fakeApi(), { jobs: { running: 2, queued: 1 } });
    await waitFor(() => expect(figures().getByRole("button", { name: /^Jobs running/ })).toHaveTextContent("2"));
    view.rerender(
      <NowProvider now={NOW}>
        <UpdatingMark />
        <Overview api={fakeApi()} now={() => NOW.toISOString()} onOpen={view.open} onShowJobs={view.jobs} jobs={{ running: 0, queued: 0 }} />
      </NowProvider>,
    );
    await waitFor(() => expect(figures().getByRole("button", { name: /^Jobs running/ })).toHaveTextContent("0"));
  });
});

describe("the accounts and the latest runs", () => {
  it("lists each account with its status and money, and a Halt button on each account not halted", async () => {
    renderHome();
    const list = await screen.findByRole("list", { name: "Live accounts" });
    const rows = within(list).getAllByRole("listitem");
    expect(rows).toHaveLength(3);
    expect(rows[0]).toHaveTextContent("binance:main");
    expect(rows[0]).toHaveTextContent("Sandbox");
    expect(rows[0]).toHaveTextContent("Trading");
    expect(rows[1]).toHaveTextContent("okx:alt");
    expect(rows[1]).toHaveTextContent("Live money");
    expect(rows[1]).toHaveTextContent("Halted");
    expect(rows[2]).toHaveTextContent("Needs authorization");
    expect(screen.getByText("1 account halted")).toBeInTheDocument();
    // Halt is offered for every account that is not halted yet, whatever its status (Spec 16 section 13.1).
    expect(within(rows[0] as HTMLElement).getByRole("button", { name: "Halt binance:main" })).toBeInTheDocument();
    expect(within(rows[1] as HTMLElement).queryByRole("button", { name: /^Halt/ })).toBeNull();
    expect(within(rows[2] as HTMLElement).getByRole("button", { name: /^Halt/ })).toBeInTheDocument();
  });

  it("shows the five latest runs, each with the metrics line in its order and a dash for a missing number", async () => {
    renderHome();
    const list = await screen.findByRole("list", { name: "Latest runs" });
    const rows = within(list).getAllByRole("listitem");
    expect(rows).toHaveLength(5);
    // The label and the figure of each item, in the order of the line.
    const line = (row: HTMLElement) =>
      [...within(row).getByRole("group", { name: /^Result of / }).querySelectorAll("dt, dd:nth-of-type(1)")].map((node) => node.textContent?.replace(/\s+/g, " ").trim()).join("|");
    // Return, Sharpe, MDD, Fee rate / Turnover, Win rate of the round trips: the order of metrics_line.KEYS.
    expect(line(rows[0]!)).toBe("Return|+18.3 %|Sharpe|1.42|MDD|-9.1 %|Fee rate / Turnover|0.42 % / 12.3x|Win rate|54 % of 132");
    // A Sharpe that could not be computed is "-", never 0; so is a turnover.
    expect(line(rows[1]!)).toBe("Return|0.0 %|Sharpe|-|MDD|0.0 %|Fee rate / Turnover|0.00 % / -|Win rate|-");
    expect(line(rows[3]!)).toContain("1.00 % / 150x");
    expect(rows[2]).toHaveTextContent("Failed");
    expect(within(rows[2]!).queryByRole("group", { name: /^Result of / })).toBeNull();
    expect(rows[0]).toHaveTextContent("demo_momentum, 1 h ago");
  });

  it("shows dashes for a finished run with none of the five numbers, as an optimization in `runs list` has", async () => {
    const none = { total_return: null, sharpe_ratio: null, max_drawdown: null, fee_rate: null, turnover: null, win_rate: null, round_trips: null };
    renderHome(fakeApi({ recentRuns: async () => [{ ...RUNS[0]!, id: "r_6", kind: "optimization" as const, ...none }] }));
    const row = within(await screen.findByRole("list", { name: "Latest runs" })).getAllByRole("listitem")[0]!;
    const figures = [...within(row).getByRole("group", { name: "Result of r_6" }).querySelectorAll("dd:nth-of-type(1)")].map((node) => node.textContent?.replace(/\s+/g, " ").trim());
    expect(figures).toEqual(["-", "-", "-", "- / -", "-"]);
  });

  it("opens a run, and Runs from the card's Open link", async () => {
    const { open } = renderHome();
    const list = await screen.findByRole("list", { name: "Latest runs" });
    fireEvent.click(within(list).getByRole("button", { name: /Open run r_67341871/ }));
    expect(screen.queryByRole("button", { name: /^All runs/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /^Open\b.*Runs/ }));
    expect(open).toHaveBeenNthCalledWith(1, "/research/runs/r_67341871");
    expect(open).toHaveBeenNthCalledWith(2, "/research/runs");
  });

  it("lists no more than five runs, whatever the source gave", async () => {
    const many = [...RUNS, { ...RUNS[0]!, id: "r_6" }, { ...RUNS[0]!, id: "r_7" }];
    renderHome(fakeApi({ recentRuns: async () => many }));
    const list = await screen.findByRole("list", { name: "Latest runs" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(5);
  });
});

describe("each source loads and fails on its own", () => {
  const FAILURES: [string, Partial<OverviewApi>, string][] = [
    ["connectors accounts", { live: () => Promise.reject(apiError("CONNECTOR_ERROR", "The accounts could not be read.")) }, "Live accounts did not load"],
    ["paper status", { paper: () => Promise.reject(apiError("PAPER_STORE_LOCKED", "The paper file is locked.")) }, "Paper did not load"],
    ["the jobs", { jobs: () => Promise.reject(apiError("JOBS_UNAVAILABLE", "The jobs could not be read.")) }, "Jobs did not load"],
    ["runs list", { recentRuns: () => Promise.reject(apiError("STORE_BUSY", "The run store is busy.")) }, "Latest runs did not load"],
  ];

  it.each(FAILURES)("a failed %s empties only its part", async (_source, over, title) => {
    renderHome(fakeApi(over));
    expect((await screen.findAllByText(title)).length).toBeGreaterThan(0);
    const names = ["Live accounts", "Latest runs"].filter((name) => `${name} did not load` !== title);
    for (const name of names) {
      expect(await screen.findByRole("list", { name })).toBeInTheDocument();
    }
    // The figures that read the others still have their numbers.
    if (!title.startsWith("Paper")) expect(figures().getByRole("button", { name: /^Paper/ })).toHaveTextContent("Running");
    if (!title.startsWith("Jobs")) expect(figures().getByRole("button", { name: /^Jobs running/ })).toHaveTextContent("2");
    // Not a Home that did not load: that is for a Home with nothing at all.
    expect(screen.queryByText("Home did not load")).toBeNull();
  });

  it("says why, in the command's words, and reads that source again on Try again", async () => {
    let fail = true;
    const recentRuns = vi.fn(async () => {
      if (fail) throw apiError("STORE_BUSY", "The run store is busy.", { retryable: true });
      return RUNS;
    });
    renderHome(fakeApi({ recentRuns }));
    expect(await screen.findByText(/The run store is busy\./)).toBeInTheDocument();
    fail = false;
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("list", { name: "Latest runs" })).toBeInTheDocument();
    expect(recentRuns).toHaveBeenCalledTimes(2);
  });

  it("says that Home did not load when every source failed", async () => {
    const down = () => Promise.reject(apiError("NETWORK", "Cannot reach the PC.", { retryable: true }));
    renderHome(fakeApi({ counts: down, recentRuns: down, paper: down, live: down, jobs: down, alerts: down }));
    expect(await screen.findByText("Home did not load")).toBeInTheDocument();
  });
});

describe("the empty home", () => {
  const empty = { counts: async () => ({ alphas: 0, runs: 0, datasets: 0 }), recentRuns: async () => [], live: async () => [], paper: async () => ({ ...PAPER, state: "none" as const, session_id: null, alpha: null, equity: null, drawdown: null, last_bar: null }) };

  it("is shown when the three counts are 0 and generated is false, and Generate examples asks over Home (SH-31)", async () => {
    const { open } = renderHome(fakeApi(empty));
    expect(await screen.findByText("Nothing here yet.")).toBeInTheDocument();
    expect(screen.getByText("vth data sample")).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Now" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Generate examples" }));
    expect(await screen.findByRole("dialog", { name: "Generate examples" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Home" })).toBeInTheDocument();
    expect(open).not.toHaveBeenCalled();
  });

  it.each([
    ["alphas", { alphas: 1, runs: 0, datasets: 0 }],
    ["runs", { alphas: 0, runs: 1, datasets: 0 }],
    ["datasets", { alphas: 0, runs: 0, datasets: 1 }],
  ])("is not shown when there are %s", async (_name, counts) => {
    renderHome(fakeApi({ ...empty, counts: async () => counts }));
    await loaded();
    expect(screen.queryByText("Nothing here yet.")).toBeNull();
  });

  it("is not shown once the examples were generated, even with nothing left", async () => {
    renderHome(fakeApi({ ...empty, examples: fakeExamples({ status: async () => status({ generated: true, done: 15, at: "2026-12-10T10:00:00Z", guide: "EXAMPLES.md" }) }) }));
    await loaded();
    expect(screen.queryByText("Nothing here yet.")).toBeNull();
    // Generated: Home no longer offers Generate examples in its shortcuts.
    expect(screen.queryByRole("button", { name: "Generate examples" })).toBeNull();
  });

  it("is not claimed when the counts could not be read", async () => {
    renderHome(fakeApi({ ...empty, counts: () => Promise.reject(apiError("STORE_BUSY", "The library could not be read.")) }));
    await loaded();
    expect(screen.queryByText("Nothing here yet.")).toBeNull();
  });

  it("is not claimed when examples status could not be read", async () => {
    renderHome(fakeApi({ ...empty, examples: fakeExamples({ status: () => Promise.reject(apiError("FORBIDDEN_COMMAND", "Not allowed.")) }) }));
    await loaded();
    expect(screen.queryByText("Nothing here yet.")).toBeNull();
  });

  it("waits for examples status before it decides", async () => {
    const held = deferred<ReturnType<typeof status>>();
    renderHome(fakeApi({ ...empty, examples: fakeExamples({ status: () => held.promise }) }));
    await waitFor(() => expect(screen.getAllByRole("status", { name: /^Loading/ }).length).toBeGreaterThan(0));
    expect(screen.queryByText("Nothing here yet.")).toBeNull();
    await act(async () => held.resolve(status()));
    expect(await screen.findByText("Nothing here yet.")).toBeInTheDocument();
  });
});

describe("the ways into the other views", () => {
  it("offers the quick actions of the screens that exist, and Generate examples while nothing was generated", async () => {
    const { open } = renderHome(fakeApi(), { exists: (address) => ["/research/alphas/new", "/research/datasets/download"].includes(address) });
    await loaded();
    expect(screen.getByRole("button", { name: "New alpha" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "New backtest" })).toBeNull();
    expect(screen.queryByRole("button", { name: "New chat" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Download data" }));
    expect(open).toHaveBeenCalledWith("/research/datasets/download");
    fireEvent.click(await screen.findByRole("button", { name: "Generate examples" }));
    expect(await screen.findByRole("dialog", { name: "Generate examples" })).toBeInTheDocument();
    expect(open).toHaveBeenCalledTimes(1);
  });
});

describe("loading, updating and timed re-reads (D-135, Spec 16 section 17.6)", () => {
  it("draws a bar in each figure and rows in each card, with their names, on the first read", async () => {
    const held = deferred<never>();
    const hold = () => held.promise;
    renderHome(fakeApi({ counts: hold, recentRuns: hold, paper: hold, live: hold, jobs: hold, alerts: hold }));
    const bar = within(screen.getByRole("list", { name: "Now" }));
    // The mode is loading while nothing has answered: every card is a loading part with its name.
    expect(screen.getByRole("status", { name: "Loading live accounts" })).toHaveAttribute("data-shape", "rows");
    expect(screen.getByRole("status", { name: "Loading latest runs" })).toHaveAttribute("data-shape", "rows");
    for (const label of ["Live accounts", "Paper", "Jobs running", "Unread alerts"]) {
      expect(bar.getByText(label)).toBeInTheDocument();
    }
    expect(bar.getAllByText("Loading")).toHaveLength(4);
    expect(bar.getAllByRole("listitem")).toHaveLength(4);
  });

  it("draws the part that has not answered while the others show their data", async () => {
    const held = deferred<never>();
    renderHome(fakeApi({ recentRuns: () => held.promise }));
    expect(await screen.findByRole("status", { name: "Loading latest runs" })).toBeInTheDocument();
    expect(await screen.findByRole("list", { name: "Live accounts" })).toBeInTheDocument();
  });

  it("keeps the data on a second read and says Updating after 250 ms", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const second = deferred<typeof RUNS>();
    let reads = 0;
    renderHome(fakeApi({ recentRuns: () => (++reads === 1 ? Promise.resolve(RUNS) : second.promise) }));
    await screen.findByRole("list", { name: "Latest runs" });
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    // The old rows stay, and a quick answer would show nothing.
    expect(screen.getByRole("list", { name: "Latest runs" })).toBeInTheDocument();
    await act(async () => vi.advanceTimersByTimeAsync(100));
    expect(screen.queryByText("Updating")).toBeNull();
    await act(async () => vi.advanceTimersByTimeAsync(200));
    expect(screen.getByText("Updating")).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Latest runs" })).toBeInTheDocument();
    await act(async () => second.resolve(RUNS));
    await waitFor(() => expect(screen.queryByText("Updating")).toBeNull());
  });

  it("shows no mark on a timed re-read", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const held = deferred<typeof PAPER>();
    let reads = 0;
    renderHome(fakeApi({ paper: () => (++reads === 1 ? Promise.resolve(PAPER) : held.promise) }));
    await screen.findByRole("list", { name: "Now" });
    await waitFor(() => expect(figures().getByRole("button", { name: /^Paper/ })).toHaveTextContent("Running"));
    // The paper session is read again every 15 s, and nothing says so.
    await act(async () => vi.advanceTimersByTimeAsync(15_100));
    expect(reads).toBe(2);
    await act(async () => vi.advanceTimersByTimeAsync(1_000));
    expect(screen.queryByText("Updating")).toBeNull();
    expect(figures().getByRole("button", { name: /^Paper/ })).toHaveTextContent("Running");
    await act(async () => held.resolve({ ...PAPER, equity: 9000 }));
    await waitFor(() => expect(figures().getByRole("button", { name: /^Paper/ })).toHaveTextContent("equity 9,000.00"));
  });
});

// ---- the reads and the places of Home ------------------------------------------------------------------------------------

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const failed = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

const RUN_ROW = {
  id: "r_1", kind: "backtest", alpha: "demo_momentum", source_hash: null, dataset: "example_sim", dataset_fingerprint: null, profile: "binance_perp",
  state: "succeeded", created: "2026-12-10T11:00:00Z", duration_ms: 10, error: null, request: {}, diagnostics: null, events: null,
  metrics: { total_return: 0.1834, sharpe_ratio: 1.42, max_drawdown: -0.0912, fee_rate: 0.0042, turnover: 12.3, win_rate: null, round_trips: 0, trades: 3, extra_key: 5 },
};

function commands(answers: Record<string, Envelope> = {}) {
  const argvs: string[][] = [];
  const transport: Transport = {
    async run(argv) {
      argvs.push(argv);
      const key = argv.join(" ");
      if (answers[key]) return answers[key]!;
      if (key === "runs list --page-size 5") return ok({ total: 12, page: 1, page_size: 5, items: [RUN_ROW, { ...RUN_ROW, id: "r_2", kind: "optimization", alpha: null, metrics: null }] });
      if (key === "alphas library") return ok({ items: [{ name: "a" }, { name: "b" }, { name: "c" }] });
      if (key === "data list") return ok({ items: [{ id: "d" }] });
      if (key.startsWith("connectors accounts")) {
        const base = { connector: "binance", account: "main", version: 1, fields: [], live_enabled: false, created_at: "", updated_at: "" };
        return ok({
          accounts: [
            { ...base, key: "binance:main", environment: "LIVE", session: { present: true }, live_enabled: true, halted: false },
            { ...base, key: "binance:old", environment: "SANDBOX", session: { present: false }, halted: false },
            { ...base, key: "okx:alt", environment: "SANDBOX", session: { present: true }, halted: true },
          ],
        });
      }
      if (key === "paper status") return failed("PAPER_ERROR", "There is no paper state in this home yet.");
      return failed("offline", "offline");
    },
    stream: () => ({ cancel() {}, done: Promise.resolve(ok({})) }),
  };
  return { argvs, transport };
}

describe("the reads of Home", () => {
  afterEach(() => setTransport(null));

  it("asks `runs list --page-size 5` once for the latest runs and the count, and nothing else for them", async () => {
    const { argvs, transport } = commands();
    setTransport(transport);
    const api = createHomeApi(() => []);
    const [counts, runs] = await Promise.all([api.counts(), api.recentRuns()]);
    expect(argvs.filter((argv) => argv[0] === "runs")).toEqual([["runs", "list", "--page-size", "5"]]);
    expect(argvs).toContainEqual(["alphas", "library"]);
    expect(argvs).toContainEqual(["data", "list"]);
    // The counts are the three the empty home needs, and no more: no alphas_with_runs, no bars.
    expect(counts).toEqual({ alphas: 3, datasets: 1, runs: 12 });
    expect(runs.map((run) => run.id)).toEqual(["r_1", "r_2"]);
  });

  it("carries the seven keys of the metrics line as the command answers them, null where it has no number", async () => {
    const { transport } = commands();
    setTransport(transport);
    const [first, second] = await createHomeApi(() => []).recentRuns();
    expect(first).toEqual({
      id: "r_1", kind: "backtest", alpha: "demo_momentum", state: "succeeded", created: "2026-12-10T11:00:00Z",
      total_return: 0.1834, sharpe_ratio: 1.42, max_drawdown: -0.0912, fee_rate: 0.0042, turnover: 12.3, win_rate: null, round_trips: 0,
    });
    expect(second).toMatchObject({ kind: "optimization", alpha: "", total_return: null, round_trips: null });
    expect(recentRunOf({ ...RUN_ROW, metrics: { total_return: "x" } } as never).total_return).toBeNull();
  });

  it("reads the accounts as key, environment and status, and the jobs as the shell counts them", async () => {
    const { argvs, transport } = commands();
    setTransport(transport);
    const api = createHomeApi(() => [{ state: "running" }, { state: "running" }, { state: "queued" }, { state: "succeeded" }]);
    expect(await api.live()).toEqual([
      { key: "binance:main", environment: "LIVE", status: "live" },
      { key: "binance:old", environment: "SANDBOX", status: "needs_auth" },
      { key: "okx:alt", environment: "SANDBOX", status: "halted" },
    ]);
    expect(await api.jobs()).toEqual({ running: 2, queued: 1 });
    expect(argvs.some((argv) => argv[0] === "connectors" && argv[1] === "accounts")).toBe(true);
  });

  it("answers no paper state as paper `none`, with no curve", async () => {
    const { transport } = commands();
    setTransport(transport);
    const paper = await createHomeApi(() => []).paper();
    expect(paper).toEqual({ state: "none", session_id: null, equity: null, drawdown: null, last_bar: null, alpha: null });
    expect(Object.keys(paper)).not.toContain("curve");
  });

  it("reads a paper session as its state, equity and drawdown", async () => {
    const session = { session: { id: "p_1", alpha: "demo_momentum", profile: "x", feed: "y" }, control_state: "paused", equity: 100.5, drawdown: -0.02, last_bar: "2026-12-10T11:00:00Z", positions: [] };
    const { transport } = commands({ "paper status": ok(session) });
    setTransport(transport);
    expect(await createHomeApi(() => []).paper()).toMatchObject({ state: "paused", session_id: "p_1", alpha: "demo_momentum", equity: 100.5, drawdown: -0.02 });
  });

  it("fails a source with the command's own words, and the others still answer", async () => {
    const { transport } = commands({ "runs list --page-size 5": failed("STORE_BUSY", "The run store is busy.") });
    setTransport(transport);
    const api = createHomeApi(() => []);
    await expect(api.recentRuns()).rejects.toMatchObject({ view: { code: "STORE_BUSY", message: "The run store is busy.", command: "runs list" } });
    await expect(api.counts()).rejects.toMatchObject({ view: { code: "STORE_BUSY" } });
    expect(await api.live()).toHaveLength(3);
    // The failed read does not stick: asking again asks the command again.
    await expect(api.recentRuns()).rejects.toBeDefined();
  });
});

describe("the routes of Home", () => {
  const table = routeTableOf(areaRoutes);

  it("gives `/` the handle of Home's one view and `/examples` and `/examples/generate` none: they are addresses of that view", () => {
    expect(homeRoutes.map((route) => route.path)).toEqual(["/", "/examples", "/examples/generate"]);
    expect(homeRoutes[0]?.handle).toEqual({ section: "home", view: "overview", label: "Overview", order: 1 });
    expect(homeRoutes[1]?.handle).toBeUndefined();
    expect(homeRoutes[2]?.handle).toBeUndefined();
    expect(table.views.filter((view) => view.section === "home")).toEqual([{ section: "home", view: "overview", label: "Overview", order: 1, address: "/" }]);
    expect(table.paths).toEqual(expect.arrayContaining(["/examples", "/examples/generate"]));
  });

  it("keeps Home the one entry of its section and marks it on /examples", () => {
    const sections = sectionsOf(table.views);
    expect(sections.home.views).toHaveLength(1);
    expect(sections.home.address).toBe("/");
    expect(placeOf(sections, "/examples")).toEqual({ section: "home", view: null });
    expect(placeOf(sections, "/")).toEqual({ section: "home", view: "overview" });
  });

  it("lists Overview as a view of the palette and Generate examples once, as its action", () => {
    expect(screenEntries(table).filter((entry) => entry.label === "Overview")).toHaveLength(1);
    expect(screenEntries(table).some((entry) => entry.address === "/examples")).toBe(false);
    const actions = actionEntries(table).filter((entry) => entry.label === "Generate examples");
    expect(actions).toHaveLength(1);
    expect(actions[0]).toMatchObject({ kind: "action", address: "/examples/generate" });
  });
});

// ---- Vietnamese -----------------------------------------------------------------------------------------------------

import { TERMS } from "../src/i18n/terms";
import { translate } from "../src/i18n/translate";

const NAMES = ["aria-label", "title", "placeholder", "alt", "data-label"];

/** Every text a person can read or hear in `root`: text nodes and the attributes that name things. */
function textsOf(root: ParentNode): string[] {
  const found = new Set<string>();
  const walker = document.createTreeWalker(root as Node, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = (node.textContent ?? "").replace(/\s+/g, " ").trim();
    if (text !== "" && !node.parentElement?.closest("[translate=no], script, style")) found.add(text);
  }
  for (const element of root.querySelectorAll<HTMLElement>("*")) {
    if (element.closest("[translate=no]")) continue;
    for (const name of NAMES) {
      const value = element.getAttribute(name)?.trim();
      if (value) found.add(value);
    }
  }
  return [...found];
}

const PHRASES = [...TERMS].sort((a, b) => b.length - a.length).map((term) => new RegExp(`(?<![\\p{L}\\p{N}_-])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_-])`, "giu"));

/** What is data, not words: a figure with its unit, an id, a command in a code font. */
const DATA = /^(?:[-+]?[\d.,]+ ?(?:% \/ [\d.,]+)?x|[a-z0-9]+(?:[:_.-][a-z0-9]+)*|vth [a-z ]+)$/;

/** A text with no Vietnamese entry that is not a term, a number or a name of the data. */
function missing(texts: readonly string[]): string[] {
  return texts
    .filter((text) => {
      const rest = PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text);
      return /\p{L}/u.test(rest) && !DATA.test(text) && translate(text, "vi") === text;
    })
    .sort();
}

describe("every text of Home and Generate examples has a Vietnamese entry", () => {
  it("Home with its cards, a halted account, a failed card and the examples running", async () => {
    renderHome(fakeApi({ paper: () => Promise.reject(apiError("PAPER_ERROR", "The paper file is locked.")) }));
    await screen.findByRole("list", { name: "Latest runs" });
    // The PC's own message is what it said, in its words.
    // A Halt button names its account: "Halt {}" keeps the term, so the text reads the same in both languages.
    expect(missing(textsOf(document.body))).toEqual(["Halt binance:main", "Halt bybit:desk", "The paper file is locked."]);
  });

  it("Home while it loads and when it is empty", async () => {
    const held = deferred<never>();
    const { unmount } = renderHome(fakeApi({ counts: () => held.promise, recentRuns: () => held.promise, paper: () => held.promise, live: () => held.promise, jobs: () => held.promise }));
    expect(missing(textsOf(document.body))).toEqual([]);
    unmount();
    renderHome(fakeApi({ counts: async () => ({ alphas: 0, runs: 0, datasets: 0 }), recentRuns: async () => [], live: async () => [] }));
    await screen.findByText("Nothing here yet.");
    expect(missing(textsOf(document.body))).toEqual([]);
  });
});

describe("the live accounts' line in Vietnamese", () => {
  it("translates each part and keeps the numbers", () => {
    expect(translate("1 trading, 1 halted, 1 needs sign-in", "vi")).toBe("1 đang giao dịch, 1 đã Halt, 1 cần đăng nhập");
    expect(translate("2 need sign-in, 3 ready", "vi")).toBe("2 cần đăng nhập, 3 sẵn sàng");
    expect(translate("4 trading", "vi")).toBe("4 đang giao dịch");
  });
});
