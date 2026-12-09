import { useEffect, useState, useSyncExternalStore } from "react";

// What is being read again while its old data stays on the page: a refresh, a filter. One count for the whole app,
// so one mark says "Updating" wherever the answer is awaited.

let waiting = 0;
const listeners = new Set<() => void>();

function changed(): void {
  for (const listener of listeners) {
    listener();
  }
}

/** Count one read that is on its way; the returned function ends it. */
export function startUpdating(): () => void {
  waiting += 1;
  changed();
  let ended = false;
  return () => {
    if (!ended) {
      ended = true;
      waiting -= 1;
      changed();
    }
  };
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useUpdating(): boolean {
  return useSyncExternalStore(subscribe, () => waiting > 0);
}

/** A quick answer shows nothing: the mark waits this long (Spec 16 section 17.6). */
export const UPDATING_DELAY_MS = 250;

/** True once a read has been on its way for `UPDATING_DELAY_MS` without a break; false as soon as none is. */
export function useUpdatingMark(delay: number = UPDATING_DELAY_MS): boolean {
  const updating = useUpdating();
  const [late, setLate] = useState(false);
  useEffect(() => {
    if (!updating) {
      return undefined;
    }
    const timer = setTimeout(() => setLate(true), delay);
    return () => {
      clearTimeout(timer);
      setLate(false);
    };
  }, [updating, delay]);
  return updating && late;
}
