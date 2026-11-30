import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { EvalRecord, EvalState } from "../src/api/evals";
import { type Envelope, setTransport } from "../src/api/transport";
import { EvalDeltaCard } from "../src/components/evals/EvalDeltaCard";

const ok = <T,>(data: T): Envelope => ({ ok: true, schema: "vt.alphas.evals.v1", data });

const METRICS_BEFORE = { sharpe_ratio: 1.0, cagr: 0.1, max_drawdown: -0.2, win_rate: 0.5, turnover: 10 };
const METRICS_AFTER = { sharpe_ratio: 1.25, cagr: 0.08, max_drawdown: -0.15, win_rate: 0.55, turnover: 12.5 };

function record(state: EvalState, extra: Partial<EvalRecord> = {}): EvalRecord {
  return {
    id: `r-${state}`,
    turn_id: "t".repeat(32),
    session_id: "s1",
    message_id: "m1",
    bot_id: null,
    schedule_id: null,
    origin: "local",
    file: "probe.py",
    alpha: "probe",
    change: "changed",
    state,
    reason: state === "done" || state === "queued" ? null : `reason of ${state}`,
    benchmark: { run_id: "r_bench", dataset: "sample_panel", profile: "binance_spot" },
    check: state === "done" ? { ok: true, causal: true, prefix_status: "pass", lookback_status: "pass", message: null } : null,
    before: state === "done" ? METRICS_BEFORE : null,
    after: state === "done" ? METRICS_AFTER : null,
    created_at: "2026-11-30T08:00:00.000000Z",
    started_at: null,
    finished_at: null,
    ...extra,
  };
}

const calls: string[][] = [];

function show(responses: EvalRecord[][], messageId = "m1") {
  let i = 0;
  setTransport({
    async run(argv) {
      calls.push(argv);
      const evals = responses[Math.min(i, responses.length - 1)];
      i += 1;
      return ok({ enabled: true, evals });
    },
    stream() {
      return { cancel() {}, done: Promise.resolve(ok({})) };
    },
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return render(
    <QueryClientProvider client={client}>
      <EvalDeltaCard sessionId="s1" messageId={messageId} />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  calls.length = 0;
  setTransport(null);
  vi.useRealTimers();
});

describe("EvalDeltaCard", () => {
  it.each(["queued", "running", "failed", "timeout", "skipped"] as EvalState[])("shows the %s state and its reason", async (state) => {
    show([[record(state)]]);
    const card = await screen.findByTestId("eval-card-m1");
    expect(within(card).getByTestId("eval-state")).toHaveTextContent(state);
    if (state !== "queued") expect(within(card).getByTestId("eval-reason")).toHaveTextContent(`reason of ${state}`);
    expect(within(card).queryByTestId("eval-metric-cagr")).toBeNull();
  });

  it("shows the deltas with their signs, formats and colours", async () => {
    show([[record("done")]]);
    const card = await screen.findByTestId("eval-card-m1");
    expect(within(card).getByTestId("eval-causal")).toHaveTextContent("PASS");
    const sharpe = within(card).getByTestId("eval-metric-sharpe_ratio");
    expect(sharpe).toHaveTextContent("Sharpe");
    expect(sharpe).toHaveTextContent("1.25");
    expect(sharpe).toHaveTextContent("1.00");
    expect(within(card).getByTestId("eval-delta-sharpe_ratio")).toHaveTextContent("+0.25");
    expect(within(card).getByTestId("eval-delta-sharpe_ratio")).toHaveClass("text-good");
    expect(within(card).getByTestId("eval-metric-cagr")).toHaveTextContent("8.0%");
    expect(within(card).getByTestId("eval-delta-cagr")).toHaveTextContent("-2.0%");
    expect(within(card).getByTestId("eval-delta-cagr")).toHaveClass("text-bad");
    expect(within(card).getByTestId("eval-metric-max_drawdown")).toHaveTextContent("-15.0%");
    expect(within(card).getByTestId("eval-delta-max_drawdown")).toHaveTextContent("+5.0%");
    expect(within(card).getByTestId("eval-delta-max_drawdown")).toHaveClass("text-good");
    expect(within(card).getByTestId("eval-delta-win_rate")).toHaveTextContent("+5.0%");
    const turnover = within(card).getByTestId("eval-delta-turnover");
    expect(turnover).toHaveTextContent("+2.5");
    expect(turnover).not.toHaveClass("text-good");
    expect(turnover).not.toHaveClass("text-bad");
  });

  it("shows a null Sharpe as n/a and a record without an old revision as new", async () => {
    show([[record("done", { before: null, after: { ...METRICS_AFTER, sharpe_ratio: null } })]]);
    const card = await screen.findByTestId("eval-card-m1");
    const sharpe = within(card).getByTestId("eval-metric-sharpe_ratio");
    expect(sharpe).toHaveTextContent("n/a");
    expect(sharpe).toHaveTextContent("new");
    expect(within(card).getByTestId("eval-delta-sharpe_ratio")).toHaveTextContent("");
  });

  it("shows FAIL when the check found the alpha not causal", async () => {
    show([[record("done", { check: { ok: false, causal: false, prefix_status: "fail", lookback_status: null, message: "uses future data" } })]]);
    expect(await screen.findByTestId("eval-causal")).toHaveTextContent("FAIL");
  });

  it("shows nothing for another reply", async () => {
    show([[record("done")]], "other");
    await waitFor(() => expect(calls.length).toBeGreaterThan(0));
    expect(screen.queryByTestId("eval-card-other")).toBeNull();
  });

  it("polls while a record is open and stops at a final state", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    show([[record("queued")], [record("running")], [record("done")]]);
    await screen.findByTestId("eval-card-m1");
    expect(calls[0]).toEqual(["alphas", "evals", "--session", "s1"]);
    await vi.advanceTimersByTimeAsync(3100);
    await waitFor(() => expect(screen.getByTestId("eval-state")).toHaveTextContent("running"));
    await vi.advanceTimersByTimeAsync(3100);
    await waitFor(() => expect(screen.getByTestId("eval-state")).toHaveTextContent("done"));
    const settled = calls.length;
    await vi.advanceTimersByTimeAsync(10_000);
    expect(calls.length).toBe(settled);
  });
});
