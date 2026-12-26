/**
 * The reads of the Feed, the Chats list and New chat (Spec 30 sections 6.10.2 and 6.10.9): the chats of every agent with what each one is
 * doing, the agents, and the newest unread alerts. Each is a call of its own, so one that fails empties only its part.
 */
import type { AgentRow, AgentStatus, AgentsView, AvatarArt } from "../design/contract/agents";
import type { AlertsList } from "../design/contract/alerts";
import { byUrgency, type ChatEntry, type ChatList } from "../design/contract/chatList";
import type { HarnessModel, HarnessRow, HarnessState } from "../design/contract/providers";
import { argv } from "./argv";
import { SESSIONS, read } from "./bots";
import type { Transport } from "./transport";
import type { BotInfo, BotsList, ChatSession, ChatWork, HarnessInfo, ModelInfo, ModelsResult } from "./types";

export interface ChatsApi {
  sessions(signal?: AbortSignal): Promise<ChatSession[]>;
  agents(signal?: AbortSignal): Promise<AgentsView>;
  /** The newest alerts nobody read yet. */
  unread(limit: number, signal?: AbortSignal): Promise<AlertsList>;
  /** What a new chat can answer with. */
  harnesses(signal?: AbortSignal): Promise<HarnessRow[]>;
  /** The models of one harness, each with its reasoning levels. The computer may have to start the harness to ask it. */
  models(harness: HarnessRow, signal?: AbortSignal): Promise<HarnessModel[]>;
}

function statusOf(bot: BotInfo): AgentStatus {
  if (!bot.enabled) {
    return "off";
  }
  return bot.replying ? "replying" : bot.paused ? "paused" : "idle";
}

/** The mark the owner chose. A picture of their own is a file on the computer: the mark stands for it here. */
function artOf(bot: BotInfo): AvatarArt | null {
  return bot.avatar ? { style: bot.avatar.style, tint: bot.avatar.tint, seed: bot.name } : null;
}

export function agentOf(bot: BotInfo): AgentRow {
  return {
    id: bot.id,
    name: bot.name,
    description: bot.description,
    kind: bot.kind,
    enabled: bot.enabled,
    department: bot.department,
    is_head: bot.is_head,
    harness: { name: bot.harness.name, model: bot.harness.model },
    reasoning: bot.harness.reasoning,
    status: statusOf(bot),
    avatar: artOf(bot),
  };
}

/** What a working chat does, in words. The computer sends a word of a fixed list; one this app does not know says nothing. */
const ACTIVITY: Readonly<Record<string, string>> = {
  thinking: "Thinking",
  writing: "Writing the answer",
  reading: "Reading",
  searching: "Searching",
  editing: "Editing a file",
  command: "Running a command",
  web: "Looking on the web",
  agent: "Working with another agent",
  tool: "Using a tool",
};

function lineOf(work: ChatWork): string | null {
  if (work.state === "waiting") {
    return "Asks for your approval";
  }
  return work.activity ? (ACTIVITY[work.activity] ?? null) : null;
}

/** The sessions of one computer as the app lists them; `agents` names who answers (their id until it was read). */
export function chatListOf(sessions: readonly ChatSession[], agents: AgentsView | null, computer: ChatEntry["computer"]): ChatList {
  const known = new Map((agents?.items ?? []).map((agent) => [agent.id, agent]));
  const items = sessions.map((session): ChatEntry => {
    const agent = session.bot_id ? known.get(session.bot_id) : undefined;
    const work = session.work ?? null;
    return {
      id: session.id,
      title: session.title,
      agent: session.bot_id ? { id: session.bot_id, name: agent?.name ?? session.bot_id, avatar: agent?.avatar ?? null } : null,
      computer,
      state: work?.state ?? null,
      line: work ? lineOf(work) : null,
      updated_at: work?.since ?? session.updated_at,
    };
  });
  return { items: items.sort(byUrgency), silent: [], states: sessions.length === 0 || sessions.some((session) => session.work !== undefined) };
}

function harnessStateOf(info: HarnessInfo): HarnessState {
  if (info.status === "disabled" || !info.enabled) {
    return "off";
  }
  if (info.status !== "ready" || !info.detected || info.state === "not-installed") {
    return "missing";
  }
  return info.state === "needs-login" ? "sign-in" : "ready";
}

export function harnessRowOf(info: HarnessInfo): HarnessRow {
  const levels = info.efforts ?? [];
  const own = info.default_effort ?? null;
  return {
    id: info.name,
    name: info.display_name,
    state: harnessStateOf(info),
    models: (info.models ?? []).map((model) => ({ id: model.id, name: model.name, note: null, isDefault: model.is_default, levels, defaultLevel: own !== null && levels.includes(own) ? own : null })),
  };
}

/** The list of `chat models` says more than the harness's row: a line for each model and the levels of its own. */
function modelOf(model: ModelInfo, known: HarnessRow): HarnessModel {
  const own = known.models[0]?.defaultLevel ?? null;
  const levels = model.reasoning_levels ?? [];
  return { id: model.id, name: model.name, note: model.description || null, isDefault: model.is_default, levels, defaultLevel: own !== null && levels.includes(own) ? own : null };
}

export function createChatsApi(transport: Transport): ChatsApi {
  return {
    sessions: async (signal) => (await read<{ items?: ChatSession[] }>(transport, argv.chatSessionsList(SESSIONS), signal)).items ?? [],
    agents: async (signal) => ({ items: ((await read<BotsList>(transport, argv.botsList(), signal)).items ?? []).map(agentOf) }),
    unread: (limit, signal) => read<AlertsList>(transport, argv.alertsList({ unread: true, limit }), signal),
    harnesses: async (signal) => ((await read<{ items?: HarnessInfo[] }>(transport, argv.chatHarnessesList(), signal)).items ?? []).map(harnessRowOf),
    models: async (harness, signal) => ((await read<ModelsResult>(transport, argv.chatModels(harness.id), signal)).items ?? []).map((model) => modelOf(model, harness)),
  };
}
