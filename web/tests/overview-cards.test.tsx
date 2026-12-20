import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { viewOfStatus } from "../src/api/examples";
import type { Alert, AlertsCounts } from "../src/design/contract/alerts";
import { apiError } from "../src/design/contract/common";
import type { ExamplesApi, LiveAccount, OverviewApi, RecentRun, ResearchPulse } from "../src/design/contract/overview";
import { UpdatingMark } from "../src/design/primitives";
import { TERMS } from "../src/i18n/terms";
import { translate } from "../src/i18n/translate";
import { examplesFlow } from "../src/screens/generate-examples/flow";
import type { HomeAgents, HomeMoreApi, JobLine } from "../src/screens/overview/more";
import { Overview } from "../src/screens/overview/Overview";
import { NowProvider } from "../src/screens/shared/clock";

// Home's new parts (UX11-36): the quick actions, the Agents replying now figure, Needs attention, the Agents card, the
// Jobs card with Cancel, the Research pulse, and the Updated and New marks with Mark as seen. Each new card is its own
// source: it loads and fails on its own.

const NOW = new Date("2026-12-10T12:00:00Z");

const LIVE: LiveAccount[] = [
  { key: "binance:main", environment: "SANDBOX", status: "live" },
  { key: "okx:alt", environment: "LIVE", status: "halted" },
];

const run = (id: string, state: string, created: string): RecentRun => ({
  id, kind: "backtest", alpha: "demo_momentum", state, created,
  total_return: 0.1, sharpe_ratio: 1.2, max_drawdown: -0.1, fee_rate: 0.001, turnover: 2, win_rate: 0.5, round_trips: 3,
});

const RUNS: RecentRun[] = [run("r_1", "succeeded", "2026-12-10T11:00:00Z"), run("r_bad", "failed", "2026-12-10T10:00:00Z")];

const AGENTS: HomeAgents = {
  total: 3,
  replying: 1,
  rows: [
    { id: "analyst", name: "Analyst", enabled: true, replying: true, last_turn: null },
    { id: "trader", name: "Trader", enabled: true, replying: false, last_turn: "2026-12-10T10:00:00Z" },
    { id: "archived", name: "Archived", enabled: false, replying: false, last_turn: null },
  ],
};

const JOBS: JobLine[] = [
  { id: "j_1", kind: "backtest", label: "backtest demo_momentum", state: "running", progress: 40, started: "2026-12-10T11:58:00Z", link: "/research/runs/r_9" },
  { id: "j_2", kind: "download", label: "download example_sim", state: "queued", progress: 0, started: "2026-12-10T11:59:00Z", link: null },
];

const PULSE: ResearchPulse = {
  best: { alpha: "demo_momentum", run: "r_1", sharpe: 1.42 },
  week: { runs: 6, succeeded: 4, failed: 1, running: 1 },
  stale: [{ id: "example_old", last_bar: "2026-12-01T00:00:00Z", reason: "old" }],
  datasets: 2,
};

const CRITICAL: Alert[] = [
  {
    id: "al_7", kind: "paper_stopped", severity: "critical", subject: "paper p_1", message: "The paper session stopped on an error.", time: "2026-12-10T11:30:00Z",
    read: false, read_at: null, count: 1, ref: "p_1", link: "/paper", details: {},
  } as Alert,
];

type HomeApi = OverviewApi & { alerts: () => Promise<AlertsCounts> };

function fakeExamples(): ExamplesApi {
  return { status: async () => viewOfStatus({ generated: true, at: null, done: 5, failed: 0, running: false, guide: null }), generate: vi.fn() };
}

function fakeApi(over: Partial<HomeApi> = {}): HomeApi {
  return {
    alerts: async () => ({ unread: 1, worst: "critical", newest: "al_7" }),
    counts: async () => ({ alphas: 4, runs: 12, datasets: 2 }),
    recentRuns: async () => RUNS,
    paper: async () => ({ state: "none", session_id: null, equity: null, drawdown: null, last_bar: null, alpha: null }),
    live: async () => LIVE,
    jobs: async () => ({ running: 1, queued: 1 }),
    examples: fakeExamples(),
    ...over,
  };
}

function fakeMore(over: Partial<HomeMoreApi> = {}): HomeMoreApi {
  return {
    agents: async () => AGENTS,
    jobList: async () => JOBS,
    cancelJob: vi.fn(async () => undefined),
    pulse: async () => PULSE,
    critical: async () => CRITICAL,
    ...over,
  };
}

beforeEach(() => {
  examplesFlow.dispatch({ type: "reset" });
  examplesFlow.pending = null;
});
afterEach(() => vi.useRealTimers());

/** `more` null renders Home as an app that gives it no reads for the new cards. */
function renderHome(api: HomeApi = fakeApi(), more: HomeMoreApi | null = fakeMore(), props: Partial<Parameters<typeof Overview>[0]> = {}) {
  const calls = { open: vi.fn(), generate: vi.fn(), jobs: vi.fn() };
  const view = render(
    <NowProvider now={NOW}>
      <UpdatingMark />
      <Overview api={api} more={more ?? undefined} now={() => NOW.toISOString()} onOpen={calls.open} onGenerate={calls.generate} onShowJobs={calls.jobs} {...props} />
    </NowProvider>,
  );
  return { ...calls, ...view };
}

const list = (name: string) => screen.findByRole("list", { name });
const rowsOf = async (name: string) => within(await list(name)).getAllByRole("listitem");

describe("the quick actions", () => {
  it("are New alpha, New backtest, Download data and New chat, the first one solid, each opening its page", async () => {
    const { open } = renderHome();
    await list("Now");
    const names = ["New alpha", "New backtest", "Download data", "New chat"];
    for (const name of names) {
      expect(screen.getByRole("button", { name })).toBeInTheDocument();
    }
    fireEvent.click(screen.getByRole("button", { name: "New backtest" }));
    fireEvent.click(screen.getByRole("button", { name: "New chat" }));
    expect(open.mock.calls).toEqual([["/research/runs/book"], ["/chat"]]);
    // Generated already: Generate examples is not offered again.
    expect(screen.queryByRole("button", { name: "Generate examples" })).toBeNull();
  });
});

describe("the figures", () => {
  it("end with Agents replying now, which opens Agents", async () => {
    const { open } = renderHome();
    const figures = within(await list("Now"));
    await waitFor(() => expect(figures.getByRole("button", { name: /^Agents replying now/ })).toHaveTextContent("1"));
    expect(figures.getByRole("button", { name: /^Agents replying now/ })).toHaveTextContent("of 3 agents");
    expect(figures.getAllByRole("listitem")).toHaveLength(5);
    fireEvent.click(figures.getByRole("button", { name: /^Agents replying now/ }));
    expect(open).toHaveBeenCalledWith("/agents");
  });

  it("and the new cards are not drawn when the app gives Home no reads for them", async () => {
    renderHome(fakeApi(), null);
    const figures = within(await list("Now"));
    expect(figures.getAllByRole("listitem")).toHaveLength(4);
    await list("Latest runs");
    for (const name of ["Agents", "Jobs", "Research pulse"]) {
      expect(screen.queryByRole("heading", { name })).toBeNull();
    }
  });
});

describe("Needs attention", () => {
  it("lists the halted account, the critical alert and the failed run in that order, each with its action", async () => {
    const { open } = renderHome();
    const rows = await rowsOf("Needs attention");
    expect(rows.map((row) => row.textContent)).toEqual([
      expect.stringMatching(/^Halted.*okx:alt.*New orders are refused/),
      expect.stringMatching(/^Critical.*paper p_1.*stopped on an error/),
      expect.stringMatching(/^Failed.*r_bad.*demo_momentum, 2 h ago/),
    ]);
    fireEvent.click(within(rows[0] as HTMLElement).getByRole("button", { name: "Resume at PC okx:alt" }));
    fireEvent.click(within(rows[1] as HTMLElement).getByRole("button", { name: "Open paper p_1" }));
    fireEvent.click(within(rows[2] as HTMLElement).getByRole("button", { name: "Open run r_bad" }));
    expect(open.mock.calls).toEqual([["/live/accounts?account=okx%3Aalt"], ["/paper"], ["/research/runs/r_bad"]]);
  });

  it("is not drawn when nothing needs a person", async () => {
    renderHome(fakeApi({ live: async () => [LIVE[0]!], recentRuns: async () => [RUNS[0]!] }), fakeMore({ critical: async () => [] }));
    await list("Agents");
    expect(screen.queryByRole("heading", { name: "Needs attention" })).toBeNull();
  });

  it("reads the critical alerts again when the unread count changes", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let counts = 0;
    const critical = vi.fn(async () => CRITICAL);
    renderHome(fakeApi({ alerts: async () => (++counts === 1 ? { unread: 1, worst: "critical", newest: "al_7" } : { unread: 2, worst: "critical", newest: "al_8" }) }), fakeMore({ critical }));
    await rowsOf("Needs attention");
    expect(critical).toHaveBeenCalledTimes(1);
    await act(async () => vi.advanceTimersByTimeAsync(15_100));
    await waitFor(() => expect(critical).toHaveBeenCalledTimes(2));
  });
});

describe("the Agents card", () => {
  it("says how many reply now, lists who replies first, and opens an agent or its chat", async () => {
    const { open } = renderHome();
    const rows = await rowsOf("Agents");
    expect(screen.getByText("1 of 3 agents replying now")).toBeInTheDocument();
    expect(rows[0]).toHaveTextContent(/Analyst.*Replying now.*Replying/);
    expect(rows[1]).toHaveTextContent(/Trader.*Last turn 2 h ago/);
    expect(rows[2]).toHaveTextContent(/Archived.*Off/);
    // An agent that is off has no Chat.
    expect(within(rows[2] as HTMLElement).queryByRole("button", { name: /^Chat/ })).toBeNull();
    fireEvent.click(within(rows[1] as HTMLElement).getByRole("button", { name: "Chat Trader" }));
    fireEvent.click(within(rows[0] as HTMLElement).getByRole("button", { name: /Open agent Analyst/ }));
    expect(open.mock.calls).toEqual([["/chat?bot=trader"], ["/agents/analyst"]]);
  });

  it("says when no agent replies, and when there is none", async () => {
    renderHome(fakeApi(), fakeMore({ agents: async () => ({ ...AGENTS, replying: 0, rows: AGENTS.rows.map((row) => ({ ...row, replying: false })) }) }));
    expect(await screen.findByText("3 agents, none replying now")).toBeInTheDocument();
  });

  it("is empty with a next step when the PC has no agent", async () => {
    renderHome(fakeApi(), fakeMore({ agents: async () => ({ total: 0, replying: 0, rows: [] }) }));
    expect(await screen.findByText("No agents yet. Make one under Agents.")).toBeInTheDocument();
  });
});

describe("the Jobs card", () => {
  it("lists the jobs that run or wait with their kind, percent and progress bar, and Open shows the jobs list", async () => {
    const { jobs, open } = renderHome();
    const rows = await rowsOf("Jobs");
    expect(rows[0]).toHaveTextContent(/Backtest.*backtest demo_momentum.*40%/);
    expect(within(rows[0] as HTMLElement).getByRole("progressbar", { name: "backtest demo_momentum: 40%" })).toBeInTheDocument();
    expect(rows[1]).toHaveTextContent(/Download.*download example_sim.*Queued/);
    expect(within(rows[1] as HTMLElement).queryByRole("progressbar")).toBeNull();
    fireEvent.click(within(rows[0] as HTMLElement).getByRole("button", { name: /Open backtest demo_momentum/ }));
    expect(open).toHaveBeenCalledWith("/research/runs/r_9");
    fireEvent.click(screen.getByRole("button", { name: "Open Jobs" }));
    expect(jobs).toHaveBeenCalledTimes(1);
  });

  it("cancels a job: the row leaves, and the change made here is not marked Updated", async () => {
    const cancelJob = vi.fn(async () => undefined);
    renderHome(fakeApi(), fakeMore({ cancelJob }));
    const rows = await rowsOf("Jobs");
    fireEvent.click(within(rows[0] as HTMLElement).getByRole("button", { name: "Cancel backtest demo_momentum" }));
    expect(cancelJob).toHaveBeenCalledWith("j_1");
    await waitFor(() => expect(within(screen.getByRole("list", { name: "Jobs" })).getAllByRole("listitem")).toHaveLength(1));
    expect(screen.queryByText(/^Updated:/)).toBeNull();
  });

  it("says nothing is running when no job runs or waits", async () => {
    renderHome(fakeApi(), fakeMore({ jobList: async () => [] }));
    expect(await screen.findByText("Nothing is running. Backtests, optimizations and downloads show here while they work.")).toBeInTheDocument();
  });
});

describe("the Research pulse", () => {
  it("shows the week's best alpha, its runs by state and the stale datasets, each opening its page", async () => {
    const { open } = renderHome();
    const rows = await rowsOf("Research pulse");
    expect(rows[0]).toHaveTextContent(/Best alpha this week.*demo_momentum, Sharpe 1\.42.*r_1/);
    expect(rows[1]).toHaveTextContent(/Runs this week.*4 done, 1 failed, 1 running.*6/);
    expect(rows[2]).toHaveTextContent(/Datasets.*example_old.*1 stale/);
    fireEvent.click(within(rows[0] as HTMLElement).getByRole("button", { name: /Open run r_1/ }));
    fireEvent.click(within(rows[2] as HTMLElement).getByRole("button", { name: /Open Data/ }));
    fireEvent.click(screen.getByRole("button", { name: "Open Research" }));
    expect(open.mock.calls).toEqual([["/research/runs/r_1"], ["/research/datasets"], ["/research/summary"]]);
  });

  it("says every dataset is up to date and that no backtest succeeded this week", async () => {
    renderHome(fakeApi(), fakeMore({ pulse: async () => ({ ...PULSE, best: null, stale: [] }) }));
    const rows = await rowsOf("Research pulse");
    expect(rows[0]).toHaveTextContent("No successful backtest this week");
    expect(rows[2]).toHaveTextContent(/All 2 datasets are up to date.*Up to date/);
  });
});

describe("each new card loads and fails on its own", () => {
  it.each([
    ["agents", "Agents"],
    ["jobList", "Jobs"],
    ["pulse", "Research pulse"],
  ] as const)("a failed %s read says why with Try again, and the other cards keep their data", async (key, title) => {
    let reads = 0;
    const base = fakeMore();
    const failing = async () => {
      reads += 1;
      if (reads === 1) throw apiError("STORE_BUSY", "The store is busy. Try again in a moment.", { retryable: true });
      return (base[key] as () => Promise<unknown>)();
    };
    renderHome(fakeApi(), { ...base, [key]: failing } as HomeMoreApi);
    expect(await screen.findByText(`${title} did not load`)).toBeInTheDocument();
    expect(await list("Latest runs")).toBeInTheDocument();
    expect(await list("Live accounts")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await list(title)).toBeInTheDocument();
    expect(screen.queryByText(`${title} did not load`)).toBeNull();
  });
});

describe("the Updated and New marks", () => {
  it("marks a card whose timed re-read brought other data, names it in one line, and Mark as seen clears it", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let reads = 0;
    renderHome(fakeApi(), fakeMore({ agents: async () => (++reads === 1 ? AGENTS : { ...AGENTS, replying: 0, rows: AGENTS.rows.map((row) => ({ ...row, replying: false })) }) }));
    await rowsOf("Agents");
    expect(screen.queryByText(/^Updated:/)).toBeNull();
    await act(async () => vi.advanceTimersByTimeAsync(30_100));
    expect(await screen.findByText("Updated: Agents")).toBeInTheDocument();
    const card = screen.getByRole("heading", { name: "Agents" }).parentElement as HTMLElement;
    expect(within(card).getByText("Updated")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Mark as seen" }));
    expect(screen.queryByText(/^Updated:/)).toBeNull();
    expect(within(card).queryByText("Updated")).toBeNull();
  });

  it("marks a run that came into Latest runs New until Mark as seen, and no card on a read that brought the same data", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let reads = 0;
    const next = [run("r_new", "succeeded", "2026-12-10T11:59:00Z"), ...RUNS];
    renderHome(fakeApi({ recentRuns: async () => (++reads <= 2 ? RUNS : next) }));
    await rowsOf("Latest runs");
    await act(async () => vi.advanceTimersByTimeAsync(30_100));
    expect(reads).toBe(2);
    expect(screen.queryByText(/^Updated:/)).toBeNull();
    await act(async () => vi.advanceTimersByTimeAsync(30_100));
    expect(await screen.findByText("Updated: Latest runs")).toBeInTheDocument();
    const rows = within(screen.getByRole("list", { name: "Latest runs" })).getAllByRole("listitem");
    expect(within(rows[0] as HTMLElement).getByText("New")).toBeInTheDocument();
    expect(within(rows[1] as HTMLElement).queryByText("New")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Mark as seen" }));
    expect(screen.queryByText("New")).toBeNull();
  });
});

// ---- Vietnamese -----------------------------------------------------------------------------------------------------

const NAMES = ["aria-label", "title", "placeholder", "alt", "data-label"];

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
const DATA = /^(?:[-+]?[\d.,]+ ?x|[-+]?[\d.,]+ ?%|[a-z0-9]+(?:[:_.-][a-z0-9]+)*|vth [a-z ]+)$/;

function missing(texts: readonly string[]): string[] {
  return texts
    .filter((text) => {
      const rest = PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text);
      return /\p{L}/u.test(rest) && !DATA.test(text) && translate(text, "vi") === text;
    })
    .sort();
}

describe("every text of the new parts has a Vietnamese entry", () => {
  it("Home with every new card, Needs attention and the marks", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let reads = 0;
    renderHome(fakeApi({ recentRuns: async () => (++reads === 1 ? RUNS : [run("r_new", "succeeded", "2026-12-10T11:59:00Z"), ...RUNS]) }));
    await rowsOf("Research pulse");
    await act(async () => vi.advanceTimersByTimeAsync(30_100));
    await screen.findByText("Updated: Latest runs");
    // Names of the data (an agent, a job's label, an alert's subject and message from the PC) stay as they are.
    expect(missing(textsOf(document.body))).toEqual([
      "Analyst",
      "Archived",
      "Halt binance:main",
      "The paper session stopped on an error.",
      "Trader",
      "backtest demo_momentum",
      "backtest demo_momentum: 40%",
      "download example_sim",
      "paper p_1",
    ]);
  });

  it("the pulse with no best alpha and nothing stale, an agent with no turn, and no agent replying", async () => {
    const quiet = { ...AGENTS, replying: 0, rows: [{ id: "new", name: "new", enabled: true, replying: false, last_turn: null }] };
    renderHome(fakeApi(), fakeMore({ agents: async () => quiet, pulse: async () => ({ ...PULSE, best: null, stale: [] }) }));
    await screen.findByText("No successful backtest this week");
    await screen.findByText("No turn yet");
    expect(missing(textsOf(document.body))).toEqual(["Halt binance:main", "The paper session stopped on an error.", "backtest demo_momentum", "backtest demo_momentum: 40%", "download example_sim", "paper p_1"]);
  });

  it("the empty and failed new cards", async () => {
    renderHome(fakeApi(), fakeMore({ jobList: async () => [], agents: async () => ({ total: 0, replying: 0, rows: [] }), pulse: () => Promise.reject(apiError("STORE_BUSY", "x")) }));
    await screen.findByText("Research pulse did not load");
    await screen.findByText("No agents yet. Make one under Agents.");
    expect(missing(textsOf(document.body)).filter((text) => text !== "x" && text !== "Halt binance:main" && !/paper p_1|stopped on an error/.test(text))).toEqual([]);
  });
});
