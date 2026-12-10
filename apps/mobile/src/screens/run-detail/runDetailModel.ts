import type { RunDetailView as RunDetailContent, TradesPage } from "../../design/contract/runs";

// The state of the run detail that is not the PC's: which trades page is loading, and the trades page that was read.
// Pure functions, so every transition has a test.

export interface RunDetailLocal {
  tradesBusy: boolean;
  tradesFailed: boolean;
}

export const initialLocal: RunDetailLocal = { tradesBusy: false, tradesFailed: false };

export type RunDetailAction = { type: "tradesStarted" } | { type: "tradesDone" } | { type: "tradesFailed" };

export function runDetailReducer(local: RunDetailLocal, action: RunDetailAction): RunDetailLocal {
  switch (action.type) {
    case "tradesStarted":
      return { tradesBusy: true, tradesFailed: false };
    case "tradesDone":
      return { ...local, tradesBusy: false };
    case "tradesFailed":
      return { tradesBusy: false, tradesFailed: true };
  }
}

export function withTrades(detail: RunDetailContent, trades: TradesPage): RunDetailContent {
  return { ...detail, trades };
}

export function tradePages(trades: Pick<TradesPage, "total" | "page_size">): number {
  return Math.max(1, Math.ceil(trades.total / trades.page_size));
}

/** A running run is read again this often while its screen is open (Spec 30 section 6.10.4). */
export const RUN_REFRESH_MS = 10_000;
