import type { ChatView } from "../../design/contract/chat";
import type { DockMessage, DockView } from "../../design/contract/workspace";

// The chat side panel of the tablet (Spec 39 section 9.3): the transcript of one bot's chat as a pure reducer, the
// bot it opens with, and the views it shows on. The app's panel sends no page, so a message has no context.

/** The width from which the panel shows is the shell's (1 100 pt); this says on which views. */
export function dockAllowed(pathname: string): boolean {
  return pathname !== "/chat" && !pathname.startsWith("/chat/");
}

export type DockAction =
  | { type: "send"; text: string; at: string; id: string }
  | { type: "stream"; text: string }
  /** `content` is the reply as the PC has it; without it the text that streamed is kept. */
  | { type: "done"; at: string; id: string; content?: string }
  | { type: "failed"; message: string }
  | { type: "cancelled" }
  | { type: "session"; id: string };

export function dockReducer(view: DockView, action: DockAction): DockView {
  switch (action.type) {
    case "send": {
      const message: DockMessage = { id: action.id, role: "user", content: action.text, created_at: action.at, harness: view.bot.harness, context: null };
      return { ...view, messages: [...view.messages, message], turn: { state: "streaming", text: "", error: null } };
    }
    case "stream":
      return view.turn ? { ...view, turn: { ...view.turn, text: action.text } } : view;
    case "done": {
      if (!view.turn) {
        return view;
      }
      const message: DockMessage = { id: action.id, role: "assistant", content: action.content ?? view.turn.text, created_at: action.at, harness: view.bot.harness, context: null };
      return { ...view, messages: [...view.messages, message], turn: null };
    }
    case "failed":
      return view.turn ? { ...view, turn: { state: "failed", text: view.turn.text, error: action.message } } : view;
    case "cancelled":
      return { ...view, turn: null };
    case "session":
      return { ...view, active_session: action.id };
  }
}

/** The bot the panel opens with: the first one that is on. The list is in display order, so it is the chief of staff. */
export function dockBotOf(view: ChatView): ChatView["bots"][number] | null {
  return view.bots.find((bot) => bot.enabled) ?? null;
}

/** The chat the panel opens: the bot's newest. */
export function latestOf(view: ChatView, bot: string): string | null {
  const own = view.sessions.filter((session) => session.bot_id === bot).sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at));
  return own[0]?.id ?? null;
}

/** The panel's data from the chat view of the bot's open chat. */
export function dockViewOf(view: ChatView, bot: ChatView["bots"][number], engine: string | null): DockView {
  const sessions = view.sessions.filter((session) => session.bot_id === bot.id);
  return {
    bot: { id: bot.id, name: bot.name, enabled: bot.enabled, harness: engine },
    sessions: sessions.map((session) => ({ id: session.id, title: session.title, home: session.home, home_until: null, updated_at: session.updated_at, message_count: session.message_count })),
    active_session: view.active?.session.id ?? null,
    messages: (view.active?.messages ?? []).map((message) => ({
      id: message.id,
      role: message.role,
      content: message.content,
      created_at: message.created_at,
      harness: message.harness,
      context: null,
    })),
    turn: null,
    context_line: { on: false, url: null, sent_to: null },
    harness_ready: view.harness_ready,
  };
}
