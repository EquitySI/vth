import type { Tone } from "../../design/primitives";
import { EMPTY, formatPercent, formatRatio } from "../shared/format";

// How the Overview writes a run's numbers: a gain with a plus, a loss with its minus, nothing as a dash.

export function formatReturn(value: number | null | undefined): string {
  return formatPercent(value, { sign: true });
}

export function returnTone(value: number | null | undefined): Tone {
  if (value === null || value === undefined || value === 0) {
    return "default";
  }
  return value > 0 ? "success" : "danger";
}

export function formatSharpe(value: number | null | undefined): string {
  return value === null || value === undefined ? EMPTY : formatRatio(value);
}

const RUN_STATE: Record<string, { label: string; tone: Tone }> = {
  succeeded: { label: "Done", tone: "success" },
  running: { label: "Running", tone: "info" },
  failed: { label: "Failed", tone: "danger" },
  cancelled: { label: "Cancelled", tone: "muted" },
  queued: { label: "Queued", tone: "muted" },
};

export function runState(state: string): { label: string; tone: Tone } {
  return RUN_STATE[state] ?? { label: state, tone: "default" };
}

export function kindLabel(kind: "backtest" | "optimization"): string {
  return kind === "backtest" ? "Backtest" : "Optimization";
}
