import { useEffect, useEffectEvent, useRef, useState } from "react";
import type { ErrorView } from "../../design/contract/common";
import { toErrorView } from "../shared/resource";
import { SLOW_AFTER_MS } from "../shared/state";
import { startReading } from "../../design/primitives/busy";
import { startUpdating } from "../../design/primitives/updating";

// One answer to one question: it asks again when the question changes, drops the answer to an old one, and
// keeps the last answer while the next is on its way. The rows, a query and the statistics use it.

export interface Asked<T> {
  value: T | null;
  error: ErrorView | null;
  busy: boolean;
  /** The person stopped the last question. */
  stopped: boolean;
  /** It has been long. */
  slow: boolean;
  retry: () => void;
  stop: () => void;
}

interface Answer<T> {
  key: string | null;
  value: T | null;
  error: ErrorView | null;
  stopped: boolean;
}

export interface AskedOptions {
  /** A second read that keeps the old answer on the page says "Updating" (Spec 16 section 17.6). A query the person
   * runs says it on its Run button instead. */
  updating?: boolean;
  /** No press asks it (the statistics, the limits), so it never holds a control busy. */
  background?: boolean;
}

/** `key` names the question; null asks nothing. */
export function useAsked<T>(key: string | null, load: (signal: AbortSignal) => Promise<T>, options: AskedOptions = {}): Asked<T> {
  const [answer, setAnswer] = useState<Answer<T>>({ key: null, value: null, error: null, stopped: false });
  const [slowKey, setSlowKey] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const running = useRef<AbortController | null>(null);
  const ask = useEffectEvent((signal: AbortSignal) => load(signal));
  const full = key === null ? null : `${attempt}|${key}`;

  useEffect(() => {
    if (full === null) {
      return undefined;
    }
    const controller = new AbortController();
    running.current = controller;
    const slow = setTimeout(() => setSlowKey(full), SLOW_AFTER_MS);
    ask(controller.signal)
      .then(
        (value) => {
          if (!controller.signal.aborted) {
            setAnswer({ key: full, value, error: null, stopped: false });
          }
        },
        (error: unknown) => {
          if (!controller.signal.aborted) {
            setAnswer({ key: full, value: null, error: toErrorView(error), stopped: false });
          }
        },
      )
      .finally(() => clearTimeout(slow));
    return () => {
      controller.abort();
      clearTimeout(slow);
    };
  }, [full]);

  const busy = full !== null && answer.key !== full;
  // The old answer stays and the next is on its way: the app's one mark says so.
  const rereading = (options.updating ?? false) && busy && answer.value !== null;
  useEffect(() => (rereading ? startUpdating() : undefined), [rereading]);
  // A press that asks the next question (the view, the filters, Run) is busy until it is answered.
  const counts = !options.background;
  useEffect(() => (busy && counts ? startReading() : undefined), [busy, counts]);
  return {
    value: key === null ? null : answer.value,
    error: busy || key === null ? null : answer.error,
    busy,
    stopped: !busy && key !== null && answer.stopped,
    slow: busy && slowKey === full,
    retry: () => setAttempt((count) => count + 1),
    stop: () => {
      running.current?.abort();
      setAnswer({ key: full, value: null, error: null, stopped: true });
    },
  };
}
