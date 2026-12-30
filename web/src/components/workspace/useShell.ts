import { useQueries, useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { useEffect, useEffectEvent, useMemo, useState } from "react";
import { errorText } from "../../api/cli";
import { useJobs } from "../../api/jobs";
import { keys as connectorKeys, listAccounts } from "../../api/connectors";
import { liveAccounts, readAlertCounts, readPaper, readRemote, readSidebarBots, readVersion } from "../../api/shell";
import type { ErrorView, ScreenState } from "../../design/contract/common";
import type { ShellFailures, ShellView, SidebarBot } from "../../design/contract/workspace";
import { useThemePref } from "../../lib/theme";
import { useI18n } from "../../lib/i18n";
import { SLOW_AFTER_MS, emptyState, errorState, fullState, loadingState } from "../../screens/shared/state";
import { pictureOf } from "../../screens/bots/agentsClient";
import { useUpdateCheck } from "../../screens/settings/updateCheck";

// What the shell shows of the PC (Spec 16 section 18.1), each source on its own: a source that fails is `-` in the top
// bar with the reason, and the shell never blocks on it. The reads repeat as the spec gives: the version, the paper
// session and the alerts every 15 s, the accounts and the remote server every 30 s.

const FAST = 15_000;
const SLOW = 30_000;

const NO_BOTS: readonly SidebarBot[] = [];

const quiet = { retry: false, refetchOnWindowFocus: false, staleTime: 5_000 } as const;

const viewOf = (error: unknown): ErrorView => ({ code: "ERROR", message: errorText(error), problems: [], retryable: true, command: null });

/** Whether a first read has been on its way for long enough to say "Still working...". */
function useSlow(waiting: boolean): boolean {
  const [slow, setSlow] = useState(false);
  const start = useEffectEvent(() => setSlow(false));
  useEffect(() => {
    if (!waiting) {
      start();
      return undefined;
    }
    const timer = setTimeout(() => setSlow(true), SLOW_AFTER_MS);
    return () => clearTimeout(timer);
  }, [waiting]);
  return slow;
}

/** The pictures that were read, by their digest. */
const picturesRead = (results: UseQueryResult<readonly [sha256: string, src: string]>[]): Record<string, string> => Object.fromEntries(results.flatMap(({ data }) => (data ? [data] : [])));

/** The agents' own pictures by their digest, each read once: the mark stands until it is there. One that could not be read
 * is asked for again at the pace of the bar. */
function usePictures(bots: readonly SidebarBot[]): Record<string, string> {
  const wanted = new Map(bots.flatMap((bot) => (bot.avatar?.picture ? [[bot.avatar.picture.sha256, bot.id] as const] : [])));
  return useQueries({
    queries: [...wanted].map(([sha256, id]) => ({
      queryKey: ["agent-picture", sha256],
      queryFn: async () => [sha256, await pictureOf(id, sha256)] as const,
      ...quiet,
      staleTime: Infinity,
      refetchInterval: (query: { state: { status: string } }) => (query.state.status === "error" ? SLOW : (false as const)),
    })),
    combine: picturesRead,
  });
}

export interface Shell {
  shell: ScreenState<ShellView>;
  failures: ShellFailures;
  bots: ScreenState<SidebarBot[]>;
  /** Read the PC's state and the bots again. */
  retry: () => void;
}

const failure = (result: UseQueryResult<unknown>): string | undefined => (result.isError ? errorText(result.error) : undefined);

export function useShell(): Shell {
  const qc = useQueryClient();
  const { locale } = useI18n();
  const [theme] = useThemePref();
  const update = useUpdateCheck();
  const jobs = useJobs();
  const [version, paper, accounts, alerts, remote] = useQueries({
    queries: [
      { queryKey: ["health"], queryFn: readVersion, refetchInterval: FAST, ...quiet },
      { queryKey: ["shell", "paper"], queryFn: readPaper, refetchInterval: FAST, ...quiet },
      { queryKey: connectorKeys.accounts(), queryFn: listAccounts, select: liveAccounts, refetchInterval: SLOW, ...quiet },
      { queryKey: ["shell", "alerts"], queryFn: readAlertCounts, refetchInterval: FAST, ...quiet },
      { queryKey: ["shell", "remote"], queryFn: readRemote, refetchInterval: SLOW, ...quiet },
    ],
  });
  const tree = useQuery({ queryKey: ["bots", "sidebar"], queryFn: readSidebarBots, refetchInterval: SLOW, ...quiet });

  const pictures = usePictures(tree.data ?? NO_BOTS);

  // A chat made or renamed from this window changes the tree: it is read again (Spec 16 section 18.1).
  useEffect(
    () =>
      qc.getQueryCache().subscribe((event) => {
        if (event.type === "updated" && event.action.type === "invalidate" && event.query.queryKey[0] === "chat-sessions") {
          void qc.invalidateQueries({ queryKey: ["bots", "sidebar"] });
        }
      }),
    [qc],
  );

  const failures: ShellFailures = {};
  const note = (name: keyof ShellFailures, result: UseQueryResult<unknown>) => {
    const text = failure(result);
    if (text !== undefined) {
      failures[name] = text;
    }
  };
  note("server", version);
  note("paper", paper);
  note("live", accounts);
  note("alerts", alerts);
  note("remote", remote);
  note("update", update);

  const slowShell = useSlow(version.isPending);
  const first = version.isPending;
  const shell = useMemo<ScreenState<ShellView>>(() => {
    if (first) {
      return loadingState(slowShell);
    }
    const at = new Date().toISOString();
    const rows = accounts.data?.accounts ?? [];
    const view: ShellView = {
      server: version.data ?? { ok: false, version: null },
      server_name: remote.data?.running ? (remote.data.server?.name ?? null) : null,
      jobs: { running: jobs.filter((job) => job.state === "running").length, queued: jobs.filter((job) => job.state === "queued").length },
      paper: paper.data ?? { state: "none", session_id: null },
      live: accounts.data?.live ?? { live: 0, halted: 0, needs_auth: 0 },
      accounts: rows,
      remote: { running: remote.data?.running ?? false, devices_active: remote.data?.devices.active ?? 0, pending_codes: remote.data?.pending_codes ?? 0 },
      alerts: alerts.data ?? { unread: 0, worst: null, newest: null },
      update: update.data ? { current: update.data.current, latest: update.data.latest, available: update.data.available } : null,
      locale,
      theme,
    };
    return version.isError ? errorState(viewOf(version.error), fullState(view, at)) : fullState(view, at);
  }, [first, slowShell, version.data, version.isError, version.error, paper.data, accounts.data, alerts.data, remote.data, update.data, jobs, locale, theme]);

  const botsSlow = useSlow(tree.isPending);
  const bots = useMemo<ScreenState<SidebarBot[]>>(() => {
    const at = new Date().toISOString();
    if (tree.data) {
      const rows = tree.data.map((bot) => (bot.avatar?.picture ? { ...bot, picture: pictures[bot.avatar.picture.sha256] } : bot));
      return tree.isError ? { ...fullState(rows, at), error: viewOf(tree.error), stale: true } : rows.length === 0 ? emptyState(rows, at) : fullState(rows, at);
    }
    return tree.isError ? errorState(viewOf(tree.error)) : loadingState(botsSlow);
  }, [tree.data, tree.isError, tree.error, botsSlow, pictures]);

  return {
    shell,
    failures,
    bots,
    retry: () => {
      void qc.invalidateQueries({ queryKey: ["health"] });
      void qc.invalidateQueries({ queryKey: ["shell"] });
      void qc.invalidateQueries({ queryKey: ["bots", "sidebar"] });
      void qc.invalidateQueries({ queryKey: connectorKeys.accounts() });
    },
  };
}
