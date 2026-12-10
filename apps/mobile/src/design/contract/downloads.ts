import type { IsoTime } from "./common";
import type { BarSize, MarketId, MarketSymbols } from "./universe";

// The data of Download data (S-14, PC): the request and the job it starts. A download is a dataset's (broker,
// market type and bar size) and fetches only the symbols of that market's list; no symbol is picked here (the
// owner's review of 2026-12-07). A download is a job: the screen only starts it, follows it and cancels it
// (Spec 16 section 18.14, Spec 27 section 4).

/** What the screen loads once. */
export interface DownloadOptions {
  /** Every broker's market with its list and what its datasets hold. */
  markets: MarketSymbols[];
  /** GAP: the first day a download of each bar size starts from by default. */
  default_from: Record<BarSize, string>;
}

/** GAP: the symbols of the list the dataset does not hold, or all of the list. */
export type DownloadScope = "missing" | "all";

/** The body of `POST /api/v1/downloads`. */
export interface DownloadRequest {
  market: MarketId;
  bar: BarSize;
  scope: DownloadScope;
  /** YYYY-MM-DD. */
  start: string;
  /** YYYY-MM-DD, or null: up to the latest closed bar. */
  end: string | null;
  live: boolean;
}

// GAP: no command answers "what would this download be?"; the design reads one before Start. A refusal comes as
// the 422 error: an ErrorView whose `problems` are `{field, message}` (the fields of DownloadRequest).
export interface DownloadPlan {
  dataset_id: string;
  /** What is fetched: the missing symbols, or the whole list. */
  symbols: string[];
  rows: number;
  size_bytes: number;
  /** Requests the download makes; the percent of the job is chunks done / chunks planned. */
  chunks: number;
  start: IsoTime;
  end: IsoTime;
  /** Said in words before Start: a vendor that keeps less history. */
  warnings: string[];
}

export type DownloadJobState = "running" | "succeeded" | "failed" | "cancelled";

/** The `result` event of a download (Spec 27 section 4). */
export interface DownloadResult {
  dataset_id: string;
  rows: number;
  symbols: number;
  start: IsoTime;
  end: IsoTime;
  skipped: string[];
  size_bytes: number;
}

/** The job of a download: the `progress` events of Spec 27 section 4 and the job of Spec 16 section 18.14. */
export interface DownloadJob {
  id: string;
  dataset_id: string;
  state: DownloadJobState;
  /** 0 to 100. */
  percent: number;
  /** The symbol the job is on. */
  label: string | null;
  chunks_done: number;
  chunks_total: number;
  /** Rows written so far. */
  rows: number;
  started: IsoTime;
  /** Why it failed, in the vendor's words; null otherwise. */
  message: string | null;
  /** Set when it succeeded. */
  result: DownloadResult | null;
}

export type DownloadEvent = { type: "progress"; job: DownloadJob } | { type: "done"; job: DownloadJob };

export interface DownloadsApi {
  /** The markets with their lists (`data lists`). */
  options(signal?: AbortSignal): Promise<DownloadOptions>;
  /** What the download would be; rejects with the problems by field when the request is refused. */
  check(request: DownloadRequest, signal?: AbortSignal): Promise<DownloadPlan>;
  /** `POST /api/v1/downloads`: 202 with the job. */
  start(request: DownloadRequest, signal?: AbortSignal): Promise<DownloadJob>;
  /** Cancelling discards the partial download: the dataset is as it was (Spec 27 section 4). */
  cancel(jobId: string, signal?: AbortSignal): Promise<DownloadJob>;
  /** The job's progress and its end; returns the function that stops listening. */
  subscribe(jobId: string, onEvent: (event: DownloadEvent) => void): () => void;
}
