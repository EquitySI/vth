/**
 * The reads and the few writes of the Bots tab (Spec 30 sections 4.1, 6.10.9 and 11, Spec 32 section 12): the bots
 * with their departments, a bot's view with its chats, schedules and latest runs, and a schedule. Each call is one of
 * the phone's allow-listed commands, built by `argv.ts`; the answers take the shapes of the design's contract, and a
 * failure rejects with an `ApiError` the screen shows verbatim. The open chat has its own: `screens/chat/client.ts` and `screens/chat/send.ts`.
 */
import { ApiError } from "../design/contract/common";
import type {
  BotListItem,
  BotSession,
  BotView,
  BotsView,
  DepartmentRow,
  MemoryRow,
} from "../design/contract/bots";
import { argv } from "./argv";
import { errorViewOf, unwrap } from "./errors";
import type { Envelope, Transport } from "./transport";
import type {
  BotInfo,
  BotsList,
  ChatSession as RealSession,
  DepartmentsList,
  MemoryList,
  RunInfo,
  ScheduleDetail,
  ScheduleInfo,
  ScheduleState,
  SchedulesList,
  SchedulesRuns,
} from "./types";

/** The most chats the list and the bot's view read, and the runs a bot's view shows (Spec 30 section 6.10.9). */
export const SESSIONS = 100;
export const BOT_SESSIONS = 50;
export const BOT_RUNS = 10;

/** One bot's view as the app draws it: the bot, its schedules and the latest runs of them. */
export interface BotPage {
  view: BotView;
  schedules: ScheduleInfo[];
  /** Newest first, at most `BOT_RUNS`. */
  runs: RunInfo[];
  scheduler: { enabled: boolean; running: boolean };
}

/** One bot's schedules: the bot (its name), the schedules and whether the scheduler runs. */
export interface BotSchedules {
  bot: { id: string; name: string };
  items: ScheduleInfo[];
  scheduler: { enabled: boolean; running: boolean };
}

export interface ScheduleView {
  bot: { id: string; name: string };
  detail: ScheduleDetail;
  /** Newest first. */
  runs: RunInfo[];
}

export interface BotsApi {
  list(signal?: AbortSignal): Promise<BotsView>;
  show(id: string, signal?: AbortSignal): Promise<BotPage>;
  schedules(botId: string, signal?: AbortSignal): Promise<BotSchedules>;
  schedule(botId: string, id: string, signal?: AbortSignal): Promise<ScheduleView>;
  /** Pause or resume one schedule; the answer is the schedule as it is now. */
  setEnabled(botId: string, id: string, enabled: boolean, signal?: AbortSignal): Promise<ScheduleInfo>;
  /** Run the schedule now on the PC; resolves when its turn ended. */
  runNow(botId: string, id: string, signal?: AbortSignal): Promise<void>;
  /** The bot's latest chat, or a new one: where its Chat button goes. */
  chatOf(botId: string, signal?: AbortSignal): Promise<string>;
}

/** A value that follows a flag (`--bot`, `--harness`): one that starts with a hyphen would be read as another flag. */
export function flagValue(value: string, args: string[]): string {
  if (value.startsWith("-")) {
    throw new ApiError({ code: "USAGE", message: `"${value}" is not an id.`, problems: [], retryable: false, command: args.slice(0, 2).join(" ") });
  }
  return value;
}

/** One command of the paired PC and its data; a failure is the `ApiError` a screen shows. */
export async function read<T>(transport: Transport, args: string[], signal: AbortSignal | undefined): Promise<T> {
  try {
    const envelope = await transport.run(args, signal ? { signal } : undefined);
    return unwrap<T>(envelope as Envelope<T>);
  } catch (error) {
    throw error instanceof ApiError ? error : new ApiError(errorViewOf(error, args));
  }
}

/** One changing command: sent once, with the name of the tap that asked for it, so the computer never runs it twice. */
export async function change<T>(transport: Transport, args: string[], requestId: string, stdin?: string): Promise<T> {
  try {
    return unwrap<T>((await transport.run(args, { requestId, ...(stdin === undefined ? {} : { stdin }) })) as Envelope<T>);
  } catch (error) {
    throw new ApiError(errorViewOf(error, args));
  }
}

/** `claude · sonnet`, or the chat default when a bot has no harness of its own. */
export function engineOf(harness: { name: string | null; model: string | null }): string | null {
  if (harness.name === null) {
    return null;
  }
  return harness.model ? `${harness.name} · ${harness.model}` : harness.name;
}

function latestOf(sessions: readonly RealSession[], bot: string): BotListItem["latest_session"] {
  const own = sessions.filter((session) => session.bot_id === bot).sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at))[0];
  return own ? { id: own.id, title: own.title, updated_at: own.updated_at } : null;
}

function botItemOf(bot: BotInfo, sessions: readonly RealSession[]): BotListItem {
  return {
    id: bot.id,
    name: bot.name,
    description: bot.description,
    kind: bot.kind,
    enabled: bot.enabled,
    department: bot.department,
    is_head: bot.is_head,
    harness: { name: bot.harness.name, model: bot.harness.model },
    latest_session: latestOf(sessions, bot.id),
  };
}

export function createBotsApi(transport: Transport): BotsApi {
  const sessionsOfBot = async (id: string, signal: AbortSignal | undefined) => {
    const data = await read<{ items: RealSession[] }>(transport, argv.chatSessionsList(BOT_SESSIONS, flagValue(id, ["chat", "sessions"])), signal);
    return data.items ?? [];
  };
  return {
    async list(signal) {
      const [bots, departments, sessions] = await Promise.all([
        read<BotsList>(transport, argv.botsList(), signal),
        read<DepartmentsList>(transport, argv.departmentsList(), signal),
        // The time of each bot's last chat: a failure here costs the times, not the list.
        read<{ items: RealSession[] }>(transport, argv.chatSessionsList(SESSIONS), signal).catch(() => ({ items: [] as RealSession[] })),
      ]);
      const rows: DepartmentRow[] = (departments.items ?? []).map((department) => ({ id: department.id, name: department.name, head: department.head }));
      return { items: (bots.items ?? []).map((bot) => botItemOf(bot, sessions.items ?? [])), departments: rows };
    },

    async show(id, signal) {
      const [bot, departments, sessions, memory, schedules, runs] = await Promise.all([
        read<BotInfo>(transport, argv.botsShow(id), signal),
        read<DepartmentsList>(transport, argv.departmentsList(), signal).catch(() => ({ items: [], unassigned: [] }) as DepartmentsList),
        sessionsOfBot(id, signal),
        read<MemoryList>(transport, argv.botsMemoryList(id), signal).catch(() => ({ items: [] }) as unknown as MemoryList),
        read<SchedulesList>(transport, argv.schedulesList(id), signal),
        read<SchedulesRuns>(transport, argv.botScheduleRuns(id, BOT_RUNS), signal),
      ]);
      const department = (departments.items ?? []).find((entry) => entry.id === bot.department);
      const rows: BotSession[] = sessions.map((session) => ({
        id: session.id,
        title: session.title,
        home: (session as RealSession & { home?: boolean }).home === true,
        updated_at: session.updated_at,
        message_count: session.message_count,
        schedule_id: session.schedule_id ?? null,
      }));
      const files: MemoryRow[] = (memory.items ?? []).map((file) => ({ name: file.file, bytes: file.bytes, updated_at: file.updated_at }));
      const view: BotView = {
        bot: {
          id: bot.id,
          name: bot.name,
          description: bot.description,
          kind: bot.kind,
          enabled: bot.enabled,
          department: bot.department,
          department_name: department?.name ?? null,
          is_head: bot.is_head,
          harness: { name: bot.harness.name, model: bot.harness.model, reasoning: bot.harness.reasoning },
          template: null,
        },
        stats: { skills: bot.stats.skills, memory_files: bot.stats.memory_files, files: bot.stats.files, over_limit: bot.stats.over_limit, memory_bytes: bot.stats.memory_bytes },
        sessions: rows,
        memory: files,
      };
      return { view, schedules: schedules.items ?? [], runs: runs.items ?? [], scheduler: schedules.scheduler };
    },

    async schedules(botId, signal) {
      const [data, bot] = await Promise.all([
        read<SchedulesList>(transport, argv.schedulesList(botId), signal),
        read<BotInfo>(transport, argv.botsShow(botId), signal).catch(() => null),
      ]);
      return { bot: { id: botId, name: bot?.name ?? botId }, items: data.items ?? [], scheduler: data.scheduler };
    },

    async schedule(botId, id, signal) {
      const [detail, runs, bot] = await Promise.all([
        read<ScheduleDetail>(transport, argv.scheduleShow(botId, id), signal),
        read<SchedulesRuns>(transport, argv.scheduleRuns(botId, id), signal).catch(() => ({ items: [] }) as unknown as SchedulesRuns),
        read<BotInfo>(transport, argv.botsShow(botId), signal).catch(() => null),
      ]);
      return { bot: { id: botId, name: bot?.name ?? botId }, detail, runs: runs.items ?? [] };
    },

    runNow: (botId, id, signal) => runScheduleNow(transport, botId, id, signal),

    async setEnabled(botId, id, enabled, signal) {
      const args = enabled ? argv.scheduleResume(botId, id) : argv.schedulePause(botId, id);
      const state = await read<ScheduleState>(transport, args, signal);
      if (state.scope === "one" && state.schedule) {
        return state.schedule;
      }
      return (await read<ScheduleDetail>(transport, argv.scheduleShow(botId, id), signal)) as ScheduleInfo;
    },

    async chatOf(botId, signal) {
      const sessions = await sessionsOfBot(botId, signal);
      const latest = sessions.sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at))[0];
      if (latest) {
        return latest.id;
      }
      const made = await read<RealSession | { session: RealSession }>(transport, argv.chatSessionsNew({ bot: flagValue(botId, ["chat", "sessions"]) }), signal);
      return ("session" in made ? made.session : made).id;
    },
  };
}

/** Runs the schedule now on the PC and resolves when its turn has ended (`bots schedules run`, streamed). */
export function runScheduleNow(transport: Transport, botId: string, id: string, signal?: AbortSignal, requestId?: string): Promise<void> {
  const args = argv.scheduleRun(botId, id);
  const handle = transport.stream(args, () => undefined, requestId === undefined ? undefined : { requestId });
  signal?.addEventListener("abort", () => void handle.cancel(), { once: true });
  return handle.done.then(
    (envelope) => {
      if (!envelope.ok) {
        throw new ApiError({ code: envelope.error?.code ?? "COMMAND_ERROR", message: envelope.error?.message ?? "The run did not start.", problems: [], retryable: false, command: "bots schedules" });
      }
    },
    (error: unknown) => {
      throw error instanceof ApiError ? error : new ApiError(errorViewOf(error, args));
    },
  );
}
