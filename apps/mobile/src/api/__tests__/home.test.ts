import { ApiError } from "../../design/contract/common";
import { CommandError, RemoteError } from "../errors";
import { createHomeApi, errorViewOf, liveAccountOf, paperSummaryOf, recentRunOf, HOME_RUNS } from "../home";
import type { Transport } from "../transport";
import type { ConnectorAccount, PaperStatus, Run } from "../types";

// Home's three reads (Spec 30 section 6.10.2): each its own call to the paired PC, with the arguments the CLI
// takes, and each answer in the shape of the design's contract.

function account(overrides: Partial<ConnectorAccount> = {}): ConnectorAccount {
  return {
    key: "demo:main",
    connector: "demo",
    account: "main",
    environment: "SANDBOX",
    version: 1,
    fields: [],
    session: { present: true, expires_at: null },
    pending: null,
    authenticated_at: "2026-12-01T00:00:00Z",
    live_enabled: false,
    max_order_value: null,
    max_orders_per_day: null,
    max_notional_per_day: null,
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    halted: false,
    ...overrides,
  };
}

function run(id: string, metrics: Run["metrics"] = null): Run {
  return {
    id,
    kind: "backtest",
    alpha: "momentum",
    source_hash: null,
    dataset: "d",
    profile: "p",
    state: "succeeded",
    created: "2026-12-02T00:00:00Z",
    duration_ms: 10,
    error: null,
    dataset_fingerprint: null,
    request: {},
    metrics,
    diagnostics: null,
    events: null,
  };
}

const PAPER: PaperStatus = {
  session: {
    id: "s1",
    started_at: "2026-12-01T00:00:00Z",
    alpha: "momentum",
    params: "",
    profile: "p",
    feed: "f",
    interval: "1h",
    config: "",
    risk: "",
    max_order_value: null,
    max_orders_per_bar: 1,
  },
  control_state: "running",
  flatten_on_stop: false,
  stop_file: false,
  last_bar: "2026-12-02T01:00:00Z",
  equity: 101234.5,
  cash: 1000,
  drawdown: -0.02,
  positions: [],
  counts: { bars: 3, fills: 1, decisions: 2 },
  events: [],
};

function transportOf(answers: Record<string, unknown>) {
  const calls: { argv: string[]; signal: AbortSignal | undefined }[] = [];
  const transport = {
    run: jest.fn(async (args: string[], options?: { signal?: AbortSignal }) => {
      calls.push({ argv: args, signal: options?.signal });
      const answer = answers[args.slice(0, 2).join(" ")];
      if (answer instanceof Error) {
        throw answer;
      }
      return answer;
    }),
    stream: jest.fn(),
  } as unknown as Transport;
  return { transport, calls };
}

const ok = (data: unknown) => ({ ok: true, schema: "vt.test.v1", data });

describe("Home's reads", () => {
  it("asks the PC for the accounts, paper and the five latest runs, one call each", async () => {
    const { transport, calls } = transportOf({
      "connectors accounts": ok({ accounts: [account()] }),
      "paper status": ok(PAPER),
      "runs list": ok({ total: 1, page: 1, page_size: 5, items: [run("r1")] }),
    });
    const api = createHomeApi(transport);

    await api.live();
    await api.paper();
    await api.recentRuns();

    expect(calls.map((call) => call.argv)).toEqual([
      ["connectors", "accounts", "--json"],
      ["paper", "status"],
      ["runs", "list", "--page-size", "5"],
    ]);
    expect(HOME_RUNS).toBe(5);
  });

  it("passes the abort signal on, so a read that is no longer shown stops", async () => {
    const { transport, calls } = transportOf({ "paper status": ok(PAPER) });
    const controller = new AbortController();

    await createHomeApi(transport).paper(controller.signal);

    expect(calls[0]?.signal).toBe(controller.signal);
  });

  it("keeps at most five runs and their metrics line", async () => {
    const items = Array.from({ length: 7 }, (_, i) => run(`r${i}`, { total_return: 0.1, sharpe_ratio: 1.5, round_trips: 4 }));
    const { transport } = transportOf({ "runs list": ok({ total: 7, page: 1, page_size: 5, items }) });

    const runs = await createHomeApi(transport).recentRuns();

    expect(runs.map((r) => r.id)).toEqual(["r0", "r1", "r2", "r3", "r4"]);
    expect(runs[0]).toMatchObject({ total_return: 0.1, sharpe_ratio: 1.5, round_trips: 4, win_rate: null });
  });

  it.each([
    ["live", "connectors accounts"],
    ["paper", "paper status"],
    ["recentRuns", "runs list"],
  ] as const)("fails %s on its own, with the CLI's message and problems", async (method, key) => {
    const answers: Record<string, unknown> = {
      "connectors accounts": ok({ accounts: [] }),
      "paper status": ok(PAPER),
      "runs list": ok({ total: 0, page: 1, page_size: 5, items: [] }),
    };
    answers[key] = new CommandError("STORE_ERROR", "The store is locked", ["wait and retry"]);
    const { transport } = transportOf(answers);
    const api = createHomeApi(transport);

    const error = await api[method]().catch((e: unknown) => e);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).view).toMatchObject({
      code: "STORE_ERROR",
      message: "The store is locked",
      problems: [{ field: "", message: "wait and retry" }],
      retryable: false,
      command: key,
    });
    for (const other of (["live", "paper", "recentRuns"] as const).filter((m) => m !== method)) {
      await expect(api[other]()).resolves.toBeDefined();
    }
  });

  it("says a network failure can be retried", async () => {
    const { transport } = transportOf({ "paper status": new RemoteError("TIMEOUT", "request timed out") });

    const error = await createHomeApi(transport).paper().catch((e: unknown) => e);

    expect((error as ApiError).view).toMatchObject({ code: "TIMEOUT", retryable: true });
  });

  it("reads no paper session as an answer, not a failure", async () => {
    const { transport } = transportOf({ "paper status": new CommandError("PAPER_ERROR", "no paper session") });

    await expect(createHomeApi(transport).paper()).resolves.toMatchObject({ state: "none", session_id: null, equity: null });
  });
});

describe("the answers in the design's shapes", () => {
  it("tells halted, needing sign-in, trading and ready accounts apart", () => {
    expect(liveAccountOf(account({ halted: true, live_enabled: true })).status).toBe("halted");
    expect(liveAccountOf(account({ session: { present: false, expires_at: null }, authenticated_at: null })).status).toBe("needs_auth");
    expect(liveAccountOf(account({ pending: { step_id: "s", started_at: "x", expires_at: null } as ConnectorAccount["pending"] })).status).toBe(
      "needs_auth",
    );
    expect(liveAccountOf(account({ live_enabled: true })).status).toBe("live");
    expect(liveAccountOf(account()).status).toBe("ready");
    expect(liveAccountOf(account({ environment: "LIVE", key: "k" }))).toEqual({ key: "k", environment: "LIVE", status: "ready" });
  });

  it("summarises a paper session and leaves the curve to the screen that draws it", () => {
    expect(paperSummaryOf(PAPER)).toEqual({
      state: "running",
      session_id: "s1",
      equity: 101234.5,
      drawdown: -0.02,
      last_bar: "2026-12-02T01:00:00Z",
      alpha: "momentum",
      curve: null,
    });
    expect(paperSummaryOf({ ...PAPER, session: null }).state).toBe("none");
  });

  it("reads a metric that is not a number as missing", () => {
    expect(recentRunOf(run("r", { total_return: "n/a", sharpe_ratio: null })).total_return).toBeNull();
  });

  it("names the command by its path and never by its arguments", () => {
    expect(errorViewOf(new Error("x"), ["runs", "list", "--page-size", "5"]).command).toBe("runs list");
    expect(errorViewOf(new Error("x"), []).command).toBeNull();
  });
});
