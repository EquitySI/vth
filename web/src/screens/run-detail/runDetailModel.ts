import type { RunDetailView as RunDetailContent, SeriesPoint, TradesPage } from "../../design/contract/runs";

// The state of the run detail that is not the server's: which trades page is loading, which book
// leg is being asked for again, the delete question, and the data with its "Updated" mark. Pure
// functions, so every transition has a test.

export interface RunDetailLocal {
  tradesBusy: boolean;
  tradesFailed: boolean;
  /** The leg whose series is being asked for again. */
  legBusy: string | null;
  confirmDelete: boolean;
  deleting: boolean;
}

export const initialLocal: RunDetailLocal = {
  tradesBusy: false,
  tradesFailed: false,
  legBusy: null,
  confirmDelete: false,
  deleting: false,
};

export type RunDetailAction =
  | { type: "tradesStarted" }
  | { type: "tradesDone" }
  | { type: "tradesFailed" }
  | { type: "legStarted"; leg: string }
  | { type: "legDone" }
  | { type: "askDelete" }
  | { type: "cancelDelete" }
  | { type: "deleting" };

export function runDetailReducer(local: RunDetailLocal, action: RunDetailAction): RunDetailLocal {
  switch (action.type) {
    case "tradesStarted":
      return { ...local, tradesBusy: true, tradesFailed: false };
    case "tradesDone":
      return { ...local, tradesBusy: false };
    case "tradesFailed":
      return { ...local, tradesBusy: false, tradesFailed: true };
    case "legStarted":
      return { ...local, legBusy: action.leg };
    case "legDone":
      return { ...local, legBusy: null };
    case "askDelete":
      return { ...local, confirmDelete: true };
    case "cancelDelete":
      return { ...local, confirmDelete: false, deleting: false };
    case "deleting":
      return { ...local, deleting: true };
  }
}

/** The detail with the mark of a run that finished while the screen was open. */
export interface RunDetailModel {
  detail: RunDetailContent;
  updated: boolean;
}

export function modelOf(detail: RunDetailContent, updated = false): RunDetailModel {
  return { detail, updated };
}

export function withTrades(model: RunDetailModel, trades: TradesPage): RunDetailModel {
  return { ...model, detail: { ...model.detail, trades } };
}

export function withProgress(model: RunDetailModel, progress: number): RunDetailModel {
  return { ...model, detail: { ...model.detail, run: { ...model.detail.run, progress } } };
}

/** A leg's series arrived after it had failed: the curve is drawn and the error is gone. */
export function withLegSeries(model: RunDetailModel, leg: string, points: SeriesPoint[]): RunDetailModel {
  const book = model.detail.book;
  if (!book) {
    return model;
  }
  const errors = Object.fromEntries(Object.entries(book.leg_errors).filter(([key]) => key !== leg));
  return {
    ...model,
    detail: { ...model.detail, book: { ...book, leg_equity: { ...book.leg_equity, [leg]: points }, leg_errors: errors } },
  };
}

export function tradePages(trades: Pick<TradesPage, "total" | "page_size">): number {
  return Math.max(1, Math.ceil(trades.total / trades.page_size));
}
