import type { ErrorView, ScreenState } from "../../design/contract/common";

// ScreenState<T> of Spec 16 section 17.2, and the transitions every data screen shares. A screen's
// reducer adds its own actions (select, filter, control) on top of these.

/** After this long without an answer the skeleton says "Still working..." (Spec 16 section 17.1). */
export const SLOW_AFTER_MS = 10_000;

export function loadingState<T>(slow = false): ScreenState<T> {
  return { status: "loading", data: null, error: null, stale: false, fetched_at: null, slow };
}

export function fullState<T>(data: T, fetchedAt: string): ScreenState<T> {
  return { status: "full", data, error: null, stale: false, fetched_at: fetchedAt, slow: false };
}

export function emptyState<T>(data: T, fetchedAt: string): ScreenState<T> {
  return { status: "empty", data, error: null, stale: false, fetched_at: fetchedAt, slow: false };
}

export function errorState<T>(error: ErrorView, earlier?: ScreenState<T>): ScreenState<T> {
  // A refresh that fails keeps the old data, marked stale; a first load that fails has none.
  if (earlier?.data) {
    return { ...earlier, status: "full", error, stale: true, slow: false };
  }
  return { status: "error", data: null, error, stale: false, fetched_at: null, slow: false };
}

export function refreshing<T>(state: ScreenState<T>): ScreenState<T> {
  return state.data ? { ...state, stale: true, error: null } : loadingState<T>();
}

export function becameSlow<T>(state: ScreenState<T>): ScreenState<T> {
  return state.status === "loading" ? { ...state, slow: true } : state;
}
