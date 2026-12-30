import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ErrorView, ScreenState } from "../../design/contract/common";
import type { AccountHead } from "../../design/contract/connectors";
import type { AccountAnswer, ReadParts, TradingAccount, TradingApi, TradingRows } from "../../design/contract/trading";
import { startUpdating } from "../../design/primitives/updating";
import { toErrorView, useResource } from "../shared/resource";
import { NO_CHANGES, changesOf, mergeChanges, type Changes } from "./changes";

// The rows of live trading, kept up while a view is open. `connectors accounts` is read once for every account, then each
// account is read on its own: a slow venue holds back only its own row, and a failed read empties only that row. An
// account that needs a sign-in, or whose connector is gone, is never read. A re-read keeps what is drawn until the new answer is in, and the rows
// it moved (an order that filled more, a position that grew) stay marked until that account is read again.

/** The accounts' own list is read again this often, as the shell does (Spec 16 section 18.40). */
export const ACCOUNTS_MS = 30_000;
/** The venue reads of every account are repeated this often, quietly. */
export const READS_MS = 60_000;

type Entry =
  | { phase: "reading"; answer: AccountAnswer | null; changes: Changes }
  | { phase: "done"; answer: AccountAnswer; changes: Changes }
  | { phase: "failed"; error: ErrorView };

/** A venue answers only for an account with a session and an installed connector. */
const canRead = (head: AccountHead): boolean => head.status !== "needs_auth" && head.status !== "unavailable";

/** The entry of an account that is being read again: what it last answered, and the rows that moved, stay until the new answer is in. */
const reading = (entry: Entry | undefined): Entry =>
  entry && entry.phase !== "failed" ? { phase: "reading", answer: entry.answer, changes: entry.changes } : { phase: "reading", answer: null, changes: NO_CHANGES };

/** The entry of an account that answered: the rows that moved since the answer before it. */
const done = (entry: Entry | undefined, answer: AccountAnswer): Entry => ({
  phase: "done",
  answer,
  changes: changesOf(entry && entry.phase !== "failed" ? entry.answer : null, answer),
});

const count = (list: readonly unknown[] | null): number | null => (list === null ? null : list.length);

export function accountOf(head: AccountHead, entry: Entry | undefined): TradingAccount {
  const empty = { currency: null, equity: null, day: null, open_orders: null, positions: null, last_order: null };
  if (!canRead(head)) {
    return { ...head, ...empty, read: "not_read", error: null };
  }
  if (entry?.phase === "failed") {
    return { ...head, ...empty, read: "failed", error: entry.error };
  }
  const answer = entry?.answer ?? null;
  if (!answer) {
    return { ...head, ...empty, read: "reading", error: null };
  }
  return {
    ...head,
    read: entry?.phase === "done" ? "read" : "reading",
    error: null,
    currency: answer.currency,
    equity: answer.equity,
    day: answer.day,
    open_orders: count(answer.orders?.filter((order) => order.open) ?? null),
    positions: count(answer.positions),
    last_order: answer.last_order,
  };
}

export function rowsOf(heads: readonly AccountHead[], entries: Readonly<Record<string, Entry>>): TradingRows {
  const answers = heads.flatMap((head) => {
    const entry = entries[head.key];
    return canRead(head) && entry && entry.phase !== "failed" && entry.answer ? [entry.answer] : [];
  });
  return {
    accounts: heads.map((head) => accountOf(head, entries[head.key])),
    orders: answers.flatMap((answer) => answer.orders ?? []),
    positions: answers.flatMap((answer) => answer.positions ?? []),
  };
}

export interface Book {
  state: ScreenState<TradingRows>;
  /** The rows the last re-read of their account moved, and the orders that filled more. */
  changes: Changes;
  /** Read the accounts again, and then every account: the old rows stay, with "Updating". */
  refresh: () => void;
  /** Read the accounts again, and then every account: the first read's loading parts. */
  retry: () => void;
  /** Read one account again: the Retry of its row, or after a cancel. */
  reread: (key: string) => void;
}

export function useBook(api: TradingApi, now: () => string, parts: ReadParts): Book {
  const heads = useResource((signal) => api.accounts(signal), { now, isEmpty: (data) => data.length === 0, refreshMs: ACCOUNTS_MS });
  const [entries, setEntries] = useState<Record<string, Entry>>({});
  const [round, setRound] = useState({ at: 0, quiet: true });
  const [only, setOnly] = useState<{ key: string; at: number } | null>(null);
  const { patch } = heads;

  // A halt answered elsewhere on this page (the top bar, the palette, Home): the row changes without another read.
  useEffect(
    () =>
      api.onHalted((head) => {
        patch((list) => list.map((row) => (row.key === head.key ? head : row)));
      }),
    [api, patch],
  );

  // The accounts and their reads change together: a key or a status that moved, or a round of reads.
  const list = heads.state.data;
  const signature = list === null ? null : list.map((head) => `${head.key}|${head.status}`).join(",");
  const latest = useRef(list);
  latest.current = list;
  const partsKey = `${parts.snapshot}|${parts.orders}|${parts.fills}`;
  useEffect(() => {
    const heads_ = latest.current;
    if (heads_ === null) {
      return undefined;
    }
    const controller = new AbortController();
    const stop = round.quiet ? null : startUpdating();
    const wanted = heads_.filter(canRead);
    const set = (key: string, next: (entry: Entry | undefined) => Entry) => {
      if (!controller.signal.aborted) {
        setEntries((current) => ({ ...current, [key]: next(current[key]) }));
      }
    };
    void Promise.allSettled(
      wanted.map(async (head) => {
        setEntries((current) => ({ ...current, [head.key]: reading(current[head.key]) }));
        try {
          const answer = await api.read(head, parts, controller.signal);
          set(head.key, (entry) => done(entry, answer));
        } catch (error: unknown) {
          set(head.key, () => ({ phase: "failed", error: toErrorView(error) }));
        }
      }),
    ).finally(() => stop?.());
    return () => {
      controller.abort();
      stop?.();
    };
    // `parts` is a plain object that the caller writes inline: its three flags are the key.
  }, [api, signature, round, partsKey]);

  // One account read again, on its own.
  useEffect(() => {
    if (only === null) {
      return undefined;
    }
    const head = latest.current?.find((row) => row.key === only.key);
    if (!head || !canRead(head)) {
      return undefined;
    }
    const controller = new AbortController();
    // The person asked for this read, with the rows on the page: "Updating" says so until it answers.
    const stop = startUpdating();
    setEntries((current) => ({ ...current, [head.key]: reading(current[head.key]) }));
    api
      .read(head, parts, controller.signal)
      .then(
        (answer) => !controller.signal.aborted && setEntries((current) => ({ ...current, [head.key]: done(current[head.key], answer) })),
        (error: unknown) => !controller.signal.aborted && setEntries((current) => ({ ...current, [head.key]: { phase: "failed", error: toErrorView(error) } })),
      )
      .finally(stop);
    return () => {
      controller.abort();
      stop();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, only, partsKey]);

  // The venue reads are repeated, quietly, while the view is open.
  useEffect(() => {
    if (signature === null) {
      return undefined;
    }
    const timer = setInterval(() => setRound((current) => ({ at: current.at + 1, quiet: true })), READS_MS);
    return () => clearInterval(timer);
  }, [signature]);

  const state = useMemo<ScreenState<TradingRows>>(
    () => ({ ...heads.state, data: heads.state.data === null ? null : rowsOf(heads.state.data, entries) }),
    [heads.state, entries],
  );
  const changes = useMemo(() => mergeChanges(Object.values(entries).flatMap((entry) => (entry.phase === "failed" ? [] : [entry.changes]))), [entries]);
  return {
    state,
    changes,
    refresh: useCallback(() => {
      heads.refresh();
      setRound((current) => ({ at: current.at + 1, quiet: false }));
    }, [heads.refresh]),
    retry: useCallback(() => {
      setEntries({});
      heads.retry();
    }, [heads.retry]),
    reread: useCallback((key: string) => setOnly((current) => ({ key, at: (current?.at ?? 0) + 1 })), []),
  };
}
