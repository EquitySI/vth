/** The reads of the workspace shell (Spec 16 section 18.1): the PC's state for the top bar, and the bots of the
 *  sidebar with their chats and schedules. Each is one `vth` command through `run`, so the browser and the desktop
 *  app share them; the shell reads nothing else, and what leaves the PC is the update check (`screens/settings/updateCheck.ts`). */
import type { Severity } from "../design/contract/alerts";
import type { LiveAccount } from "../design/contract/overview";
import type { ShellView, SidebarBot } from "../design/contract/workspace";
import { ApiError, run } from "./cli";
import { type AccountStatus, type AccountView, accountStatus } from "./connectors";
import type { PaperStatus } from "./paper-types";
import { botsList } from "./bots";
import { sessionsForBots } from "./dock";
import { schedulesList } from "./schedules";
import { versionInfo } from "./settings";
import { paperStatus } from "./paper";

export type ShellSources = "server" | "jobs" | "paper" | "live" | "remote" | "alerts" | "update";

/** `vt.alerts.list.v1` with `--limit 0`: the counts only. */
export interface AlertCounts {
  unread: number;
  worst: Severity | null;
  newest: string | null;
}

/** `vt.remote.status.v1`: what the top bar and the system menu need of it. */
export interface RemoteStatus {
  running: boolean;
  server: { name: string } | null;
  devices: { active: number };
  pending_codes: number;
}

export const readVersion = async (): Promise<{ ok: boolean; version: string | null }> => {
  const found = await versionInfo();
  return { ok: true, version: found.version };
};

/** `paper status`: no session (the command says there is no paper state) is `none`, not a failure. */
export async function readPaper(): Promise<ShellView["paper"]> {
  let status: PaperStatus;
  try {
    status = await paperStatus();
  } catch (error) {
    if (error instanceof ApiError && /no paper state/i.test(error.message)) {
      return { state: "none", session_id: null };
    }
    throw error;
  }
  if (!status.session) {
    return { state: "none", session_id: null };
  }
  const state = status.control_state === "paused" || status.control_state === "stopped" ? status.control_state : "running";
  return { state, session_id: status.session.id };
}

export const readAlertCounts = (): Promise<AlertCounts> => run<AlertCounts>(["alerts", "list", "--limit", 0]);

export const readRemote = (): Promise<RemoteStatus> => run<RemoteStatus>(["remote", "status"]);

/** The key, environment and status of each account, and how many trade: the top bar's. It reads the list the Connectors
 * page reads (`keys.accounts()`), so the two share one cache entry and this only selects from it. */
export function liveAccounts(all: readonly AccountView[]): { accounts: LiveAccount[]; live: ShellView["live"] } {
  const accounts = all.map((account) => ({
    key: account.key,
    environment: account.environment,
    status: accountStatus(account),
  }));
  const count = (status: AccountStatus) => accounts.filter((account) => account.status === status).length;
  return { accounts, live: { live: count("live"), halted: count("halted"), needs_auth: count("needs_auth") } };
}

/** The sidebar's tree from `bots list`, `chat sessions list` and `bots schedules list`: the Home chat first, then the
 * newest; `busy` is the window's to set. */
export async function readSidebarBots(): Promise<SidebarBot[]> {
  const [bots, sessions, schedules] = await Promise.all([
    botsList(),
    sessionsForBots(100),
    schedulesList().catch(() => ({ items: [] })),
  ]);
  return bots.items.map((bot) => ({
    id: bot.id,
    name: bot.name,
    description: bot.description,
    enabled: bot.enabled,
    chats: sessions
      .filter((session) => session.bot_id === bot.id)
      .sort((a, b) => Number(b.home) - Number(a.home) || b.updated_at.localeCompare(a.updated_at))
      .map((session) => ({ id: session.id, title: session.title, home: session.home, updated_at: session.updated_at })),
    schedules: schedules.items
      .filter((schedule) => schedule.bot_id === bot.id)
      .map((schedule) => ({ id: schedule.id, name: schedule.name, status: schedule.status, next_run_at: schedule.next_run_at })),
    busy: false,
    replying: bot.replying,
    paused: bot.paused,
    last_spoke_at: bot.last_spoke_at,
    avatar: bot.avatar,
  }));
}
