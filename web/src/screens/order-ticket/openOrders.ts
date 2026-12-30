import { useEffect, useState, useSyncExternalStore } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { OpenOrder } from "../../design/contract/connectors";
import { startReading } from "../../design/primitives/busy";
import { toErrorView } from "../shared/resource";
import { SLOW_AFTER_MS, becameSlow, emptyState, errorState, fullState, loadingState } from "../shared/state";

// The open orders of the Order ticket (Spec 16 section 18.20). They are read as the ticket opens, 2, 5 and 10 seconds
// after the answer to a send or a cancel, and every 60 seconds, only while the page is visible. The rule is TKT-R2: a
// read that began before the last such answer does not change the rows.

const MINUTE_MS = 60_000;
/** The first reads after an answer; then one each minute, counted from the answer. */
const AFTER_ANSWER_MS: readonly number[] = [2_000, 5_000, 10_000];

export interface OpenOrdersView {
  state: ScreenState<OpenOrder[]>;
  /** The last read failed: the rows are those of `state.fetched_at`. */
  missed: boolean;
  /** A read that began after the last answer is in the rows: an order that is not in them is not open. */
  current: boolean;
}

export interface OpenOrdersStore {
  view: () => OpenOrdersView;
  subscribe: (listener: () => void) => () => void;
  /** The page is visible and the account can be read: a read that is due starts at once. */
  start: () => void;
  stop: () => void;
  /** A person asked for the first read again. */
  retry: () => void;
  /** A send or a cancel has its answer, whatever it is. */
  answered: (update: (orders: OpenOrder[]) => OpenOrder[]) => void;
  /** The PC reported a change of the rows. */
  changed: (update: (orders: OpenOrder[]) => OpenOrder[]) => void;
}

export interface OpenOrdersOptions {
  load: (signal: AbortSignal) => Promise<OpenOrder[]>;
  /** The time a read is stamped with. */
  now: () => string;
}

const stateOf = (orders: OpenOrder[], at: string): ScreenState<OpenOrder[]> => (orders.length === 0 ? emptyState(orders, at) : fullState(orders, at));

/** The first time after `past` at which a read is due, in milliseconds after the opening or the last answer. */
const dueAfter = (past: number, early: readonly number[]): number => early.find((at) => at > past) ?? (Math.floor(past / MINUTE_MS) + 1) * MINUTE_MS;

export function createOpenOrders({ load, now }: OpenOrdersOptions): OpenOrdersStore {
  let view: OpenOrdersView = { state: loadingState(), missed: false, current: false };
  const listeners = new Set<() => void>();
  const show = (next: Partial<OpenOrdersView>) => {
    view = { ...view, ...next };
    for (const listener of listeners) {
      listener();
    }
  };

  /** What the reads are counted from: the opening, then each answer. */
  let from = performance.now();
  let early: readonly number[] = [0];
  let due = 0;
  let running = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  /** The read on its way. An answer forgets it, so what it brings is dropped. */
  let reading: AbortController | null = null;

  const read = () => {
    const mine = new AbortController();
    reading = mine;
    due = dueAfter(performance.now() - from, early);
    // Only a first load keeps the control that asked for it busy and turns slow: a quiet read says nothing.
    const first = view.state.status === "loading";
    const endReading = first ? startReading() : () => undefined;
    const slow = first ? setTimeout(() => reading === mine && show({ state: becameSlow(view.state) }), SLOW_AFTER_MS) : undefined;
    const end = (next: () => Partial<OpenOrdersView>) => {
      clearTimeout(slow);
      endReading();
      if (reading === mine) {
        reading = null;
        show(next());
        plan();
      }
    };
    load(mine.signal).then(
      (orders) => end(() => ({ state: stateOf(orders, now()), missed: false, current: true })),
      (error: unknown) => end(() => (view.state.data === null ? { state: errorState(toErrorView(error), view.state) } : { missed: true })),
    );
  };
  /** Waits for the next read; one that is due already starts now. One read at a time. */
  const plan = () => {
    clearTimeout(timer);
    if (!running || reading !== null) {
      return;
    }
    const wait = from + due - performance.now();
    if (wait <= 0) {
      read();
    } else {
      timer = setTimeout(plan, wait);
    }
  };
  const forget = () => {
    reading?.abort();
    reading = null;
  };
  const update = (change: (orders: OpenOrder[]) => OpenOrder[]) => (view.state.data === null ? {} : { state: { ...view.state, data: change(view.state.data) } });

  return {
    view: () => view,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    start() {
      running = true;
      plan();
    },
    stop() {
      running = false;
      clearTimeout(timer);
    },
    retry() {
      forget();
      show({ state: loadingState(), missed: false, current: false });
      read();
    },
    answered(change) {
      forget();
      from = performance.now();
      early = AFTER_ANSWER_MS;
      due = dueAfter(0, early);
      show({ ...update(change), current: false });
      plan();
    },
    changed(change) {
      forget();
      show(update(change));
      plan();
    },
  };
}

function onVisibility(listener: () => void): () => void {
  document.addEventListener("visibilitychange", listener);
  return () => document.removeEventListener("visibilitychange", listener);
}

/** The open orders of one ticket, read while the page is visible. The options are those of the first render: a ticket is
 * of one account. `readable` is false for an account that cannot be asked, one without a session. */
export function useOpenOrders(options: OpenOrdersOptions, readable: boolean): OpenOrdersView & Pick<OpenOrdersStore, "retry" | "answered" | "changed"> {
  const [store] = useState(() => createOpenOrders(options));
  const view = useSyncExternalStore(store.subscribe, store.view);
  const visible = useSyncExternalStore(onVisibility, () => document.visibilityState !== "hidden");
  useEffect(() => {
    if (!visible || !readable) {
      return undefined;
    }
    store.start();
    return () => store.stop();
  }, [store, visible, readable]);
  return { ...view, retry: store.retry, answered: store.answered, changed: store.changed };
}
