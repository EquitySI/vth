/** The evaluations of the alpha files a chat turn changed (`vth alphas evals`, Spec 29 section 9). */
import { useQuery } from "@tanstack/react-query";
import { run } from "./cli";

export type EvalState = "queued" | "running" | "done" | "failed" | "timeout" | "skipped";

export interface EvalMetrics {
  sharpe_ratio: number | null;
  cagr: number | null;
  max_drawdown: number | null;
  win_rate: number | null;
  turnover: number | null;
}

export interface EvalError {
  code: string;
  message: string;
}

export interface EvalCheck {
  ok: boolean;
  causal: boolean | null;
  prefix_status: string | null;
  lookback_status: string | null;
  message: string | null;
}

export interface EvalRecord {
  id: string;
  turn_id: string;
  session_id: string;
  message_id: string | null;
  bot_id: string | null;
  schedule_id: string | null;
  origin: string;
  file: string;
  alpha: string;
  change: "added" | "changed" | "deleted";
  state: EvalState;
  reason: string | null;
  benchmark: { run_id: string; dataset: string | null; profile: string | null } | null;
  check: EvalCheck | EvalError | null;
  before: EvalMetrics | EvalError | null;
  after: EvalMetrics | EvalError | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface EvalsData {
  enabled: boolean;
  evals: EvalRecord[];
}

/** A record that is still waiting or running: its card keeps polling. */
export const isOpen = (r: EvalRecord): boolean => r.state === "queued" || r.state === "running";

export const evalsOf = (sessionId: string): Promise<EvalsData> =>
  run<EvalsData>(["alphas", "evals", "--session", sessionId]);

/** The records of one chat session; polls every 3 s while one is queued or running. */
export const useTurnEvals = (sessionId: string | null | undefined) =>
  useQuery({
    queryKey: ["alpha-evals", sessionId],
    enabled: Boolean(sessionId),
    queryFn: () => evalsOf(sessionId as string),
    retry: false,
    refetchInterval: (query) => ((query.state.data?.evals ?? []).some(isOpen) ? 3000 : false),
  });

export const autoEval = (): Promise<{ enabled: boolean }> => run<{ enabled: boolean }>(["alphas", "auto-eval"]);

/** Turn the switch on or off; only a person's click on the Alphas page sends `on`. */
export const setAutoEval = (on: boolean): Promise<{ enabled: boolean }> =>
  run<{ enabled: boolean }>(["alphas", "auto-eval", on ? "on" : "off"]);
