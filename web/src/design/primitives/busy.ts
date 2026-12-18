import { useCallback, useId, useSyncExternalStore } from "react";
import { useT } from "../../i18n";

// One busy mechanism for every control (docs/loading.md). A press that changes something keeps its control busy until the
// answer arrives: the control shows a spinner, sets `aria-busy` and takes no second press, and one live region says it once.
//
//   const { busy, detail, press } = useBusy({ key: "tabs:Alpha views", kind: "read" });
//   onClick={() => press(() => onSelect(id), id)}
//
// What the handler returns decides when the control is free again:
//   - a promise: when it settles (kept or failed);
//   - nothing (the press changed the address or the filter, and the area reads again): the control becomes busy when a read
//     starts within a moment of the press, and is free when the reads are all answered; a press that starts no read never shows as busy. `useResource` counts its loads here (`startReading`).
// Busy lives in one store, not in the control, so a control that is drawn again (a tab whose page is replaced by the
// next one) is still busy, and nothing sets the state of a control that is gone.

export type BusyKind = "read" | "write" | "long";

/** The words the live region says for a press that waits: what the person asked for decides them. Keys of the catalog. */
export const BUSY_WORDS: Record<BusyKind, string> = { read: "Loading", write: "Saving...", long: "Working…" };

/** The words once a press has waited `SLOW_PRESS_MS`: the live region says them and the control carries them as its title. A
 * key of the catalog, the same as the area's slow message. */
export const BUSY_SLOW_WORDS = "Still working...";

/** After this long a press that still waits says "Still working..." on its control. The area keeps its own slow message at
 * `SLOW_AFTER_MS` (screens/shared/state.ts, where this is shown too). */
export const SLOW_PRESS_MS = 2_000;

/** How long after a press with no promise a read that starts is taken for the press's own: a page that is loaded in pieces
 * (a route opened for the first time) draws, and starts reading, a moment after the press. */
export const ARM_MS = 300;

/** A press that waits for reads, and no answer comes within this long, is let go: the area says it is slow and offers Retry by itself. */
export const BUSY_LIMIT_MS = 10_000;

interface Pressed {
  kind: BusyKind;
  detail: string | undefined;
  /** Which press this is: an answer that comes late (of a press that was superseded) frees nothing of the next. */
  id?: number;
}

let presses = 0;

const pressed = new Map<string, Pressed>();
/** Keys that wait for the reads in flight to end. */
const waiting = new Set<string>();
/** Presses that no promise answers and that have started no read yet: a read that starts within `ARM_MS` makes them busy. */
const armed = new Map<string, Pressed>();
let reads = 0;
let started = 0;
const listeners = new Set<() => void>();
const limits = new Map<string, ReturnType<typeof setTimeout>>();
/** Keys whose press has waited `SLOW_PRESS_MS`. */
const slowKeys = new Set<string>();
const slowTimers = new Map<string, ReturnType<typeof setTimeout>>();

function changed(): void {
  for (const listener of listeners) {
    listener();
  }
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function release(key: string): void {
  clearTimeout(limits.get(key));
  limits.delete(key);
  waiting.delete(key);
  clearTimeout(slowTimers.get(key));
  slowTimers.delete(key);
  slowKeys.delete(key);
  if (pressed.delete(key)) {
    changed();
  }
}

function releaseWaiting(): void {
  if (reads === 0) {
    for (const key of [...waiting]) {
      release(key);
    }
  }
}

/** Count a read that is on its way (a first load, a retry, a refresh somebody asked for); the returned function ends it. A
 * press made in this task that has not made its control busy yet becomes busy now: it started this read. */
export function startReading(): () => void {
  reads += 1;
  started += 1;
  for (const [key, { kind, detail }] of armed) {
    waitForReads(key, kind, detail);
  }
  armed.clear();
  let ended = false;
  return () => {
    if (!ended) {
      ended = true;
      reads -= 1;
      // One read that ends as the next begins (a strict-mode effect, a list and then its filters) is not the end of the wait.
      queueMicrotask(releaseWaiting);
    }
  };
}

function isThenable(value: unknown): value is PromiseLike<unknown> {
  return typeof value === "object" && value !== null && "then" in value && typeof value.then === "function";
}

/** Start a wait for `key`; 0 when that key already waits. */
function begin(key: string, kind: BusyKind, detail: string | undefined): number {
  if (pressed.has(key)) {
    return 0;
  }
  presses += 1;
  pressed.set(key, { kind, detail, id: presses });
  slowTimers.set(
    key,
    setTimeout(() => {
      slowTimers.delete(key);
      if (pressed.has(key)) {
        slowKeys.add(key);
        changed();
      }
    }, SLOW_PRESS_MS),
  );
  changed();
  return presses;
}

/** Busy until every read in flight is answered, or the limit. */
function waitForReads(key: string, kind: BusyKind, detail: string | undefined): void {
  if (begin(key, kind, detail) > 0) {
    waiting.add(key);
    limits.set(key, setTimeout(() => release(key), BUSY_LIMIT_MS));
  }
}

/** Run `run` for `key` as one busy press: nothing runs when the key is busy. Used by `useBusy` and by tests. With `supersede`,
 * a press of another part of the control (another tab, another option) goes through at once and takes the place of the one
 * that waits: only the press of the same part is ignored. */
export function pressBusy(key: string, kind: BusyKind, run: () => unknown, detail?: string, supersede = false): boolean {
  const waits = pressed.get(key);
  if (waits) {
    if (!supersede || detail === undefined || detail === waits.detail) {
      return false;
    }
    release(key);
    armed.delete(key);
  }
  const before = started;
  const result = run();
  if (isThenable(result)) {
    const id = begin(key, kind, detail);
    if (id > 0) {
      const done = () => {
        if (pressed.get(key)?.id === id) {
          release(key);
        }
      };
      result.then(done, done);
    }
  } else if (started > before && reads > 0) {
    waitForReads(key, kind, detail);
  } else {
    // The change the press made renders, and its effects start their reads, within a moment. A press that starts none never
    // shows as busy: a screen that changes at once has nothing to wait for.
    armed.set(key, { kind, detail });
    setTimeout(() => armed.delete(key), ARM_MS);
  }
  return true;
}

export interface Busy {
  busy: boolean;
  /** The press has waited `SLOW_PRESS_MS` and still waits: the control says "Still working..." as its title. */
  slow: boolean;
  /** Which part of the control was pressed (the id of a tab), as `press` was given it. */
  detail: string | undefined;
  /** Run a handler as a busy press; false when the control is busy (with the same part) and nothing ran. */
  press: (run: () => unknown, detail?: string) => boolean;
}

/** A control's busy state. `key` makes two drawings of one control (a tab list that is replaced with its page) share it. */
export function useBusy(options: { key?: string; kind?: BusyKind; supersede?: boolean } = {}): Busy {
  const own = useId();
  const key = options.key ?? own;
  const kind = options.kind ?? "read";
  const now = useSyncExternalStore(subscribe, () => pressed.get(key)?.kind ?? null);
  const detail = useSyncExternalStore(subscribe, () => pressed.get(key)?.detail);
  const slow = useSyncExternalStore(subscribe, () => slowKeys.has(key));
  const supersede = options.supersede ?? false;
  const press = useCallback((run: () => unknown, what?: string) => pressBusy(key, kind, run, what, supersede), [key, kind, supersede]);
  return { busy: now !== null, slow, detail, press };
}

/** The title of a control whose press has waited too long: "Still working...", or nothing. */
export function useSlowTitle(slow: boolean): string | undefined {
  const t = useT();
  return slow ? t(BUSY_SLOW_WORDS) : undefined;
}

/** The words for the one live region: the latest press that waits, or null. */
export function useBusyWords(): string | null {
  return useSyncExternalStore(subscribe, () => {
    if (slowKeys.size > 0) {
      return BUSY_SLOW_WORDS;
    }
    let latest: BusyKind | null = null;
    for (const { kind } of pressed.values()) {
      latest = kind;
    }
    return latest === null ? null : BUSY_WORDS[latest];
  });
}

/** For tests: nothing waits, nothing is counted. */
export function resetBusy(): void {
  for (const timer of limits.values()) {
    clearTimeout(timer);
  }
  limits.clear();
  for (const timer of slowTimers.values()) {
    clearTimeout(timer);
  }
  slowTimers.clear();
  slowKeys.clear();
  pressed.clear();
  waiting.clear();
  armed.clear();
  reads = 0;
  started = 0;
  changed();
}
