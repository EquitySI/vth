import { afterEach, describe, expect, it } from "vitest";
import type { BotInfo } from "../src/api/bots";
import type { Job } from "../src/api/jobs";
import type { ResearchSummary } from "../src/api/research";
import { setTransport, type Envelope, type Transport } from "../src/api/transport";
import type { Alert } from "../src/design/contract/alerts";
import type { LiveAccount, RecentRun } from "../src/design/contract/overview";
import { ATTENTION_LIMIT, homeAttention } from "../src/screens/overview/attention";
import { NO_MARKS, fingerprint, marksReducer, type MarkAction, type Marks } from "../src/screens/overview/marks";
import { AGENTS_SHOWN, agentsOf, createHomeMore, criticalOf, jobLinesOf, pulseOf } from "../src/screens/overview/more";

// The rules of Home's new cards (UX11-36), as pure functions: what needs attention and in which order, which reads mark
// a card Updated and a run New, and how the answers of `bots list`, `research summary`, `data list` and `alerts list`
// are cut for Home.

const NOW = new Date("2026-12-10T12:00:00Z");

const run = (id: string, state: string, created: string, alpha = "demo_momentum"): RecentRun => ({
  id, kind: "backtest", alpha, state, created,
  total_return: null, sharpe_ratio: null, max_drawdown: null, fee_rate: null, turnover: null, win_rate: null, round_trips: null,
});

const alert = (id: string, over: Partial<Alert> = {}): Alert => ({
  id, kind: "connector_halted", severity: "critical", subject: `subject ${id}`, message: `message ${id}`, time: "2026-12-10T11:00:00Z",
  read: false, read_at: null, count: 1, ref: "x", link: "/alerts", details: {}, ...over,
} as Alert);

const bot = (id: string, over: Partial<BotInfo> = {}): BotInfo => ({
  id, name: id, description: "", kind: "worker", enabled: true, department: null, is_head: false, harness: "claude",
  platform_access: "none", dir: "", created_at: "", updated_at: "", stats: {}, replying: false, last_spoke_at: null, ...over,
} as BotInfo);

describe("Needs attention", () => {
  const live: LiveAccount[] = [
    { key: "bybit:desk", environment: "SANDBOX", status: "needs_auth" },
    { key: "okx:alt", environment: "LIVE", status: "halted" },
    { key: "binance:main", environment: "SANDBOX", status: "live" },
  ];

  it("lists a halt, then a critical alert, then a run failed in the last day, then a sign-in, each with its one action", () => {
    const items = homeAttention(
      { live, recent: [run("r_old", "failed", "2026-12-08T10:00:00Z"), run("r_bad", "failed", "2026-12-10T09:00:00Z"), run("r_ok", "succeeded", "2026-12-10T10:00:00Z")], critical: [alert("al_9")] },
      NOW,
    );
    expect(items.map((item) => item.id)).toEqual(["halted:okx:alt", "alert:al_9", "run:r_bad", "sign-in:bybit:desk"]);
    expect(items.map((item) => item.word)).toEqual(["Halted", "Critical", "Failed", "Sign in"]);
    expect(items.map((item) => item.action)).toEqual([
      { label: "Resume at PC", address: "/live/accounts?account=okx%3Aalt" },
      { label: "Open", address: "/alerts" },
      { label: "Open run", address: "/research/runs/r_bad" },
      { label: "Open", address: "/live/accounts?account=bybit%3Adesk" },
    ]);
    expect(items[2]?.detail).toBe("demo_momentum, 3 h ago");
  });

  it("leaves out a critical alert that says what a halted row already says, and a read or milder one", () => {
    const critical = [alert("al_1", { ref: "okx:alt" }), alert("al_2", { read: true }), alert("al_3", { severity: "warning" }), alert("al_4")];
    expect(homeAttention({ live, recent: [], critical }, NOW).filter((item) => item.word === "Critical").map((item) => item.id)).toEqual(["alert:al_4"]);
  });

  it("is empty when nothing needs a person, and shows at most six rows", () => {
    expect(homeAttention({ live: [live[2]!], recent: null, critical: undefined }, NOW)).toEqual([]);
    const many = Array.from({ length: 9 }, (_, at) => alert(`al_${at}`));
    expect(homeAttention({ live: [], recent: [], critical: many }, NOW)).toHaveLength(ATTENTION_LIMIT);
  });
});

describe("the Updated and New marks", () => {
  const read = (marks: Marks, key: MarkAction & { type: "read" }) => marksReducer(marks, key);

  it("takes the first read of a card as the start, then marks a card whose data changed, in the line's order", () => {
    let marks = read(NO_MARKS, { type: "read", key: "pulse", data: { best: null } });
    marks = read(marks, { type: "read", key: "live", data: [{ key: "a", status: "live" }] });
    expect(marks.updated).toEqual([]);
    marks = read(marks, { type: "read", key: "pulse", data: { best: { run: "r_1" } } });
    marks = read(marks, { type: "read", key: "live", data: [{ key: "a", status: "halted" }] });
    expect(marks.updated).toEqual(["live", "pulse"]);
    marks = read(marks, { type: "read", key: "live", data: [{ key: "a", status: "live" }] });
    expect(marks.updated).toEqual(["live", "pulse"]);
  });

  it("does not mark the same data read again, or a change made here", () => {
    let marks = read(NO_MARKS, { type: "read", key: "agents", data: { total: 1, replying: 0, rows: [] } });
    marks = read(marks, { type: "read", key: "agents", data: { total: 1, replying: 0, rows: [] } });
    marks = read(marks, { type: "read", key: "jobList", data: [{ id: "j_1", state: "running", progress: 10 }] });
    marks = read(marks, { type: "read", key: "jobList", data: [], own: true });
    expect(marks.updated).toEqual([]);
  });

  it("does not count a job's percent as news, only its state", () => {
    expect(fingerprint("jobList", [{ id: "j_1", state: "running", progress: 10 }])).toBe(fingerprint("jobList", [{ id: "j_1", state: "running", progress: 60 }]));
    expect(fingerprint("jobList", [{ id: "j_1", state: "running" }])).not.toBe(fingerprint("jobList", [{ id: "j_1", state: "queued" }]));
    expect(fingerprint("alerts", { unread: 2, worst: "critical", newest: "al_2" })).toBe("2|al_2");
  });

  it("marks the runs that came into Latest runs New, and Mark as seen clears every mark", () => {
    let marks = read(NO_MARKS, { type: "read", key: "recent", data: [run("r_1", "succeeded", "2026-12-10T10:00:00Z")] });
    expect(marks.fresh).toEqual([]);
    marks = read(marks, { type: "read", key: "recent", data: [run("r_2", "succeeded", "2026-12-10T11:00:00Z"), run("r_1", "succeeded", "2026-12-10T10:00:00Z")] });
    expect(marks.fresh).toEqual(["r_2"]);
    expect(marks.updated).toEqual(["recent"]);
    marks = marksReducer(marks, { type: "seen" });
    expect(marks.updated).toEqual([]);
    expect(marks.fresh).toEqual([]);
    // A run seen once is not New again.
    marks = read(marks, { type: "read", key: "recent", data: [run("r_2", "running", "2026-12-10T11:00:00Z")] });
    expect(marks.fresh).toEqual([]);
  });
});

describe("the answers cut for Home", () => {
  it("lists the agents replying first, then the newest to speak, five at most, with the counts of them all", () => {
    const items = [
      bot("quiet", { last_spoke_at: null }),
      bot("older", { last_spoke_at: "2026-12-09T10:00:00Z" }),
      bot("newer", { last_spoke_at: "2026-12-10T10:00:00Z" }),
      bot("busy", { replying: true }),
      bot("off", { enabled: false }),
      bot("extra", { last_spoke_at: "2026-12-01T10:00:00Z" }),
    ];
    const agents = agentsOf(items);
    expect(agents.total).toBe(6);
    expect(agents.replying).toBe(1);
    expect(agents.rows).toHaveLength(AGENTS_SHOWN);
    expect(agents.rows.map((row) => row.id)).toEqual(["busy", "newer", "older", "extra", "off"]);
    expect(agents.rows[0]).toEqual({ id: "busy", name: "busy", enabled: true, replying: true, last_turn: null });
  });

  const summary: ResearchSummary = {
    since: "2026-12-03T12:00:00Z",
    until: null,
    runs: { total: 40, in_window: 6, by_state: { succeeded: 4, failed: 1, running: 1 }, by_kind: { backtest: 6 } },
    alphas: {
      ran: 2,
      items: [
        { alpha: "trend", runs: 2, failed: 0, last_run_at: null, latest: { id: "r_t", kind: "backtest", state: "succeeded", created: "", dataset: null, profile: null, metrics: { sharpe_ratio: 0.8 } } },
        { alpha: "momentum", runs: 3, failed: 1, last_run_at: null, latest: { id: "r_m", kind: "backtest", state: "succeeded", created: "", dataset: null, profile: null, metrics: { sharpe_ratio: 1.42 } } },
      ],
    },
    strategies: { total: 0, created: 0, versions: 0 },
    days: [],
  };

  it("takes the week's best Sharpe, its runs by state, and the datasets that are old or do not read", () => {
    const sets = [
      { id: "fresh", end: "2026-12-10T00:00:00Z", valid: true, refreshable: true },
      { id: "old", end: "2026-12-01T00:00:00Z", valid: true, refreshable: true },
      { id: "file", end: "2026-01-01T00:00:00Z", valid: true, refreshable: false },
      { id: "broken", end: null, valid: false, refreshable: false },
    ];
    expect(pulseOf(summary, sets, NOW.getTime())).toEqual({
      best: { alpha: "momentum", run: "r_m", sharpe: 1.42 },
      week: { runs: 6, succeeded: 4, failed: 1, running: 1 },
      stale: [
        { id: "old", last_bar: "2026-12-01T00:00:00Z", reason: "old" },
        { id: "broken", last_bar: null, reason: "failed" },
      ],
      datasets: 3,
    });
    expect(pulseOf({ ...summary, alphas: { ran: 0, items: [] } }, [], NOW.getTime()).best).toBeNull();
  });

  it("keeps the unread critical alerts and the jobs that run or wait", () => {
    expect(criticalOf([alert("al_1"), alert("al_2", { severity: "warning" }), alert("al_3", { read: true })]).map((item) => item.id)).toEqual(["al_1"]);
    const job = (id: string, state: Job["state"], kind = "backtest"): Job =>
      ({ id, kind, label: `job ${id}`, state, progress: 42.4, started: "2026-12-10T11:00:00Z", finished: null, result: null, error: null, meta: { run_id: "r_9" }, view: {} }) as unknown as Job;
    expect(jobLinesOf([job("j_3", "queued"), job("j_2", "succeeded"), job("j_1", "running")])).toEqual([
      { id: "j_1", kind: "backtest", label: "job j_1", state: "running", progress: 42, started: "2026-12-10T11:00:00Z", link: "/research/runs/r_9" },
      { id: "j_3", kind: "backtest", label: "job j_3", state: "queued", progress: 42, started: "2026-12-10T11:00:00Z", link: "/research/runs/r_9" },
    ]);
  });
});

describe("the reads of Home's new cards", () => {
  afterEach(() => setTransport(null));

  const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
  const failed = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

  function commands(answers: Record<string, Envelope>) {
    const argvs: string[][] = [];
    const transport: Transport = {
      async run(argv) {
        argvs.push(argv.map(String));
        const key = argv.join(" ");
        const found = Object.entries(answers).find(([prefix]) => key.startsWith(prefix));
        return found ? found[1] : failed("NOT_FOUND", `no answer for ${key}`);
      },
      stream: () => ({ cancel() {}, done: Promise.resolve(ok({})) }),
    };
    setTransport(transport);
    return argvs;
  }

  it("asks `bots list`, `research summary` of the last 7 days with `data list`, and `alerts list --unread --limit 50`", async () => {
    const argvs = commands({
      "bots list": ok({ items: [bot("a", { replying: true })], total: 1 }),
      "research summary": ok(summary),
      "data list": ok({ items: [] }),
      "alerts list": ok({ unread: 1, worst: "critical", newest: "al_1", total: 1, next: null, items: [alert("al_1")] }),
    });
    const more = createHomeMore(() => [], () => NOW.getTime());
    expect((await more.agents()).replying).toBe(1);
    expect((await more.pulse()).week.runs).toBe(6);
    expect((await more.critical()).map((item) => item.id)).toEqual(["al_1"]);
    expect(await more.jobList()).toEqual([]);
    expect(argvs).toContainEqual(["bots", "list"]);
    expect(argvs).toContainEqual(["research", "summary", "--since", "2026-12-03T12:00:00Z"]);
    expect(argvs).toContainEqual(["data", "list"]);
    expect(argvs).toContainEqual(["alerts", "list", "--unread", "--limit", "50"]);
  });

  it("fails a read with the command's own words", async () => {
    commands({ "bots list": failed("STORE_BUSY", "The agent store is busy.") });
    await expect(createHomeMore(() => []).agents()).rejects.toMatchObject({ view: { code: "STORE_BUSY", message: "The agent store is busy.", command: "bots list" } });
  });

  // The summary of this block, kept here so the transport answers it.
  const summary: ResearchSummary = {
    since: null,
    until: null,
    runs: { total: 6, in_window: 6, by_state: { succeeded: 6 }, by_kind: {} },
    alphas: { ran: 0, items: [] },
    strategies: { total: 0, created: 0, versions: 0 },
    days: [],
  };
});
