import type { ErrorView } from "../../design/contract/common";
import type { ChatMessageRow, ChatSearchHit, ChatSession, ChatTurn, ChatView, HarnessChoice, PageContextChoice, StoredItem, TurnUsage } from "../../design/contract/chat";
import { IDLE_TURN } from "../../design/contract/chat";
import type { TurnReceipt } from "./format";
import type { SentFile } from "../../design/primitives";
import { withItem, withNotice, type LocalNotice, type NewNotice, type SentWith } from "./items";

// The state of the Chat page that is not data: the search of the session dropdown, the draft and the picked harness
// and model of each chat, the turn this client sends with the rows it streams, and the questions (New chat, Rename,
// Delete, Renew Home). The open
// chat and the attached page are not here: they are in the address. Pure, so the gallery builds a state with it and
// a test checks it. The helpers at the end change a ChatView the way a live event or a send does.

/** The longest message `chat send` takes (Spec 30 section 6.10.9); the counter shows from COUNTER_FROM. */
export const SEND_LIMIT = 65_536;
export const COUNTER_FROM = 60_000;
/** A search needs this many characters and runs this long after the last key (Spec 29 section 5.3). */
export const SEARCH_MIN = 2;
export const SEARCH_DELAY_MS = 300;
export const TITLE_LIMIT = 200;
/** The title a chat has until its first message names it. */
export const NEW_TITLE = "New chat";

export type SearchState =
  | { status: "idle" }
  | { status: "loading"; query: string }
  | { status: "ready"; query: string; hits: ChatSearchHit[] }
  | { status: "error"; query: string; message: string };

/** The turn this client sent: it belongs to one chat, and `text` is what to send again after a failure. */
export interface LocalTurn {
  session: string;
  text: string;
  turn: ChatTurn;
  /** Counted from `start` while the turn streams. */
  seconds: number;
  /** The rows the turn streamed so far: reasoning, tool calls, messages to other agents, notices. */
  items: StoredItem[];
  /** When it was sent. */
  at: string;
  /** The reasoning level asked for; "" is the harness's own. */
  level?: string | undefined;
}

export interface NewChatForm {
  kind: "new";
  /** The bot to talk to, or "" for a plain chat. */
  bot: string;
  /** A plain chat's harness; a bot has its own. */
  harness: string;
  /** Null while `chat harnesses list` is loading. */
  harnesses: HarnessChoice[] | null;
  sending: boolean;
  refusal: string | null;
}

export interface RenameForm {
  kind: "rename";
  id: string;
  title: string;
  /** The title the chat has now: Save stays off until it changes. */
  current: string;
  sending: boolean;
  refusal: string | null;
}

export interface DeleteForm {
  kind: "delete";
  id: string;
  title: string;
  messages: number;
  sending: boolean;
  refusal: string | null;
}

/** Renew Home: ends the agent's Home session and starts a new one; the old one stays in All chats. */
export interface RenewForm {
  kind: "renew";
  bot: string;
  /** The Home session that is renewed: the PC refuses when another window renewed it first. */
  home: string;
  name: string;
  sending: boolean;
  refusal: string | null;
}

export type ChatDialog = NewChatForm | RenameForm | DeleteForm | RenewForm;

export interface ChatUi {
  query: string;
  search: SearchState;
  /** What is typed in each chat, by session id. */
  drafts: Record<string, string>;
  /** The harness and model picked for a chat, as "harness:model", by session id; unset is the session's own. */
  engines: Record<string, string>;
  /** The reasoning level picked for a chat, by session id; unset is the harness's own. A new harness or model forgets it. */
  reasonings: Record<string, string>;
  local: LocalTurn | null;
  /** What the turns this window streamed took, by the reply's id. Nothing stores them. */
  receipts: Record<string, TurnReceipt>;
  /** The rows of the turns this window streamed, by the reply's id: drawn until the PC's read has them. */
  kept: Record<string, StoredItem[]>;
  dialog: ChatDialog | null;
  /** `/clear`: how many messages of a chat are hidden here, by session id; the history is kept. */
  cleared: Record<string, number>;
  /** The rows this window adds to a chat, by session id: a command that ran, a harness that was switched. */
  notices: Record<string, LocalNotice[]>;
  /** The run or dataset picked for the next message of a chat, by session id. */
  refs: Record<string, PageContextChoice>;
  /** Page context switched on for a chat, by session id: off until the person turns it on. */
  pageOn: Record<string, boolean>;
  /** The files that went with the messages this window sent, by session id. */
  sent: Record<string, SentWith[]>;
}

export const initialChatUi: ChatUi = { query: "", search: { status: "idle" }, drafts: {}, engines: {}, reasonings: {}, local: null, receipts: {}, kept: {}, dialog: null, cleared: {}, notices: {}, refs: {}, pageOn: {}, sent: {} };

/** What outlives the page: going to look at the attached page and back keeps what was typed and picked. */
export type ChatMemory = Pick<ChatUi, "drafts" | "engines" | "receipts"> & Partial<Pick<ChatUi, "reasonings" | "refs" | "pageOn" | "sent">>;

export function rememberedUi(memory: ChatMemory | undefined): ChatUi {
  return memory ? { ...initialChatUi, drafts: memory.drafts, engines: memory.engines, reasonings: memory.reasonings ?? {}, receipts: memory.receipts, refs: memory.refs ?? {}, pageOn: memory.pageOn ?? {}, sent: memory.sent ?? {} } : initialChatUi;
}

export type ChatAction =
  | { type: "query"; value: string }
  | { type: "found"; query: string; hits: ChatSearchHit[] }
  | { type: "searchFailed"; query: string; message: string }
  | { type: "draft"; session: string; value: string }
  | { type: "engine"; session: string; value: string }
  | { type: "reasoning"; session: string; value: string }
  | { type: "ref"; session: string; ref: PageContextChoice | null }
  | { type: "pageOn"; session: string; on: boolean }
  | { type: "sending"; session: string; text: string; at?: string | undefined; level?: string | undefined; count?: number | undefined; files?: SentFile[] | undefined }
  | { type: "delta"; text: string }
  | { type: "item"; item: StoredItem }
  | { type: "tick" }
  | { type: "done"; reply: string; usage: TurnUsage | null }
  | { type: "failed"; message: string }
  | { type: "cancelled" }
  | { type: "dismissTurn" }
  | { type: "openNew"; bot: string }
  | { type: "newBot"; bot: string }
  | { type: "newHarness"; harness: string }
  | { type: "harnesses"; harnesses: HarnessChoice[] }
  | { type: "openRename"; id: string; title: string }
  | { type: "renameTitle"; title: string }
  | { type: "openDelete"; id: string; title: string; messages: number }
  | { type: "openRenew"; bot: string; home: string; name: string }
  | { type: "dialogSending" }
  | { type: "dialogRefused"; message: string }
  | { type: "closeDialog" }
  | { type: "clear"; session: string; count: number }
  | { type: "notice"; session: string; notice: NewNotice; count: number };

/** A search is wanted once the query has SEARCH_MIN characters that are not spaces. */
export function searchWanted(query: string): boolean {
  return query.trim().length >= SEARCH_MIN;
}

export type SendProblem = "empty" | "too-long" | null;

export function sendProblem(text: string): SendProblem {
  if (text.trim() === "") {
    return "empty";
  }
  return text.length > SEND_LIMIT ? "too-long" : null;
}

/** The counter shows from 60 000 characters, so a person writing a long message sees the limit coming. */
export function counterShown(text: string): boolean {
  return text.length >= COUNTER_FROM;
}

/** The first ready harness: where a new plain chat starts. */
export function firstReady(harnesses: readonly HarnessChoice[]): string {
  return harnesses.find((harness) => harness.ready)?.name ?? "";
}

export function titleProblem(title: string): string | null {
  const text = title.trim();
  if (text === "") {
    return "Give the chat a title.";
  }
  return text.length > TITLE_LIMIT ? `Use at most ${TITLE_LIMIT} characters.` : null;
}

function inDialog<K extends ChatDialog["kind"]>(ui: ChatUi, kind: K): Extract<ChatDialog, { kind: K }> | null {
  return ui.dialog?.kind === kind ? (ui.dialog as Extract<ChatDialog, { kind: K }>) : null;
}

function localTurn(ui: ChatUi, change: Partial<ChatTurn>): ChatUi {
  return ui.local ? { ...ui, local: { ...ui.local, turn: { ...ui.local.turn, ...change } } } : ui;
}

export function chatReducer(ui: ChatUi, action: ChatAction): ChatUi {
  switch (action.type) {
    case "query":
      return {
        ...ui,
        query: action.value,
        search: searchWanted(action.value) ? { status: "loading", query: action.value.trim() } : { status: "idle" },
      };
    case "found":
      return action.query === ui.query.trim() ? { ...ui, search: { status: "ready", query: action.query, hits: action.hits } } : ui;
    case "searchFailed":
      return action.query === ui.query.trim() ? { ...ui, search: { status: "error", query: action.query, message: action.message } } : ui;
    case "draft":
      return { ...ui, drafts: { ...ui.drafts, [action.session]: action.value } };
    case "clear": {
      const { [action.session]: _hidden, ...notices } = ui.notices;
      void _hidden;
      return { ...ui, notices, cleared: { ...ui.cleared, [action.session]: action.count } };
    }
    case "ref": {
      const { [action.session]: _old, ...rest } = ui.refs;
      void _old;
      // One page goes with a message: a run that is picked takes the place of the open page.
      return action.ref === null
        ? { ...ui, refs: rest }
        : { ...ui, refs: { ...rest, [action.session]: action.ref }, pageOn: { ...ui.pageOn, [action.session]: false } };
    }
    case "pageOn": {
      const { [action.session]: _ref, ...rest } = ui.refs;
      void _ref;
      return { ...ui, refs: action.on ? rest : ui.refs, pageOn: { ...ui.pageOn, [action.session]: action.on } };
    }
    case "notice":
      return { ...ui, notices: { ...ui.notices, [action.session]: withNotice(ui.notices[action.session] ?? [], action.notice, action.count) } };
    case "engine": {
      if (ui.engines[action.session] === action.value) {
        return ui;
      }
      // Another harness or model has its own levels: the level picked for the old one is not carried over.
      const { [action.session]: _gone, ...kept } = ui.reasonings;
      void _gone;
      return { ...ui, engines: { ...ui.engines, [action.session]: action.value }, reasonings: kept };
    }
    case "reasoning":
      return { ...ui, reasonings: { ...ui.reasonings, [action.session]: action.value } };
    case "sending": {
      const { [action.session]: _sent, ...refs } = ui.refs;
      void _sent;
      return {
        ...ui,
        refs,
        sent: action.files && action.files.length > 0 ? { ...ui.sent, [action.session]: [...(ui.sent[action.session] ?? []), { at: action.count ?? 0, text: action.text, files: action.files }] } : ui.sent,
        drafts: { ...ui.drafts, [action.session]: "" },
        local: { session: action.session, text: action.text, turn: { state: "sending", text: "", error: null }, seconds: 0, items: [], at: action.at ?? "", level: action.level ?? "" },
      };
    }
    case "delta":
      return localTurn(ui, { state: "streaming", text: action.text });
    case "item":
      return ui.local && (ui.local.turn.state === "sending" || ui.local.turn.state === "streaming")
        ? { ...ui, local: { ...ui.local, items: withItem(ui.local.items, action.item), turn: { ...ui.local.turn, state: "streaming" } } }
        : ui;
    case "tick":
      return ui.local && (ui.local.turn.state === "sending" || ui.local.turn.state === "streaming")
        ? { ...ui, local: { ...ui.local, seconds: ui.local.seconds + 1 } }
        : ui;
    case "done":
      return ui.local
        ? {
            ...ui,
            local: null,
            receipts: { ...ui.receipts, [action.reply]: { seconds: ui.local.seconds, usage: action.usage, level: ui.local.level } },
            kept: ui.local.items.length > 0 ? { ...ui.kept, [action.reply]: ui.local.items } : ui.kept,
          }
        : ui;
    case "failed":
      return localTurn(ui, { state: "failed", error: action.message });
    case "cancelled":
      return localTurn(ui, { state: "cancelled" });
    case "dismissTurn":
      return { ...ui, local: null };
    case "openNew":
      return { ...ui, dialog: { kind: "new", bot: action.bot, harness: "", harnesses: null, sending: false, refusal: null } };
    case "newBot": {
      const form = inDialog(ui, "new");
      return form ? { ...ui, dialog: { ...form, bot: action.bot, refusal: null } } : ui;
    }
    case "newHarness": {
      const form = inDialog(ui, "new");
      return form ? { ...ui, dialog: { ...form, harness: action.harness, refusal: null } } : ui;
    }
    case "harnesses": {
      const form = inDialog(ui, "new");
      return form ? { ...ui, dialog: { ...form, harnesses: action.harnesses, harness: form.harness === "" ? firstReady(action.harnesses) : form.harness } } : ui;
    }
    case "openRename":
      return { ...ui, dialog: { kind: "rename", id: action.id, title: action.title, current: action.title, sending: false, refusal: null } };
    case "renameTitle": {
      const form = inDialog(ui, "rename");
      return form ? { ...ui, dialog: { ...form, title: action.title, refusal: null } } : ui;
    }
    case "openDelete":
      return { ...ui, dialog: { kind: "delete", id: action.id, title: action.title, messages: action.messages, sending: false, refusal: null } };
    case "openRenew":
      return { ...ui, dialog: { kind: "renew", bot: action.bot, home: action.home, name: action.name, sending: false, refusal: null } };
    case "dialogSending":
      return ui.dialog ? { ...ui, dialog: { ...ui.dialog, sending: true, refusal: null } } : ui;
    case "dialogRefused":
      return ui.dialog ? { ...ui, dialog: { ...ui.dialog, sending: false, refusal: action.message } } : ui;
    case "closeDialog":
      return { ...ui, dialog: null };
  }
}

/** Why a command was refused, for a dialog: the message verbatim; a refused field adds what it says. */
export function refusalText(error: ErrorView): string {
  const first = error.problems[0];
  return first && first.message !== error.message ? `${error.message} ${first.message}` : error.message;
}

// ---- the data, changed by a send or a live event ----

function newestFirst(sessions: ChatSession[]): ChatSession[] {
  return [...sessions].sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at));
}

/** The title the server gives a chat from its first message: whitespace collapsed, at most 60 characters. */
export function titleFrom(text: string): string {
  return text.trim().replace(/\s+/g, " ").slice(0, 60);
}

/** A message arrived in a chat: it is the chat's newest, the open chat gets it in its transcript. */
export function withMessage(view: ChatView, sessionId: string, message: ChatMessageRow): ChatView {
  const known = view.sessions.find((session) => session.id === sessionId);
  if (!known) {
    return view;
  }
  const open = view.active?.session.id === sessionId ? view.active : null;
  if (open?.messages.some((entry) => entry.id === message.id)) {
    return view;
  }
  const next: ChatSession = {
    ...known,
    message_count: known.message_count + 1,
    updated_at: message.created_at,
    title: known.title === NEW_TITLE && known.message_count === 0 && message.role === "user" ? titleFrom(message.content) : known.title,
  };
  return {
    ...view,
    sessions: newestFirst(view.sessions.map((session) => (session.id === sessionId ? next : session))),
    active: open ? { ...open, session: next, messages: [...open.messages, message] } : view.active,
  };
}

/** A row of a turn another client runs: the open chat shows it under its question. */
export function withTurnItem(view: ChatView, sessionId: string, item: StoredItem): ChatView {
  const { active } = view;
  if (active?.session.id !== sessionId) {
    return view;
  }
  const items = active.items ?? [];
  const same = (entry: StoredItem) => entry.id === item.id && entry.message_id === item.message_id;
  return { ...view, active: { ...active, items: items.some(same) ? items.map((entry) => (same(entry) ? item : entry)) : [...items, item] } };
}

/** The turn of a chat changed: only the open chat shows it. */
export function withTurn(view: ChatView, sessionId: string, turn: ChatTurn): ChatView {
  return view.active?.session.id === sessionId ? { ...view, turn } : view;
}

/** A chat was created, renamed or changed: it takes its place in the list. */
export function withSession(view: ChatView, session: ChatSession): ChatView {
  const exists = view.sessions.some((entry) => entry.id === session.id);
  return {
    ...view,
    sessions: newestFirst(exists ? view.sessions.map((entry) => (entry.id === session.id ? session : entry)) : [session, ...view.sessions]),
    active: view.active?.session.id === session.id ? { ...view.active, session } : view.active,
  };
}

export function withoutSession(view: ChatView, id: string): ChatView {
  return {
    ...view,
    sessions: view.sessions.filter((session) => session.id !== id),
    active: view.active?.session.id === id ? null : view.active,
  };
}

/** The turn the open chat shows: the one this client sent for it, else what the PC reports. */
export function turnOf(view: ChatView, local: LocalTurn | null): ChatTurn {
  const id = view.active?.session.id ?? null;
  if (id !== null && local?.session === id) {
    return local.turn;
  }
  return id === null ? IDLE_TURN : view.turn;
}

/** The chat whose turn this client is running, when it is not the open one: the open chat's composer waits. */
export function runningElsewhere(view: ChatView, local: LocalTurn | null): ChatSession | null {
  if (!local || (local.turn.state !== "sending" && local.turn.state !== "streaming") || local.session === view.active?.session.id) {
    return null;
  }
  return view.sessions.find((session) => session.id === local.session) ?? null;
}
