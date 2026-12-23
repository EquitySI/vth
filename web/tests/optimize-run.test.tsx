import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { newestTrials, type RawTrial, type RawTrials } from "../src/api/research";
import { setTransport } from "../src/api/transport";
import type { ScreenState } from "../src/design/contract/common";
import type { OptimizeApi, OptimizeEvent, OptimizeView } from "../src/design/contract/optimize";
import { I18nBridge } from "../src/i18n";
import { I18nProvider } from "../src/lib/i18n";
import { OptimizeRun, RUNNING_REREAD_MS, type OptimizeRunProps } from "../src/screens/optimize/OptimizeRun";
import { OptimizeRunView, type OptimizeRunViewProps } from "../src/screens/optimize/OptimizeRunView";
import { initialLocal, rankSeries } from "../src/screens/optimize/run";
import { curvePoints, type CurveReader } from "../src/screens/optimize/TrialCurves";
import { curvedTrials, initialTrialsQuery, trialOf, trialsReducer, viewOfTrials } from "../src/screens/optimize/trials";
import { NowProvider } from "../src/screens/shared/clock";

// One optimization (`/research/optimize/:id`, design optimize-run: ready, loading, empty, error, slow, large, realtime,
// result, chart-readout, trial-details, stop-confirm, stopped, failed, missing): its trials from `runs steps --sort rank`
// (at most 200, keyed `<run>#<index>`), Top 5 / Top 20 / All with search, sort and page, the curves of the best 5 only from
// `runs export --step RANK`, its progress while it runs and Stop after the question.

const NOW = "2026-12-18T10:00:00Z";
const ID = "opt_12345678";
const FIGURES = { total_return: 0.21, sharpe_ratio: 1.35, max_drawdown: -0.11, win_rate: 0.56, trades: 120, fee_rate: 0.002, turnover: 4, round_trips: 60 };

const view = (over: Partial<OptimizeView> = {}): OptimizeView => ({
  id: ID,
  state: "succeeded",
  alpha: "mom_fast",
  dataset: "sample_panel",
  start: "2024-01-01",
  end: "2024-06-30",
  profile: "binance_spot",
  objective: "sharpe_ratio",
  grid: [{ param: "lookback", mode: "list", values: [5, 10, 15] }],
  constraint: null,
  min_trades: 10,
  split: { mode: "fraction", value: 0.7 },
  combinations: 12,
  started: "2026-12-17T08:00:00Z",
  duration_ms: 7962,
  error: null,
  progress: null,
  result: { run_id: ID, best_params: { lookback: 10 } },
  summary: {
    objective: "sharpe_ratio",
    combinations: 12,
    eligible: 11,
    best_train: 1.6,
    best_test: 0.9,
    rank_correlation: 0.5,
    test_percentile_of_best: 0.8,
    split_time: "2024-05-01T00:00:00Z",
    in_sample_only: false,
    warning: null,
  },
  steps: null,
  ...over,
});

const raw = (rank: number, over: Partial<RawTrial> = {}): RawTrial => ({
  id: `${ID}#${rank + 2}`,
  curve_run: rank <= 5 ? ID : null,
  index: rank + 2,
  params: { lookback: rank * 5 },
  train: 1.7 - rank * 0.1,
  test: 1 - rank * 0.1,
  trades: 120,
  eligible: true,
  rank,
  error: null,
  train_metrics: { ...FIGURES, sharpe_ratio: 1.7 - rank * 0.1 },
  test_metrics: { ...FIGURES, sharpe_ratio: 1 - rank * 0.1, total_return: 0.3 - rank * 0.01 },
  ...over,
});

const trials = (count: number, over: Partial<RawTrial> = {}): RawTrials => ({
  total: count,
  page: 1,
  page_size: 200,
  objective: "sharpe_ratio",
  steps: Array.from({ length: Math.min(count, 200) }, (_, at) => raw(at + 1, over)),
});

const curveTable = (rank: number) => ({ datetime: ["2024-05-01T00:00:00Z", "2024-05-15T00:00:00Z", "2024-06-30T00:00:00Z"], equity: [10000, 10000 + 100 * rank, 10000 + 200 * rank] });

interface Fake {
  api: OptimizeApi;
  shown: OptimizeView | null;
  emit: ((event: OptimizeEvent) => void) | null;
  cancels: number;
  shows: number;
  curves: [number, string][];
  readTrials: (id: string) => Promise<RawTrials>;
  readCurve: CurveReader;
}

function fake(shown: OptimizeView | null, answer: RawTrials = trials(12)): Fake {
  const out: Fake = {
    shown,
    emit: null,
    cancels: 0,
    shows: 0,
    curves: [],
    readTrials: async () => answer,
    readCurve: async (_id, rank, variant) => {
      out.curves.push([rank, variant]);
      return curveTable(rank);
    },
    api: {} as OptimizeApi,
  };
  out.api = {
    options: async () => ({ alphas: [], profiles: [], objectives: [] }),
    preview: async () => ({ combinations: 0, max_combos: 0 }),
    start: async () => ({ id: ID }),
    show: async () => {
      out.shows += 1;
      if (!out.shown) {
        throw Object.assign(new Error("gone"), { code: "NOT_FOUND" });
      }
      return out.shown;
    },
    steps: async () => ({ total: 0, page: 1, page_size: 25, steps: [] }),
    cancel: async (id: string) => {
      out.cancels += 1;
      return { id };
    },
    subscribe: (_id: string, onEvent: (event: OptimizeEvent) => void) => {
      out.emit = onEvent;
      return () => {
        out.emit = null;
      };
    },
  } as unknown as OptimizeApi;
  return out;
}

const wrap = (child: ReactElement) =>
  render(
    <I18nProvider>
      <I18nBridge>
        <NowProvider now={new Date(NOW)}>{child}</NowProvider>
      </I18nBridge>
    </I18nProvider>,
  );

let navigated: string[];

function openRun(pc: Fake, props: Partial<OptimizeRunProps> = {}) {
  return wrap(<OptimizeRun {...props} api={pc.api} id={ID} now={() => NOW} onNavigate={(to) => navigated.push(to)} readTrials={pc.readTrials} readCurve={pc.readCurve} />);
}

/** The view alone, as the gallery draws one state. */
function drawView(state: ScreenState<OptimizeView>, over: Partial<OptimizeRunViewProps> = {}) {
  const rows = (state.data?.state === "succeeded" ? trials(12).steps : []).map((step) => trialOf(step, ID));
  return wrap(
    <OptimizeRunView
      id={ID}
      state={state}
      trials={rows}
      local={initialLocal}
      query={initialTrialsQuery}
      onQuery={() => undefined}
      readCurve={async (_id, rank) => curveTable(rank)}
      onRetry={() => undefined}
      onAskCancel={() => undefined}
      onKeepRunning={() => undefined}
      onConfirmCancel={() => undefined}
      onChangeSettings={() => undefined}
      onOpen={(to) => navigated.push(to)}
      {...over}
    />,
  );
}

const ready = (data: OptimizeView): ScreenState<OptimizeView> => ({ status: "full", data, error: null, stale: false, fetched_at: NOW, slow: false });
const table = () => screen.findByRole("table", { name: "Trials" });
const rowIds = () => [...document.querySelectorAll("tbody tr")].map((line) => line.querySelector("button")?.textContent?.trim());

beforeEach(() => {
  navigated = [];
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("ready and result", () => {
  it("shows the best of its trials, the indicators, the rank chart, the curves of the best 5 and the trials", async () => {
    const pc = fake(view());
    openRun(pc);
    expect(await screen.findByText("Best of 12 trials")).toBeInTheDocument();
    expect(screen.getByText("Measured on bars the search did not see (test)")).toBeInTheDocument();
    expect(screen.getByText("Train and test, by rank")).toBeInTheDocument();
    expect(await screen.findByText("Curves of the best 5 trials")).toBeInTheDocument();
    await table();
    expect(rowIds().slice(0, 3)).toEqual([`${ID}#3`, `${ID}#4`, `${ID}#5`]);
    // Only the best 5 keep a curve, read on the test side.
    await waitFor(() => expect(pc.curves).toEqual([[1, "test"], [2, "test"], [3, "test"], [4, "test"], [5, "test"]]));
    expect(screen.getAllByText("Curve stored")).toHaveLength(5);
    expect(screen.getAllByText("No curve stored").length).toBeGreaterThan(0);
  });

  it("reads the curves of the whole run when the split is off, and has no test columns", async () => {
    const off = view({ split: { mode: "off", value: null }, summary: { ...view().summary!, in_sample_only: true, best_test: null, rank_correlation: null } });
    const pc = fake(off, trials(6, { test_metrics: null, test: null }));
    openRun(pc);
    await table();
    await waitFor(() => expect(pc.curves.map(([, variant]) => variant)).toEqual(["main", "main", "main", "main", "main"]));
    expect(screen.queryByRole("columnheader", { name: /Test Sharpe ratio/ })).toBeNull();
    expect(screen.getByText("In-sample only: there are no test columns because the split is off.")).toBeInTheDocument();
  });

  it("starts again with these settings on the form", async () => {
    openRun(fake(view()));
    fireEvent.click(await screen.findByRole("button", { name: "Start again" }));
    expect(navigated).toEqual([`/research/alphas/mom_fast?tab=optimize&from=${ID}`]);
  });

  it("lists every optimization of the alpha", async () => {
    openRun(fake(view()));
    fireEvent.click(await screen.findByRole("button", { name: "All optimizations of mom_fast" }));
    expect(navigated).toEqual(["/research/optimize?alpha=mom_fast&period=all"]);
  });
});

describe("inside its alpha's Optimize tab", () => {
  it("shows the result and the trials, and leaves the charts and the settings to its page", async () => {
    const ended = vi.fn();
    openRun(fake(view()), { embedded: true, onEnded: ended });
    expect(await screen.findByText("Best of 12 trials")).toBeInTheDocument();
    await table();
    expect(ended).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("Train and test, by rank")).toBeNull();
    expect(screen.queryByText("Curves of the best 5 trials")).toBeNull();
    expect(screen.queryByText("Settings")).toBeNull();
    expect(screen.queryByRole("heading", { name: `Optimization ${ID}` })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: `Open the page optimization ${ID}` }));
    expect(navigated).toEqual([`/research/optimize/${ID}`]);
  });
});

describe("the newest trials of a run that is going", () => {
  it("are its last page and the one before, by how many it has done", async () => {
    const asked: string[] = [];
    const step = (page: number) => ({ ...raw(1), id: `${ID}#p${page}` });
    setTransport({
      run: async (argv) => {
        const page = Number(argv[argv.indexOf("--page") + 1]);
        asked.push(argv.slice(5).join(" "));
        return { ok: true, schema: "vt.runs.steps.v1", data: { total: 900, done: 450, page, page_size: 200, objective: "sharpe_ratio", steps: [step(page)] } };
      },
      stream: () => ({ cancel() {}, done: new Promise(() => undefined) }),
    });
    expect((await newestTrials(ID)).steps.map((one) => one.id)).toEqual([`${ID}#p2`, `${ID}#p3`]);
    expect(asked).toEqual(["--page 1 --page-size 200", "--page 2 --page-size 200", "--page 3 --page-size 200"]);
    setTransport(null);
  });
});

describe("the trials list", () => {
  it("shows the Top 5, finds a parameter and sorts by a figure", async () => {
    openRun(fake(view(), trials(30)));
    await table();
    expect(screen.getByText("30 trials")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Test Return/ }));
    await waitFor(() => expect(rowIds()[0]).toBe(`${ID}#3`));
    fireEvent.change(screen.getByRole("searchbox", { name: "Search trials" }), { target: { value: "lookback=50" } });
    await waitFor(() => expect(rowIds()).toEqual([`${ID}#12`]));
    expect(screen.getByText("1 of 30 trials")).toBeInTheDocument();
  });

  it("pages a large run and lists at most 200 of its trials", async () => {
    openRun(fake(view({ combinations: 500 }), trials(500)));
    await table();
    expect(screen.getByText("200 of 500 trials")).toBeInTheDocument();
    expect(screen.getByText("The best 200 are listed; 300 more trials ranked lower are kept in the run.")).toBeInTheDocument();
    expect(document.querySelectorAll("tbody tr")).toHaveLength(20);
    expect(curvedTrials(trials(500).steps.map((step) => trialOf(step, ID)), 5)).toHaveLength(5);
  });

  it("works out which trials to show, in which order, on which page", () => {
    const rows = trials(30).steps.map((step) => trialOf(step, ID));
    expect(viewOfTrials(rows, { ...initialTrialsQuery, show: "top5" }).total).toBe(5);
    expect(viewOfTrials(rows, { ...initialTrialsQuery, show: "top20" }).total).toBe(20);
    const second = viewOfTrials(rows, trialsReducer(initialTrialsQuery, { page: 2 }));
    expect(second.rows[0]?.rank).toBe(21);
    const flipped = trialsReducer(initialTrialsQuery, { sortBy: "rank" });
    expect(viewOfTrials(rows, flipped).rows[0]?.rank).toBe(30);
    expect(trialOf(raw(1, { eligible: false }), ID).status).toBe("few-trades");
    expect(trialOf(raw(1, { error: "AlphaError" }), ID).status).toBe("failed");
  });
});

describe("chart-readout and trial-details", () => {
  it("reads out a rank of the chart", async () => {
    drawView(ready(view()), { point: 0 });
    const readout = await screen.findByRole("slider", { name: "Values of Sharpe ratio by rank" });
    expect(readout.getAttribute("aria-valuetext")).toContain("Rank 1");
    const series = rankSeries(trials(12).steps.map((step) => trialOf(step, ID)));
    expect(series?.train.points[0]?.t).toBe(1);
    expect(series?.train.points[0]?.v).toBeCloseTo(1.6);
    expect(series?.test?.points[0]?.v).toBeCloseTo(0.9);
  });

  it("opens the details of a trial: its parameters, both sides and its place", async () => {
    drawView(ready(view()), { detailsOpen: `${ID}#4` });
    const card = await screen.findByRole("dialog", { name: `${ID}#4` });
    expect(within(card).getByText("Test: bars the search did not see")).toBeInTheDocument();
    expect(within(card).getByText("Train: bars the search used")).toBeInTheDocument();
    expect(within(card).getByText("#2")).toBeInTheDocument();
    expect(within(card).getByText("Stored: drawn above")).toBeInTheDocument();
  });

  it("turns a stored curve into its cumulative return", () => {
    const values = curvePoints(curveTable(2))?.map((point) => point.v ?? Number.NaN) ?? [];
    expect(values).toHaveLength(3);
    [0, 0.02, 0.04].forEach((want, at) => expect(values[at]).toBeCloseTo(want));
    expect(curvePoints({ datetime: ["2024-01-01T00:00:00Z"], equity: [1] })).toBeNull();
  });
});

describe("running, realtime and stop", () => {
  const running = () => view({ state: "running", combinations: 12, progress: { done: 3, total: 12, best: { lookback: 10 }, best_value: 1.2 }, result: null, summary: null, duration_ms: null });

  it("shows the progress and says each trial appears as it finishes", async () => {
    openRun(fake(running(), trials(0)));
    expect(await screen.findByRole("progressbar", { name: "Trials tried" })).toBeInTheDocument();
    expect(screen.getByText("Best of 3 trials so far")).toBeInTheDocument();
    expect(await screen.findByText("No trial has finished yet")).toBeInTheDocument();
  });

  it("lists the trials it has finished while it runs, read again with the run", async () => {
    const pc = fake(running(), { ...trials(3, { rank: null }), total: 12 });
    const reads: string[] = [];
    const read = pc.readTrials;
    pc.readTrials = (id) => {
      reads.push(id);
      return read(id);
    };
    openRun(pc);
    await screen.findByRole("progressbar", { name: "Trials tried" });
    const rows = within(await table()).getAllByRole("row");
    expect(rows).toHaveLength(4);
    expect(reads).toEqual([ID]);
    expect(screen.queryByText(/ranked lower are kept in the run/)).toBeNull();
  });

  it("shows the newest trial first while it runs and marks the ones that came in; by rank once it is done", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const going = (count: number) => ({ ...trials(count, { rank: null, curve_run: null }), total: 12 });
    const pc = fake(running());
    let answer = going(2);
    pc.readTrials = async () => answer;
    openRun(pc);
    await table();
    expect(rowIds()).toEqual([`${ID}#4`, `${ID}#3`]);
    expect(screen.queryByText("New")).toBeNull();
    answer = going(4);
    await act(async () => vi.advanceTimersByTimeAsync(RUNNING_REREAD_MS + 100));
    await waitFor(() => expect(rowIds()).toEqual([`${ID}#6`, `${ID}#5`, `${ID}#4`, `${ID}#3`]));
    expect(screen.getAllByText("New")).toHaveLength(2);
    pc.shown = view();
    answer = trials(12);
    await act(async () => pc.emit?.({ type: "finished", id: ID }));
    await waitFor(() => expect(rowIds()[0]).toBe(`${ID}#3`));
    expect(screen.queryByText("New")).toBeNull();
  });

  it("keeps the order the person picked when the run ends", async () => {
    const pc = fake(running(), { ...trials(3, { rank: null, curve_run: null }), total: 12 });
    openRun(pc);
    await table();
    fireEvent.click(screen.getByRole("button", { name: /^Trial/ }));
    await waitFor(() => expect(rowIds()[0]).toBe(`${ID}#3`));
    pc.shown = view();
    await waitFor(() => expect(pc.emit).not.toBeNull());
    await act(async () => pc.emit?.({ type: "finished", id: ID }));
    expect(await screen.findByText("Best of 12 trials")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /^Trial/ })).toHaveAttribute("aria-sort", "ascending");
  });

  it("follows the progress, then reads the result when it ends and marks it Updated", async () => {
    const pc = fake(running());
    openRun(pc);
    await screen.findByRole("progressbar", { name: "Trials tried" });
    await waitFor(() => expect(pc.emit).not.toBeNull());
    await act(async () => pc.emit?.({ type: "progress", id: ID, progress: { done: 9, total: 12, best: { lookback: 15 }, best_value: 1.3 } }));
    expect(await screen.findByText(/9 of 12/)).toBeInTheDocument();
    pc.shown = view();
    await act(async () => pc.emit?.({ type: "finished", id: ID }));
    expect(await screen.findByText("Best of 12 trials")).toBeInTheDocument();
    expect(screen.getByText("Updated")).toBeInTheDocument();
    await table();
  });

  it("asks before it stops, then says it stopped and keeps nothing", async () => {
    const pc = fake(running());
    openRun(pc);
    fireEvent.click(await screen.findByRole("button", { name: "Stop" }));
    const dialog = await screen.findByRole("dialog", { name: "Stop this optimization?" });
    expect(within(dialog).getByText(/The 3 trials done so far are not kept/)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Stop optimization" }));
    expect(await screen.findByText("Stopped at 3 of 12 trials")).toBeInTheDocument();
    expect(pc.cancels).toBe(1);
    fireEvent.click(screen.getByRole("button", { name: "Start again" }));
    expect(navigated).toEqual([`/research/alphas/mom_fast?tab=optimize&from=${ID}`]);
  });

  it("keeps running when the question is closed", async () => {
    openRun(fake(running()));
    fireEvent.click(await screen.findByRole("button", { name: "Stop" }));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Keep running" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.getByRole("progressbar", { name: "Trials tried" })).toBeInTheDocument();
  });
});

describe("loading, slow, error, empty, failed, missing", () => {
  it("draws the parts of the page while it loads, then says it is still working", () => {
    drawView({ status: "loading", data: null, error: null, stale: false, fetched_at: null, slow: false });
    expect(screen.getByLabelText("Loading the progress")).toBeInTheDocument();
    expect(screen.getByLabelText("Loading the trials")).toBeInTheDocument();
    cleanup();
    drawView({ status: "loading", data: null, error: null, stale: false, fetched_at: null, slow: true });
    expect(screen.getByText("Still working...")).toBeInTheDocument();
  });

  it("says the page did not load and offers Try again", () => {
    const retry = vi.fn();
    drawView({ status: "error", data: null, error: { code: "NETWORK", message: "Cannot reach the PC.", problems: [], retryable: true, command: null }, stale: false, fetched_at: null, slow: false }, { onRetry: retry });
    expect(screen.getByText("The optimization did not load")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(retry).toHaveBeenCalled();
  });

  it("says a finished run stored no trial", async () => {
    openRun(fake(view(), trials(0)));
    expect(await screen.findByText("No trials")).toBeInTheDocument();
    expect(screen.getByText("This optimization stored no trial.")).toBeInTheDocument();
  });

  it("shows a failed run with its error and its settings", async () => {
    openRun(fake(view({ state: "failed", error: "AlphaError: lookback must be positive", result: null, summary: null })));
    expect(await screen.findByText("The optimization failed")).toBeInTheDocument();
    expect(screen.getByText("AlphaError: lookback must be positive")).toBeInTheDocument();
    expect(screen.getByText("Settings")).toBeInTheDocument();
  });

  it("says a missing run does not exist and opens the list", () => {
    drawView({ status: "error", data: null, error: { code: "NOT_FOUND", message: "gone", problems: [], retryable: false, command: null }, stale: false, fetched_at: null, slow: false });
    expect(screen.getByText("This optimization does not exist")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Open Optimize" }));
    expect(navigated).toEqual(["/research/optimize"]);
  });
});
