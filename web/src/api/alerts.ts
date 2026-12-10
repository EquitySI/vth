/** The alerts of the PC (Spec 16 section 18.34, Spec 30 section 14.7): `alerts list` and `alerts read`, and the counts
 *  the top bar's bell, Home's figure and the notifications share, read every 15 s. What an alert is, its severity and
 *  its words come from `vth`; nothing here decides them. */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef } from "react";
import type { AlertsApi, AlertsCounts, AlertsList, AlertsQuery, AlertsReadResult } from "../design/contract/alerts";
import { ApiError, flag, opt, run } from "./cli";
import { viewed } from "./settings";
import { readAlertCounts } from "./shell";

/** The shell reads the counts this often (Spec 16 section 18.1). */
export const COUNTS_MS = 15_000;

/** The one cache entry of the counts: the shell, the bell, Home's figure and the toasts all read it. */
export const ALERT_COUNTS_KEY = ["shell", "alerts"] as const;

/** `["alerts", "list", ...]`: `--unread` for the Unread filter, `--limit N`, and `--before ID` for the next page. */
export const listArgv = (query: AlertsQuery): (string | number)[] => [
  "alerts",
  "list",
  ...flag("unread", query.unread),
  "--limit",
  query.limit,
  ...opt("before", query.before),
];

/** `["alerts", "read", ID]`, with `--through` for Mark all read. */
export const readArgv = (id: string, through: boolean): string[] => ["alerts", "read", id, ...flag("through", through)];

/** `vth alerts list` (vt.alerts.list.v1), newest first. */
export const alertsList = (query: AlertsQuery): Promise<AlertsList> => run<AlertsList>(listArgv(query));

/** `vth alerts read ID [--through]` (vt.alerts.read.v1). */
export const alertsRead = (id: string, through: boolean): Promise<AlertsReadResult> => run<AlertsReadResult>(readArgv(id, through));

/** The PC runs a vth without alerts: the command is refused (Spec 16 section 18.34, `FORBIDDEN_COMMAND`). */
export const isForbidden = (error: unknown): boolean => error instanceof ApiError && error.kind === "FORBIDDEN_COMMAND";

type Listener = (counts: AlertsCounts) => void;

/** The calls of the screen's contract over the two commands. A command cannot be cancelled, so the screen's abort
 * signal only stops it from using the answer. `subscribe` is fed by the counts the shell already reads (`announce`),
 * so the screen asks nothing more than the shell does. */
export function createAlertsApi(onRead: () => void = () => undefined): AlertsApi & { announce: (counts: AlertsCounts) => void } {
  const listeners = new Set<Listener>();
  return {
    list: (query) => viewed(() => alertsList(query), "alerts list"),
    // The bell and Home's figure read the counts again at once: a read that changed nothing leaves them as they were.
    read: (id, options) => viewed(() => alertsRead(id, options.through), "alerts read").finally(onRead),
    subscribe(onCounts) {
      listeners.add(onCounts);
      return () => {
        listeners.delete(onCounts);
      };
    },
    announce(counts) {
      for (const listener of [...listeners]) {
        listener(counts);
      }
    },
  };
}

export interface AlertCountsState {
  /** The last answer, kept while a later read fails. Null before the first answer. */
  counts: AlertsCounts | null;
  /** The first read has not answered. */
  checking: boolean;
  /** The PC answered `FORBIDDEN_COMMAND`: it has no alerts, and the bell and the figure are hidden. */
  forbidden: boolean;
  /** The words of the last failure, or null: the bell shows `-` with them as its tooltip. */
  failure: string | null;
}

/** The counts of `alerts list --limit 0`, read every 15 s and shared by everything that shows them. */
export function useAlertCounts(): AlertCountsState {
  const query = useQuery({
    queryKey: ALERT_COUNTS_KEY,
    queryFn: readAlertCounts,
    refetchInterval: COUNTS_MS,
    retry: false,
    refetchOnWindowFocus: false,
    staleTime: 5_000,
  });
  const forbidden = query.isError && isForbidden(query.error);
  return {
    counts: forbidden ? null : (query.data ?? null),
    checking: query.isPending,
    forbidden,
    failure: query.isError && !forbidden ? (query.error instanceof Error ? query.error.message : String(query.error)) : null,
  };
}

/** An alerts API whose `subscribe` follows the shared counts: a screen that shows the list reloads when they change. */
export function useAlertsApi(counts: AlertsCounts | null): AlertsApi {
  const qc = useQueryClient();
  const api = useMemo(() => createAlertsApi(() => void qc.invalidateQueries({ queryKey: ALERT_COUNTS_KEY })), [qc]);
  const last = useRef<AlertsCounts | null>(null);
  useEffect(() => {
    if (counts && last.current !== counts) {
      last.current = counts;
      api.announce(counts);
    }
  }, [api, counts]);
  return api;
}
