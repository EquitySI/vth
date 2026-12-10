import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { LOG_MAX, LOG_PAGE, mergeEntries } from "../../api/trading";
import type { ErrorView, ScreenState } from "../../design/contract/common";
import type { AccountHead } from "../../design/contract/connectors";
import type { AccountLog, LogEntry, LogNames, LogsApi } from "../../design/contract/trading";
import { startUpdating } from "../../design/primitives/updating";
import { loadingState } from "../shared/state";
import { toErrorView, useResource } from "../shared/resource";
import { ACCOUNTS_MS, READS_MS } from "../trading-shared/useBook";

// The rows of the Logs view, kept up while it is open. `connectors accounts` is read once, then each account's trail on its own:
// a slow account holds back only its own rows, and a failed read puts its error on its own line. An account in status
// `needs_auth` is never read. A second read (Show 100 more, a retry) keeps the rows until the new answer is in.

/** Where an account's own read stands. */
export type LogRead = "reading" | "read" | "failed" | "not_read";

export interface LogAccount {
  head: AccountHead;
  read: LogRead;
  /** Why the account's read failed. */
  error: ErrorView | null;
  /** Every item of the account's `connectors log`, whatever the limit; null until it is read. */
  total: number | null;
}

export interface LogBook {
  accounts: LogAccount[];
  /** Every account's rows, newest first. */
  entries: LogEntry[];
  names: LogNames;
  /** How many rows of each account are read, and how many the list shows. */
  limit: number;
}

type Entry = { phase: "reading"; log: AccountLog | null } | { phase: "done"; log: AccountLog } | { phase: "failed"; error: ErrorView };

const reading = (entry: Entry | undefined): Entry => ({ phase: "reading", log: entry && entry.phase !== "failed" ? entry.log : null });

/** An account that has not answered yet, and has no rows from an earlier read. */
const isUnread = (entry: Entry | undefined): boolean => entry === undefined || (entry.phase === "reading" && entry.log === null);

const NO_NAMES: LogNames = { bots: {}, devices: {} };

function accountOf(head: AccountHead, entry: Entry | undefined): LogAccount {
  if (head.status === "needs_auth") {
    return { head, read: "not_read", error: null, total: null };
  }
  if (entry?.phase === "failed") {
    return { head, read: "failed", error: entry.error, total: null };
  }
  return { head, read: entry?.phase === "done" ? "read" : "reading", error: null, total: entry?.log?.total ?? null };
}

export function bookOf(heads: readonly AccountHead[], entries: Readonly<Record<string, Entry>>, names: LogNames, limit: number): LogBook {
  const logs = heads.flatMap((head) => {
    const entry = entries[head.key];
    return head.status !== "needs_auth" && entry && entry.phase !== "failed" && entry.log ? [entry.log.entries] : [];
  });
  return { accounts: heads.map((head) => accountOf(head, entries[head.key])), entries: mergeEntries(logs), names, limit };
}

export interface Logs {
  state: ScreenState<LogBook>;
  /** Read 100 more rows of each account (up to 500). The promise ends when the new rows are in: the button is busy until
   * then and takes no second press. */
  more: () => Promise<void>;
  /** Read the accounts again, and then every account: the first read's loading parts. */
  retry: () => void;
  /** Read one account again: the Retry of its line. */
  reread: (key: string) => void;
}

export function useLogs(api: LogsApi, now: () => string): Logs {
  const heads = useResource((signal) => api.accounts(signal), { now, isEmpty: (data) => data.length === 0, refreshMs: ACCOUNTS_MS });
  const [entries, setEntries] = useState<Record<string, Entry>>({});
  const [names, setNames] = useState<LogNames>(NO_NAMES);
  const [limit, setLimit] = useState(LOG_PAGE);
  const [round, setRound] = useState({ at: 0, quiet: true });
  const [only, setOnly] = useState<{ key: string; at: number } | null>(null);
  const waiting = useRef<(() => void)[]>([]);
  const growing = useRef<Promise<void> | null>(null);

  const list = heads.state.data;
  const signature = list === null ? null : list.map((head) => `${head.key}|${head.status}`).join(",");
  const latest = useRef(list);
  latest.current = list;
  const latestLimit = useRef(limit);
  latestLimit.current = limit;

  // Who acted: the names are read once; an id shows where they are not known.
  useEffect(() => {
    let live = true;
    api.names().then(
      (found) => live && setNames(found),
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api]);

  // The accounts and their reads change together: a key or a status that moved, a round of reads, or a new limit.
  useEffect(() => {
    const heads_ = latest.current;
    if (heads_ === null) {
      return undefined;
    }
    const controller = new AbortController();
    const stop = round.quiet ? null : startUpdating();
    const wanted = heads_.filter((head) => head.status !== "needs_auth");
    const set = (key: string, entry: Entry) => {
      if (!controller.signal.aborted) {
        setEntries((current) => ({ ...current, [key]: entry }));
      }
    };
    void Promise.allSettled(
      wanted.map(async (head) => {
        setEntries((current) => ({ ...current, [head.key]: reading(current[head.key]) }));
        try {
          set(head.key, { phase: "done", log: await api.log(head, limit, controller.signal) });
        } catch (error: unknown) {
          set(head.key, { phase: "failed", error: toErrorView(error) });
        }
      }),
    ).finally(() => {
      stop?.();
      if (!controller.signal.aborted) {
        const done = waiting.current;
        waiting.current = [];
        growing.current = null;
        for (const release of done) {
          release();
        }
      }
    });
    return () => {
      controller.abort();
      stop?.();
    };
  }, [api, signature, round, limit]);

  // Leaving the view frees a press that is waiting.
  useEffect(
    () => () => {
      for (const release of waiting.current) {
        release();
      }
      waiting.current = [];
    },
    [],
  );

  // One account read again, on its own.
  useEffect(() => {
    if (only === null) {
      return undefined;
    }
    const head = latest.current?.find((row) => row.key === only.key);
    if (!head || head.status === "needs_auth") {
      return undefined;
    }
    const controller = new AbortController();
    // The person asked for this read, with the rows on the page: "Updating" says so until it answers.
    const stop = startUpdating();
    setEntries((current) => ({ ...current, [head.key]: reading(current[head.key]) }));
    api
      .log(head, latestLimit.current, controller.signal)
      .then(
        (log) => !controller.signal.aborted && setEntries((current) => ({ ...current, [head.key]: { phase: "done", log } })),
        (error: unknown) => !controller.signal.aborted && setEntries((current) => ({ ...current, [head.key]: { phase: "failed", error: toErrorView(error) } })),
      )
      .finally(stop);
    return () => {
      controller.abort();
      stop();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, only]);

  // The reads are repeated, quietly, while the view is open.
  useEffect(() => {
    if (signature === null) {
      return undefined;
    }
    const timer = setInterval(() => setRound((current) => ({ at: current.at + 1, quiet: true })), READS_MS);
    return () => clearInterval(timer);
  }, [signature]);

  const state = useMemo<ScreenState<LogBook>>(() => {
    if (heads.state.data === null) {
      return { ...heads.state, data: null };
    }
    const wanted = heads.state.data.filter((head) => head.status !== "needs_auth");
    // Nothing is read yet: the loading parts stay, as on the first read of any screen.
    const first = wanted.length > 0 && wanted.every((head) => isUnread(entries[head.key]));
    if (first) {
      return { ...loadingState<LogBook>(), slow: heads.state.slow };
    }
    return { ...heads.state, data: bookOf(heads.state.data, entries, names, limit) };
  }, [heads.state, entries, names, limit]);

  const more = useCallback((): Promise<void> => {
    if (growing.current) {
      return growing.current;
    }
    if (latestLimit.current >= LOG_MAX) {
      return Promise.resolve();
    }
    const done = new Promise<void>((resolve) => waiting.current.push(resolve));
    growing.current = done;
    setLimit((current) => Math.min(LOG_MAX, current + LOG_PAGE));
    setRound((current) => ({ at: current.at + 1, quiet: false }));
    return done;
  }, []);

  return {
    state,
    more,
    retry: useCallback(() => {
      setEntries({});
      heads.retry();
    }, [heads.retry]),
    reread: useCallback((key: string) => setOnly((current) => ({ key, at: (current?.at ?? 0) + 1 })), []),
  };
}
