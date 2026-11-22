import type { ControlState } from "../../api/types";

export const INTERVAL_SECONDS: Record<string, number> = {
  "1m": 60,
  "5m": 300,
  "15m": 900,
  "30m": 1800,
  "60m": 3600,
  "120m": 7200,
  "240m": 14400,
  "1d": 86400,
};

export const DEFAULT_BAR_LENGTH_SECONDS = 3600;

export function getIntervalSeconds(interval?: string | null): number {
  if (!interval) return DEFAULT_BAR_LENGTH_SECONDS;
  return INTERVAL_SECONDS[interval] ?? DEFAULT_BAR_LENGTH_SECONDS;
}

/**
 * Spec 30 Section 6.10.8:
 * Stale when control_state === "running" and phone time minus last_bar
 * is more than 3 bar lengths (interval: 1m 60s, 5m 300, 15m 900, 30m 1800,
 * 60m 3600, 120m 7200, 240m 14400, 1d 86400; unknown: 3600).
 */
export function isPaperStale(
  controlState?: ControlState,
  lastBar?: string | null,
  interval?: string | null,
  now: number = Date.now()
): boolean {
  if (controlState !== "running" || !lastBar) {
    return false;
  }
  const lastBarMs = new Date(lastBar).getTime();
  if (isNaN(lastBarMs)) {
    return false;
  }
  const barLengthSeconds = getIntervalSeconds(interval);
  const maxElapsedMs = 3 * barLengthSeconds * 1000;
  return now - lastBarMs > maxElapsedMs;
}
