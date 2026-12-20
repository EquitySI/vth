import type { ChatSession } from "../../design/contract/chat";

// The tabs of the chat page: the sessions of the agent that is open (or of the plain chats), Home first and pinned,
// then the newest. The chat that is open is always one of them; the rest are in the list "All chats".

export const TAB_LIMIT = 6;

export interface ChatTab {
  id: string;
  title: string;
  pinned: boolean;
}

export function tabsOf(sessions: readonly ChatSession[], open: ChatSession, limit: number = TAB_LIMIT): ChatTab[] {
  const mine = sessions.filter((session) => session.bot_id === open.bot_id);
  const home = mine.filter((session) => session.home);
  const rest = mine.filter((session) => !session.home).sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at));
  const chosen = [...home, ...rest].slice(0, Math.max(limit, home.length));
  const shown = chosen.some((session) => session.id === open.id) ? chosen : [...chosen.slice(0, Math.max(0, chosen.length - 1)), open];
  return shown.map((session) => ({ id: session.id, title: session.home ? "Home" : session.title, pinned: session.home }));
}
