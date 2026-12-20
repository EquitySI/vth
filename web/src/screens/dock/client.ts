import { botsList } from "../../api/bots";
import { sessionDetail, sessionHome, sessionNew, sessionRenew, sessionsOfBot } from "../../api/dock";
import { readRemote } from "../../api/shell";
import type { DockSession } from "../../api/dock-types";
import type { HarnessChoice } from "../../design/contract/chat";
import type { DockMessage, DockView } from "../../design/contract/workspace";
import { sendMessage, asChatError, contextOf, harnessChoices, type ChatPageApi } from "../chat/client";
import { storedItems, type StoredItem } from "../chat/items";

// The Agent Dock's data (Spec 39 section 9.4) over `bots list`, `chat sessions home|list|show|new|renew`, `chat harnesses`
// and the streamed `chat send`: the design's `DockView` without its turn and context line, which the window keeps, and
// with the rows of the session's turns (`items`, UX11-22).

/** The browser key of the chief of staff, which the dock opens on by default. */
export const CHIEF_ID = "father";

/** What one read of the dock gives: the bot and its chats, the harnesses to pick from and the PC's name. */
export interface DockLoad {
  /** Null while the dock is hidden: nothing is read for a panel nobody sees. */
  view: (Pick<DockView, "bot" | "sessions" | "active_session" | "messages" | "harness_ready"> & { items?: StoredItem[] | undefined }) | null;
  harnesses: HarnessChoice[];
  server_name: string | null;
}

export const HIDDEN: DockLoad = { view: null, harnesses: [], server_name: null };

export interface DockApi {
  view(bot: string, preferred: string | null): Promise<DockLoad>;
  newSession(bot: string): Promise<string>;
  renew(bot: string, home: string): Promise<void>;
  send: ChatPageApi["send"];
}

const byNewest = (a: DockSession, b: DockSession): number => Date.parse(b.updated_at) - Date.parse(a.updated_at);

/** Home first, the other sessions newest first, then History (a Home that was renewed). */
export function inPickerOrder(home: DockSession, sessions: readonly DockSession[]): DockSession[] {
  const rest = sessions.filter((session) => session.id !== home.id).sort(byNewest);
  return [home, ...rest.filter((session) => !session.home_until), ...rest.filter((session) => session.home_until)];
}

export function messageOf(message: { id: string; role: "user" | "assistant"; content: string; created_at: string } & Partial<Pick<DockMessage, "harness" | "context">>): DockMessage {
  return {
    id: message.id,
    role: message.role,
    content: message.content,
    created_at: message.created_at,
    harness: message.harness ?? null,
    context: contextOf(message.context),
  };
}

async function view(bot: string, preferred: string | null): Promise<DockLoad> {
  const [bots, harnesses, server] = await Promise.all([
    botsList(),
    harnessChoices().catch(() => [] as HarnessChoice[]),
    readRemote().then((found) => found.server?.name ?? null, () => null),
  ]);
  const found = bots.items.find((item) => item.id === bot) ?? bots.items.find((item) => item.id === CHIEF_ID);
  const id = found?.id ?? bot;
  const info = { id, name: found?.name ?? id, enabled: found?.enabled ?? true, harness: found?.harness.name ?? null };
  if (!info.enabled) {
    return { view: { bot: info, sessions: [], active_session: null, messages: [], harness_ready: true }, harnesses, server_name: server };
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
  return {
    view: (bot, preferred) => guard(() => view(bot, preferred)),
    newSession: (bot) => guard(async () => (await sessionNew(bot)).id),
    renew: (bot, home) => guard(async () => void (await sessionRenew(bot, home))),
    send: sendMessage,
  };
}
