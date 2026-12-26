import { argv } from "../../api/argv";
import { flagValue, read } from "../../api/bots";
import { agentOf, createChatsApi, type ChatsApi } from "../../api/chats";
import type { Transport } from "../../api/transport";
import type { BotsList, ChatMessage, ChatSession as SessionInfo, SearchHit } from "../../api/types";
import type { ChatBotChoice, ChatMessageRow, ChatSearchHit, ChatSession } from "../../design/contract/chat";
import { ApiError } from "../../design/contract/common";
import { unpaired } from "../shared/refresh";
import { isUnconfirmed } from "./chat";
import { storedItems, type StoredItem } from "./reducer";

// What the open chat asks its computer (Spec 30 section 6.10.9): the chat with its messages and the rows of its turns, the search
// through the messages, whether a turn runs, and Rename, Delete and Renew Home. A message goes out in send.ts.

/** One chat as `chat sessions show` returns it, with the agents of the computer for the names. */
export interface OpenChat {
  session: ChatSession;
  messages: ChatMessageRow[];
  /** The rows of its turns, each with the question it answers. */
  items: StoredItem[];
  bots: ChatBotChoice[];
}

export interface ChatClient extends Pick<ChatsApi, "sessions" | "harnesses" | "models"> {
  open(id: string, signal?: AbortSignal): Promise<OpenChat>;
  /** Does a turn of this chat run now, whoever started it? Rejects when the computer did not answer. */
  working(id: string): Promise<boolean>;
  /** The chats with these words in the title or in a message, each once. */
  search(query: string, signal?: AbortSignal): Promise<ChatSearchHit[]>;
  rename(id: string, title: string): Promise<ChatSession>;
  remove(id: string): Promise<void>;
  /** Starts the Home of `agent` again, if `home` is still it; the new one. */
  renewHome(agent: string, home: string): Promise<ChatSession>;
}

export const SEARCH_HITS = 50;

/** What an older vth does not let the app do. */
export const UPDATE_COMPUTER = "Update vth on the computer to do this from here.";

export function sessionOf(session: SessionInfo): ChatSession {
  return {
    id: session.id,
    title: session.title,
    harness: session.harness,
    model: session.model,
    reasoning: session.reasoning ?? null,
    bot_id: session.bot_id ?? null,
    updated_at: session.updated_at,
    message_count: session.message_count,
    home: session.home === true,
    schedule_id: session.schedule_id ?? null,
  };
}

export function messageRowOf(message: ChatMessage): ChatMessageRow {
  const { harness = null, model = null } = message as ChatMessage & { harness?: string | null; model?: string | null };
  return { id: message.id, role: message.role, content: message.content, created_at: message.created_at, harness, model };
}

const BEFORE = 40;
const LENGTH = 120;

/** The part of a message around the words that were searched; empty when they are not in it (they are in the title). */
export function snippetOf(content: string, query: string): string {
  const text = content.replace(/\s+/g, " ").trim();
  const lower = text.toLowerCase();
  const words = query.trim().toLowerCase();
  const at = [words, ...words.split(/\s+/)].map((word) => lower.indexOf(word)).find((found) => found >= 0) ?? -1;
  if (at < 0) {
    return "";
  }
  const from = at <= BEFORE ? 0 : text.indexOf(" ", at - BEFORE) + 1 || at;
  const start = Math.min(from, at);
  return `${start > 0 ? "…" : ""}${text.slice(start, start + LENGTH)}${text.length > start + LENGTH ? "…" : ""}`;
}

const inSession = (made: SessionInfo | { session: SessionInfo }): ChatSession => sessionOf("session" in made ? made.session : made);

/** The computer answered that it does not know the chat; anything else leaves the question open. */
async function knownOr<T>(asked: Promise<T>): Promise<T | null> {
  return asked.catch((error: unknown) => {
    if (error instanceof ApiError && !isUnconfirmed(error.view.code)) {
      return null;
    }
    throw error;
  });
}

export function createChatClient(transport: Transport | null): ChatClient {
  if (transport === null) {
    return { open: unpaired, working: unpaired, sessions: unpaired, search: unpaired, rename: unpaired, remove: unpaired, renewHome: unpaired, harnesses: unpaired, models: unpaired };
  }
  const { sessions, harnesses, models } = createChatsApi(transport);
  const show = (id: string, signal?: AbortSignal) => read<{ session: SessionInfo; messages: ChatMessage[]; items?: unknown }>(transport, argv.chatSessionsShow(id), signal);
  const agents = async (signal?: AbortSignal) => (await read<BotsList>(transport, argv.botsList(), signal)).items ?? [];
  return {
    sessions,
    harnesses,
    models,

    async open(id, signal) {
      const [chat, bots] = await Promise.all([
        show(id, signal),
        // Without the agents the chat shows their ids for names.
        agents(signal).catch(() => []),
      ]);
      return {
        session: sessionOf(chat.session),
        messages: chat.messages.map(messageRowOf),
        items: storedItems(chat.items),
        bots: bots.map((bot) => ({ id: bot.id, name: bot.name, enabled: bot.enabled, avatar: agentOf(bot).avatar })),
      };
    },

    async working(id) {
      const listed = (await sessions()).find((session) => session.id === id);
      // The list has the newest chats only.
      const session = listed ?? (await knownOr(show(id)))?.session;
      if (!session) {
        return false; // the send says that the chat is gone
      }
      if (session.work !== undefined) {
        return session.work?.state === "working";
      }
      // An older vth does not say what a chat does, only that an agent replies in one of its chats.
      return session.bot_id !== null && (await agents()).some((bot) => bot.id === session.bot_id && bot.replying === true);
    },

    async search(query, signal) {
      const { items = [] } = await read<{ items?: SearchHit[] }>(transport, argv.chatSearch(query, SEARCH_HITS), signal);
      const hits = new Map<string, ChatSearchHit>();
      for (const hit of items) {
        const known = hits.get(hit.session_id);
        if (!known?.snippet) {
          hits.set(hit.session_id, { session_id: hit.session_id, title: hit.session_title, snippet: snippetOf(hit.content, query) });
        }
      }
      return [...hits.values()];
    },

    rename: async (id, title) => inSession(await read<SessionInfo | { session: SessionInfo }>(transport, argv.chatSessionsRename(id, title), undefined)),

    remove: async (id) => void (await read(transport, argv.chatSessionsDelete(id), undefined)),

    async renewHome(agent, home) {
      const args = argv.chatSessionsRenew(flagValue(agent, ["chat", "sessions"]), flagValue(home, ["chat", "sessions"]));
      try {
        return sessionOf((await read<{ home: SessionInfo }>(transport, args, undefined)).home);
      } catch (error) {
        if (error instanceof ApiError && error.view.code === "FORBIDDEN_COMMAND") {
          throw new ApiError({ ...error.view, message: UPDATE_COMPUTER });
        }
        throw error;
      }
    },
  };
}

