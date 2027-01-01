import { botsList } from "../../api/bots";
import { sessionDetail, sessionHome, sessionNew, sessionsOfBot } from "../../api/dock";
import { readRemote } from "../../api/shell";
import type { DockSession } from "../../api/dock-types";
import type { ChatBotChoice, FromAgent, HarnessChoice, StoredItem, TurnUsage } from "../../design/contract/chat";
import type { DockMessage, DockView } from "../../design/contract/workspace";
import { addChatFile, asChatError, botChoices, contextOf, harnessChoices, sendMessage, usageOf, useAsDefault, type ChatPageApi } from "../chat/client";
import { storedItems } from "../chat/items";
import type { AgentFace } from "../bots/agentsData";

// The Agent Dock's data (Spec 39 section 9.4) over `bots list`, `chat sessions home|list|show|new`, `chat harnesses`
// and the streamed `chat send`: the design's `DockView` without its turn and context line, which the window keeps, and
// with the rows of the session's turns (`items`, UX11-22).

/** The browser key of the chief of staff, which the dock opens on by default. */
export const CHIEF_ID = "father";

/** A message of the dock with the model that wrote it and what it took. */
export type DockRow = DockMessage & { model?: string | null | undefined; usage?: TurnUsage | null | undefined; from_agent?: FromAgent | null | undefined };

/** What one read of the dock gives: the bot and its chats, the harnesses to pick from and the PC's name. */
export interface DockLoad {
  /** Null while the dock is hidden: nothing is read for a panel nobody sees. */
  view: (Pick<DockView, "bot" | "sessions" | "active_session" | "harness_ready"> & { messages: DockRow[]; items?: StoredItem[] | undefined }) | null;
  /** Every agent with its picture: the header, the two ends of a message between agents, and the `@` menu. */
  bots: ChatBotChoice[];
  harnesses: HarnessChoice[];
  server_name: string | null;
}

export const HIDDEN: DockLoad = { view: null, bots: [], harnesses: [], server_name: null };

export interface DockApi {
  view(bot: string, preferred: string | null): Promise<DockLoad>;
  newSession(bot: string): Promise<string>;
  send: ChatPageApi["send"];
  addFile: NonNullable<ChatPageApi["addFile"]>;
  useAsDefault: NonNullable<ChatPageApi["useAsDefault"]>;
}

const byNewest = (a: DockSession, b: DockSession): number => Date.parse(b.updated_at) - Date.parse(a.updated_at);

/** Home first, the other sessions newest first, then History (a Home that was renewed). */
export function inPickerOrder(home: DockSession, sessions: readonly DockSession[]): DockSession[] {
  const rest = sessions.filter((session) => session.id !== home.id).sort(byNewest);
  return [home, ...rest.filter((session) => !session.home_until), ...rest.filter((session) => session.home_until)];
}

export function messageOf(message: { id: string; role: "user" | "assistant"; content: string; created_at: string } & Partial<Pick<DockRow, "harness" | "context" | "model" | "usage" | "from_agent">>): DockRow {
  return {
    id: message.id,
    role: message.role,
    content: message.content,
    created_at: message.created_at,
    harness: message.harness ?? null,
    context: contextOf(message.context),
    model: message.model ?? null,
    usage: usageOf(message.usage),
    from_agent: message.from_agent ?? null,
  };
}

async function view(bot: string, preferred: string | null, faces: Map<string, AgentFace | null>): Promise<DockLoad> {
  const [bots, choices, harnesses, server] = await Promise.all([
    botsList(),
    botChoices(faces).catch(() => [] as ChatBotChoice[]),
    harnessChoices().catch(() => [] as HarnessChoice[]),
    readRemote().then((found) => found.server?.name ?? null, () => null),
  ]);
  const found = bots.items.find((item) => item.id === bot) ?? bots.items.find((item) => item.id === CHIEF_ID);
  const id = found?.id ?? bot;
  const info = { id, name: found?.name ?? id, enabled: found?.enabled ?? true, harness: found?.harness.name ?? null };
  if (!info.enabled) {
    return { view: { bot: info, sessions: [], active_session: null, messages: [], harness_ready: true }, bots: choices, harnesses, server_name: server };
  }
  const [home, listed] = await Promise.all([sessionHome(id), sessionsOfBot(id)]);
  const ordered = inPickerOrder(home.session, listed);
  const active = preferred !== null && ordered.some((session) => session.id === preferred) ? preferred : home.session.id;
  const detail = await sessionDetail(active);
  const own = harnesses.find((harness) => harness.name === detail.session.harness);
  return {
    view: {
      // The harness that answers in this session is the one the notice names and the picker starts on.
      bot: { ...info, harness: detail.session.harness },
      sessions: ordered.map((session) => ({
        id: session.id,
        title: session.title || "Untitled",
        home: session.id === home.session.id,
        home_until: session.home_until,
        updated_at: session.updated_at,
        message_count: session.message_count,
      })),
      active_session: active,
      messages: detail.messages.map(messageOf),
      items: storedItems((detail as { items?: unknown }).items),
      harness_ready: harnesses.length === 0 || own?.ready === true,
    },
    bots: choices,
    harnesses,
    server_name: server,
  };
}

async function guard<T>(call: () => Promise<T>): Promise<T> {
  try {
    return await call();
  } catch (error) {
    throw asChatError(error);
  }
}

export function createDockApi(): DockApi {
  const faces = new Map<string, AgentFace | null>();
  return {
    view: (bot, preferred) => guard(() => view(bot, preferred, faces)),
    newSession: (bot) => guard(async () => (await sessionNew(bot)).id),
    send: sendMessage,
    addFile: (session, name, base64) => guard(() => addChatFile(session, name, base64)),
    useAsDefault: (bot, harness, model) => guard(() => useAsDefault(bot, harness, model)),
  };
}
