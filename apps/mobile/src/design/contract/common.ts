// The types every screen shares (Spec 16 section 17): the four states of a data screen, and the
// error the CLI envelope carries. The real client implements the calls; the screens know only this.

export type ScreenStatus = "loading" | "empty" | "error" | "full";

export interface ErrorView {
  /** The envelope's error.code, or the HTTP kind. */
  code: string;
  /** Shown verbatim. */
  message: string;
  problems: { field: string; message: string }[];
  /** True for NETWORK, TIMEOUT, CONNECTOR_RATE_LIMITED and 5xx. */
  retryable: boolean;
  /** The command path, never its values ("runs show"). */
  command: string | null;
}

export interface ScreenState<T> {
  status: ScreenStatus;
  /** Null while loading, and in error without earlier data. */
  data: T | null;
  error: ErrorView | null;
  /** A refresh is running or failed while old data is shown. */
  stale: boolean;
  /** UTC ISO time of the data shown. */
  fetched_at: string | null;
  /** The first fetch has run for longer than SLOW_AFTER_MS: "Still working...". */
  slow: boolean;
}

/** The error a mock API call rejects with; it becomes an ErrorView on the screen. */
export class ApiError extends Error {
  readonly view: ErrorView;
  constructor(view: ErrorView) {
    super(view.message);
    this.name = "ApiError";
    this.view = view;
  }
}

export function apiError(
  code: string,
  message: string,
  options: { retryable?: boolean; command?: string; problems?: ErrorView["problems"] } = {},
): ApiError {
  return new ApiError({
    code,
    message,
    problems: options.problems ?? [],
    retryable: options.retryable ?? false,
    command: options.command ?? null,
  });
}

/** Money, ids and counts as the CLI sends them: strings keep their digits. */
export type Decimal = string;
/** An ISO 8601 time in UTC: 2026-12-06T09:00:00Z. */
export type IsoTime = string;
