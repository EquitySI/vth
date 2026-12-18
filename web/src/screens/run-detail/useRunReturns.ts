import { useEffect, useState } from "react";
import type { RunReturns } from "../../api/research";
import type { ScreenState } from "../../design/contract/common";
import { toErrorView } from "../shared/resource";
import { SLOW_AFTER_MS, errorState, fullState, loadingState } from "../shared/state";

// The daily returns of one run as their own source: read once the run has a result to read (a finished backtest or
// book), again on Try again. Nothing is read for a run that is going, failed, stopped, or is an optimization.

export type ReadReturns = (id: string, signal: AbortSignal) => Promise<RunReturns>;

export interface RunReturnsSource {
  state: ScreenState<RunReturns> | undefined;
  retry: () => void;
}

export function useRunReturns(read: ReadReturns, id: string, wanted: boolean, now: () => string): RunReturnsSource {
  const [state, setState] = useState<ScreenState<RunReturns> | undefined>(undefined);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!wanted) {
      setState(undefined);
      return undefined;
    }
    const controller = new AbortController();
    setState(loadingState<RunReturns>());
    const slow = setTimeout(() => setState((current) => (current?.status === "loading" ? { ...current, slow: true } : current)), SLOW_AFTER_MS);
    read(id, controller.signal)
      .then(
        (data) => {
          if (!controller.signal.aborted) {
            setState(fullState(data, now()));
          }
        },
        (error: unknown) => {
          if (!controller.signal.aborted) {
            setState(errorState<RunReturns>(toErrorView(error)));
          }
        },
      )
      .finally(() => clearTimeout(slow));
    return () => {
      controller.abort();
      clearTimeout(slow);
    };
    // `now` and `read` are the caller's; a new id, a run that becomes readable or Try again reads again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, wanted, attempt]);
  return { state, retry: () => setAttempt((count) => count + 1) };
}
