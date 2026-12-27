import { useCallback, useEffect, useEffectEvent, useReducer, useState } from "react";
import { ApiError, type ErrorView, type ScreenState } from "../../design/contract/common";
import { startUpdating } from "../../design/primitives/updating";
import { SLOW_AFTER_MS, becameSlow, emptyState, errorState, fullState, loadingState, refreshing } from "./state";

// Load one thing for a screen: the first fetch with the slow timer, a retry, a refresh that keeps the
// old data (marked stale), and changes applied to the data while the screen is open. The view only
// sees a ScreenState<T>; a developer replaces `load` with the real client call.

type Action<T> =
  | { type: "loaded"; data: T; at: string; empty: boolean }
  | { type: "failed"; error: ErrorView }
  | { type: "slow" }
  | { type: "retry" }
  | { type: "refresh"; quiet?: boolean }
  | { type: "patch"; update: (data: T) => T };

export interface ResourceModel<T> {
  state: ScreenState<T>;
  /** Counts the loads, so the effect runs again on a retry or a refresh. */
  attempt: number;
  /** The load on its way is a timed re-read nobody asked for: nothing says "Updating". */
  quiet?: boolean;
}

export function resourceReducer<T>(model: ResourceModel<T>, action: Action<T>): ResourceModel<T> {
  const { state } = model;
  switch (action.type) {
    case "loaded":
      return { ...model, state: action.empty ? emptyState(action.data, action.at) : fullState(action.data, action.at) };
    case "failed":
      return { ...model, state: errorState(action.error, state) };
    case "slow":
      return { ...model, state: becameSlow(state) };
    case "retry":
      return { state: loadingState<T>(), attempt: model.attempt + 1 };
    case "refresh":
      return { state: refreshing(state), attempt: model.attempt + 1, quiet: action.quiet ?? false };
    case "patch":
      return state.data ? { ...model, state: { ...state, data: action.update(state.data) } } : model;
  }
}

export function initialResource<T>(): ResourceModel<T> {
  return { state: loadingState<T>(), attempt: 0 };
}

export function toErrorView(error: unknown): ErrorView {
  if (error instanceof ApiError) {
    return error.view;
  }
  return { code: "NETWORK", message: "Cannot reach the PC.", problems: [], retryable: true, command: null };
}

export interface ResourceOptions<T> {
  /** The time of the data, from the mock clock. */
  now: () => string;
  isEmpty?: (data: T) => boolean;
  /** Reload this often while the screen is open, keeping the data shown. */
  refreshMs?: number;
}

export interface Resource<T> {
  state: ScreenState<T>;
  retry: () => void;
  refresh: () => void;
  /** Change the data in place: a live message, a control that took effect. */
  patch: (update: (data: T) => T) => void;
}

export function useResource<T>(load: (signal: AbortSignal) => Promise<T>, options: ResourceOptions<T>): Resource<T> {
  const [model, dispatch] = useReducer(
    (current: ResourceModel<T>, action: Action<T>) => resourceReducer(current, action),
    undefined,
    initialResource<T>,
  );
  const { now, isEmpty, refreshMs } = options;
  // The latest `load`, `now` and `isEmpty` without reloading when a render makes new closures.
  const fetchNow = useEffectEvent((signal: AbortSignal) => load(signal));
  const stamp = useEffectEvent((data: T) => ({ at: now(), empty: isEmpty?.(data) ?? false }));

  useEffect(() => {
    const controller = new AbortController();
    const slow = setTimeout(() => dispatch({ type: "slow" }), SLOW_AFTER_MS);
    fetchNow(controller.signal)
      .then(
        (data) => {
          if (!controller.signal.aborted) {
            dispatch({ type: "loaded", data, ...stamp(data) });
          }
        },
        (error: unknown) => {
          if (!controller.signal.aborted) {
            dispatch({ type: "failed", error: toErrorView(error) });
          }
        },
      )
      .finally(() => clearTimeout(slow));
    return () => {
      controller.abort();
      clearTimeout(slow);
    };
  }, [model.attempt]);

  // A re-read that keeps the old data on the page says so, until it answers.
  const updating = model.state.stale && !model.state.error && !model.quiet;
  useEffect(() => (updating ? startUpdating() : undefined), [updating]);

  const hasData = model.state.data !== null && !model.state.stale;
  useEffect(() => {
    if (refreshMs === undefined || !hasData) {
      return undefined;
    }
    const timer = setTimeout(() => dispatch({ type: "refresh", quiet: true }), refreshMs);
    return () => clearTimeout(timer);
  }, [refreshMs, hasData, model.attempt]);

  return {
    state: model.state,
    retry: useCallback(() => dispatch({ type: "retry" }), []),
    refresh: useCallback(() => dispatch({ type: "refresh" }), []),
    patch: useCallback((update: (data: T) => T) => dispatch({ type: "patch", update }), []),
  };
}

/** What is opened over a page, by its name: read when it is opened, and again each time it is; null: nothing is open. */
export function useOpened<T>(name: string | null, load: (name: string, signal: AbortSignal) => Promise<T>, now: () => string): Resource<T> {
  const [model, dispatch] = useReducer(
    (current: ResourceModel<T>, action: Action<T>) => resourceReducer(current, action),
    undefined,
    initialResource<T>,
  );
  const [shown, setShown] = useState(name);
  if (shown !== name) {
    setShown(name);
    dispatch({ type: "retry" });
  }
  const read = useEffectEvent((opened: string, signal: AbortSignal) => load(opened, signal));
  const stamp = useEffectEvent(() => now());
  useEffect(() => {
    if (shown === null) {
      return undefined;
    }
    const controller = new AbortController();
    const slow = setTimeout(() => dispatch({ type: "slow" }), SLOW_AFTER_MS);
    const settle = (action: Action<T>) => {
      clearTimeout(slow);
      if (!controller.signal.aborted) {
        dispatch(action);
      }
    };
    read(shown, controller.signal).then(
      (data) => settle({ type: "loaded", data, at: stamp(), empty: false }),
      (error: unknown) => settle({ type: "failed", error: toErrorView(error) }),
    );
    return () => {
      controller.abort();
      clearTimeout(slow);
    };
  }, [shown, model.attempt]);
  return {
    state: model.state,
    retry: useCallback(() => dispatch({ type: "retry" }), []),
    refresh: useCallback(() => dispatch({ type: "refresh" }), []),
    patch: useCallback((update: (data: T) => T) => dispatch({ type: "patch", update }), []),
  };
}
