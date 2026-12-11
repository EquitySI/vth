import { useCallback, useEffect, useEffectEvent, useMemo, useState } from "react";
import { haltedHead, type LiveApi, type LiveFigures } from "../../api/live";
import type { ErrorView, ScreenState } from "../../design/contract/common";
import type { AccountHead } from "../../design/contract/connectors";
import { nowIso, unpaired } from "../runs/useResearch";
import { toErrorView, useResource } from "../shared/resource";

// The rows of Live, kept up while the tab is open (Spec 16 section 18.40, Spec 30 section 6.8). `connectors accounts` is
// read when the tab opens and every 30 s while it is in front and the app is active; after each answer every account
// that is not in `needs_auth` is read on its own (`connectors account` and `connectors orders`), so a slow venue holds
// back only its own card and a failed read empties only that card. Nothing is read in the background.

/** The accounts' own list is read again this often (Spec 16 section 18.40). */
export const ACCOUNTS_MS = 30_000;

/** Where an account's own reads stand. */
export type AccountRead = "reading" | "read" | "failed" | "not_read";

/** One account as its card holds it: the row of `connectors accounts`, then what its own reads gave. */
export interface BookAccount extends AccountHead, LiveFigures {
  read: AccountRead;
  /** Why its reads failed: its figures stay null and its card offers Retry. */
  error: ErrorView | null;
}

const NO_FIGURES: LiveFigures = { currency: null, equity: null, open_orders: null, positions: null, last_order: null };

type Entry = { phase: "reading"; figures: LiveFigures | null } | { phase: "done"; figures: LiveFigures } | { phase: "failed"; error: ErrorView };

/** What an account that is read again keeps drawn until the new answer is in. */
const reading = (entry: Entry | undefined): Entry => ({ phase: "reading", figures: entry && entry.phase !== "failed" ? entry.figures : null });

export function accountOf(head: AccountHead, entry: Entry | undefined): BookAccount {
  if (head.status === "needs_auth") {
    return { ...head, ...NO_FIGURES, read: "not_read", error: null };
  }
  if (entry?.phase === "failed") {
    return { ...head, ...NO_FIGURES, read: "failed", error: entry.error };
  }
  const figures = entry?.figures ?? null;
  if (figures === null) {
    return { ...head, ...NO_FIGURES, read: "reading", error: null };
  }
  return { ...head, ...figures, read: entry?.phase === "done" ? "read" : "reading", error: null };
}

export interface Book {
  state: ScreenState<BookAccount[]>;
  /** Read the accounts again, then every account: the cards stay, with "Updating". */
  refresh: () => void;
  /** Read the accounts again, then every account: the first read's loading parts. */
  retry: () => void;
  /** Read one account again: the Retry of its card. */
  reread: (key: string) => void;
  /** A halt the PC answered: the card changes without another read. */
  halted: (key: string, at: string | null) => void;
}

export function useBook(api: LiveApi | null, active: boolean): Book {
  const heads = useResource((signal) => (api ? api.accounts(signal) : unpaired()), {
    now: nowIso,
    isEmpty: (data) => data.length === 0,
    ...(active ? { refreshMs: ACCOUNTS_MS } : {}),
  });
  const [entries, setEntries] = useState<Record<string, Entry>>({});
  const [only, setOnly] = useState<{ key: string; at: number } | null>(null);
  const { patch, refresh, retry } = heads;

  const list = heads.state.data;
  // The rows as they are when a round or a Retry starts, without starting one when a row changes.
  const rowsNow = useEffectEvent(() => list);
  // Each answer of `connectors accounts` is a round of reads; a halt applied to a row is not. The "Updating" mark is the
  // accounts' own: a card keeps its figures drawn while its next read is on its way.
  const round = heads.state.fetched_at;

  useEffect(() => {
    const rows = rowsNow();
    if (api === null || rows === null || round === null) {
      return undefined;
    }
    const controller = new AbortController();
    const wanted = rows.filter((head) => head.status !== "needs_auth");
    const set = (key: string, entry: Entry) => {
      if (!controller.signal.aborted) {
        setEntries((current) => ({ ...current, [key]: entry }));
      }
    };
    void Promise.allSettled(
      wanted.map(async (head) => {
        setEntries((current) => ({ ...current, [head.key]: reading(current[head.key]) }));
        try {
          set(head.key, { phase: "done", figures: await api.figures(head, controller.signal) });
        } catch (error: unknown) {
          set(head.key, { phase: "failed", error: toErrorView(error) });
        }
      }),
    );
    return () => controller.abort();
  }, [api, round]);

  // One account read again, on its own: its card's Retry.
  useEffect(() => {
    if (only === null || api === null) {
      return undefined;
    }
    const head = rowsNow()?.find((row) => row.key === only.key);
    if (!head || head.status === "needs_auth") {
      return undefined;
    }
    const controller = new AbortController();
    api.figures(head, controller.signal).then(
      (figures) => !controller.signal.aborted && setEntries((current) => ({ ...current, [head.key]: { phase: "done", figures } })),
      (error: unknown) => !controller.signal.aborted && setEntries((current) => ({ ...current, [head.key]: { phase: "failed", error: toErrorView(error) } })),
    );
    return () => controller.abort();
  }, [api, only]);

  const state = useMemo<ScreenState<BookAccount[]>>(
    () => ({ ...heads.state, data: list === null ? null : list.map((head) => accountOf(head, entries[head.key])) }),
    [heads.state, list, entries],
  );

  return {
    state,
    refresh,
    retry: useCallback(() => {
      setEntries({});
      retry();
    }, [retry]),
    reread: useCallback((key: string) => {
      setEntries((current) => ({ ...current, [key]: reading(current[key]) }));
      setOnly((current) => ({ key, at: (current?.at ?? 0) + 1 }));
    }, []),
    halted: useCallback((key: string, at: string | null) => patch((rows) => rows.map((row) => (row.key === key ? haltedHead(row, at) : row))), [patch]),
  };
}
