import { useCallback, useEffect, useRef, useState } from "react";
import { VIEW_TIMING_MS } from "../viewSchema";
import type { ViewEvent } from "./types";

// What the host keeps between a press and the plugin's next tree: the keys that are pending, and the keys that have waited 3 s ("No answer").
// A press adds its key; the next tree clears them all (the plugin answered, or at least spoke); a press again (Retry) restarts the wait.

export interface ViewSession {
  pending: ReadonlySet<string>;
  noAnswer: ReadonlySet<string>;
  /** A control was pressed: it is pending, the event goes to the plugin through `deliver`. */
  send: (event: ViewEvent) => void;
}

export interface SessionStart {
  pending?: readonly string[];
  noAnswer?: readonly string[];
}

/** `spoke` is whatever changes when the plugin sends a tree (the tree itself): a new value clears every pending key. */
export function useViewSession(spoke: unknown, deliver: (event: ViewEvent) => void, start: SessionStart = {}, noAnswerMs: number = VIEW_TIMING_MS.noAnswer): ViewSession {
  const [pending, setPending] = useState<ReadonlySet<string>>(() => new Set([...(start.pending ?? []), ...(start.noAnswer ?? [])]));
  const [noAnswer, setNoAnswer] = useState<ReadonlySet<string>>(() => new Set(start.noAnswer ?? []));
  const timers = useRef(new Map<string, ReturnType<typeof setTimeout>>());
  const seen = useRef(spoke);
  useEffect(() => {
    const running = timers.current;
    return () => {
      running.forEach((timer) => clearTimeout(timer));
      running.clear();
    };
  }, []);
  useEffect(() => {
    if (seen.current === spoke) {
      return;
    }
    seen.current = spoke;
    timers.current.forEach((timer) => clearTimeout(timer));
    timers.current.clear();
    setPending(new Set());
    setNoAnswer(new Set());
  }, [spoke]);
  const send = useCallback(
    (event: ViewEvent) => {
      const waiting = timers.current.get(event.key);
      if (waiting) {
        clearTimeout(waiting);
      }
      setPending((keys) => new Set(keys).add(event.key));
      setNoAnswer((keys) => {
        const next = new Set(keys);
        next.delete(event.key);
        return next;
      });
      timers.current.set(
        event.key,
        setTimeout(() => setNoAnswer((keys) => new Set(keys).add(event.key)), noAnswerMs),
      );
      deliver(event);
    },
    [deliver, noAnswerMs],
  );
  return { pending, noAnswer, send };
}
