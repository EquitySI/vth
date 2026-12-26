/**
 * The reads and the few writes of the Bots tab (Spec 30 sections 4.1, 6.10.9 and 11, Spec 32 section 12): the bots
 * with their departments, a bot's view with its chats, schedules and latest runs, a schedule, and Chat's sessions,
 * messages, search, harnesses and New chat. Each call is one of the phone's allow-listed commands, built by `argv.ts`;
 * the answers take the shapes of the design's contract, and a failure rejects with an `ApiError` the screen shows
 * verbatim. The streamed `chat send`, with its reattach and cancel, is not here: it is `screens/chat/send.ts`.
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
import {
  IDLE_TURN,
  type ChatApi,
  type ChatBotChoice,
  type ChatMessageRow,
  type ChatSearchHit,
  type ChatSession,
  type ChatView,
  type HarnessChoice,
  type NewChatInput,
} from "../design/contract/chat";
import { isReady } from "../features/chat/harness";
import { argv } from "./argv";
import { errorViewOf } from "./home";
import { unwrap } from "./errors";
import type { Envelope, Transport } from "./transport";
import type {
  BotInfo,
  BotsList,
  ChatMessage,
  ChatSession as RealSession,
  DepartmentsList,
  HarnessInfo,
  MemoryList,
  RunInfo,
  ScheduleDetail,
  ScheduleInfo,
  ScheduleState,
  SchedulesList,
  SchedulesRuns,
  SearchHit,
} from "./types";

/** The most chats the list and the bot's view read, and the runs a bot's view shows (Spec 30 section 6.10.9). */
export const SESSIONS = 100;
export const BOT_SESSIONS = 50;
export const BOT_RUNS = 10;
export const SEARCH_HITS = 50;

/** A bot Chat can start a chat with, and what it answers with, as text. */
export interface EngineBot extends ChatBotChoice {
  engine: string | null;
}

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
function flagValue(value: string, args: string[]): string {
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


/** `claude · sonnet`, or the chat default when a bot has no harness of its own. */
export function engineOf(harness: { name: string | null; model: string | null }): string | null {
  if (harness.name === null) {
    return null;
  }
  return harness.model ? `${harness.name} · ${harness.model}` : harness.name;
}

function sessionOf(session: RealSession): ChatSession {
  return {
    id: session.id,
    title: session.title,
    harness: session.harness,
    model: session.model,
    bot_id: session.bot_id ?? null,
    updated_at: session.updated_at,
    message_count: session.message_count,
    home: (session as RealSession & { home?: boolean }).home === true,
    schedule_id: session.schedule_id ?? null,
  };
}

export function messageRowOf(message: ChatMessage): ChatMessageRow {
  const raw = message as ChatMessage & { harness?: string | null; model?: string | null };
  return { id: message.id, role: message.role, content: message.content, created_at: message.created_at, harness: raw.harness ?? null, model: raw.model ?? null, context: null };
}


function harnessOf(info: HarnessInfo): HarnessChoice {
  const ready = isReady(info);
  const reason = ready ? null : info.status === "not_detected" ? "Not detected on the PC" : info.status === "disabled" || !info.enabled ? "Turned off in Settings on the PC" : info.status === "planned" ? "Not available yet" : "Sign-in needed";
  return { name: info.name, display_name: info.display_name, ready, reason, login_hint: info.login_hint ?? null, models: [] };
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
export function runScheduleNow(transport: Transport, botId: string, id: string, signal?: AbortSignal): Promise<void> {
  const args = argv.scheduleRun(botId, id);
  const handle = transport.stream(args, () => undefined);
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

// ------------------------------------------------------------------------------------------------ Chat

/** What the stream sends is `screens/chat/send.ts`'s: the rest of the design's ChatApi is here. */
export type ChatReads = Omit<ChatApi, "send" | "subscribe">;

export function createChatReads(transport: Transport): ChatReads {
  let known: RealSession[] = [];
  const sessions = async (signal: AbortSignal | undefined) => {
    const data = await read<{ items: RealSession[] }>(transport, argv.chatSessionsList(SESSIONS), signal);
    known = data.items ?? [];
    return known;
  };
  return {
    async view(sessionId, signal) {
      // Only the chat that was asked for is opened: with none, the list shows alone.
      const [list, bots, harnesses, opened] = await Promise.all([
        sessions(signal),
        read<BotsList>(transport, argv.botsList(), signal).catch(() => ({ items: [], total: 0 }) as BotsList),
        read<{ items: HarnessInfo[] }>(transport, argv.chatHarnessesList(), signal),
        sessionId === null ? Promise.resolve(null) : read<{ session: RealSession; messages: ChatMessage[] }>(transport, argv.chatSessionsShow(sessionId), signal),
      ]);
      const choices: HarnessChoice[] = (harnesses.items ?? []).map(harnessOf);
      const active = opened ? { session: sessionOf(opened.session), messages: opened.messages.map(messageRowOf) } : null;
      const own = active ? choices.find((choice) => choice.name === active.session.harness) : choices.find((choice) => choice.ready);
      const view: ChatView = {
        sessions: list.map(sessionOf),
        active,
        turn: IDLE_TURN,
        harness_ready: own?.ready ?? false,
        harness: { name: own?.name ?? active?.session.harness ?? "", login_hint: own?.login_hint ?? null },
        bots: (bots.items ?? []).map((bot): EngineBot => ({ id: bot.id, name: bot.name, enabled: bot.enabled, engine: engineOf(bot.harness) })),
        harnesses: choices,
        page_contexts: [],
        server_name: null,
      };
      return view;
    },

    async search(query, signal) {
      const data = await read<{ items: SearchHit[] }>(transport, argv.chatSearch(query, SEARCH_HITS), signal);
      const byId = new Map(known.map((session) => [session.id, session]));
      const seen = new Set<string>();
      const hits: ChatSearchHit[] = [];
      for (const hit of data.items ?? []) {
        if (seen.has(hit.session_id)) {
          continue;
        }
        seen.add(hit.session_id);
        const session = byId.get(hit.session_id);
        hits.push({ session_id: hit.session_id, title: hit.session_title, bot_id: session?.bot_id ?? null, updated_at: session?.updated_at ?? hit.created_at, snippet: hit.content.replace(/\s+/g, " ").slice(0, 120) });
      }
      return hits;
    },

    async harnesses(signal) {
      const data = await read<{ items: HarnessInfo[] }>(transport, argv.chatHarnessesList(), signal);
      return (data.items ?? []).map(harnessOf);
    },

    async newSession(input: NewChatInput, signal) {
      const args = argv.chatSessionsNew({
        ...(input.bot_id ? { bot: flagValue(input.bot_id, ["chat", "sessions"]) } : {}),
        ...(input.harness ? { harness: flagValue(input.harness, ["chat", "sessions"]) } : {}),
      });
      const made = await read<RealSession | { session: RealSession }>(transport, args, signal);
      return sessionOf("session" in made ? made.session : made);
    },

    async rename(id, title, signal) {
      const made = await read<RealSession | { session: RealSession }>(transport, argv.chatSessionsRename(id, title), signal);
      return sessionOf("session" in made ? made.session : made);
    },

    async remove(id, signal) {
      const done = await read<{ id: string; deleted: boolean }>(transport, argv.chatSessionsDelete(id), signal);
      return { id: done.id, deleted: true as const };
    },
  };
}

