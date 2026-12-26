import type { AgentsView } from "../../design/contract/agents";
import type { AlertsList } from "../../design/contract/alerts";
import type { FeedCardChoice, FeedCardId } from "../../design/contract/appPrefs";
import type { ChatEntry, ChatList } from "../../design/contract/chatList";
import type { ScreenState } from "../../design/contract/common";
import type { Computer } from "../../design/contract/computers";
import type { LiveAccount } from "../../design/contract/overview";
import { matchesChat } from "../chats/chats";

// What the Feed decides that is not data (Spec 16 section 18.3): which cards it draws and where, which accounts come first, and
// what the start sheet finds.

/** How many rows a card shows; "See all" has the rest. */
export const CARD_ROWS = 3;

/** The agents and the accounts are read again this often while the Feed is open; the chats as in their own list. */
export const FEED_MS = 30_000;

/** What each part of the Feed read. A part that fails says so in its own card and the others stay. */
export interface FeedData {
  chats: ScreenState<ChatList>;
  agents: ScreenState<AgentsView>;
  alerts: ScreenState<AlertsList>;
  live: ScreenState<LiveAccount[]>;
  computers: ScreenState<Computer[]>;
}

/** A computer that has no such command (an older vth) refuses it: the card that needs it is left out. */
const notServed = (state: ScreenState<unknown>): boolean => state.error?.code === "FORBIDDEN_COMMAND";

/** The cards the person kept, in their order, without those the computer has nothing for. */
export function shownCards(cards: readonly FeedCardChoice[], data: Pick<FeedData, "chats" | "alerts">): FeedCardId[] {
  const states = data.chats.data?.states ?? true;
  const served = (id: FeedCardId) => (id === "waiting" || id === "chats" ? states : id !== "alerts" || !notServed(data.alerts));
  return cards.filter((card) => card.shown && served(card.id)).map((card) => card.id);
}

/** Two columns on a landscape tablet: the first half of the cards on the left, so the order reads down and then across. */
export function splitCards<T>(cards: readonly T[]): [T[], T[]] {
  const half = Math.ceil(cards.length / 2);
  return [cards.slice(0, half), cards.slice(half)];
}

const failed = (state: ScreenState<unknown>): boolean => state.status === "error";

/** The computer answers nothing: one message instead of the same one in every card. */
export const allFailed = ({ chats, agents, alerts, live }: FeedData): boolean => [chats, agents, alerts, live].every(failed);

/** A first day: nothing happened yet, so the Feed says what to do first. */
export function isFirstDay({ chats, agents, alerts, live }: FeedData): boolean {
  const alone = agents.data !== null && agents.data.items.every((agent) => agent.kind === "father");
  return chats.data?.items.length === 0 && alone && (alerts.data?.unread === 0 || notServed(alerts)) && live.data?.length === 0;
}

const TRADES: Record<LiveAccount["status"], number> = { live: 0, ready: 1, halted: 2, needs_auth: 3 };

/** The accounts that trade first: those are the ones a person may have to halt. */
export const liveFirst = (accounts: readonly LiveAccount[]): LiveAccount[] => [...accounts].sort((a, b) => TRADES[a.status] - TRADES[b.status]);

export interface StartUi {
  query: string;
  /** Opened from the search: the field has the focus. */
  typing: boolean;
}

const FOUND = 5;

/** What the start sheet lists: with words, the chats and agents that have them; without, the three newest chats. */
export function foundIn(chats: ChatList | null, agents: AgentsView | null, query: string): { chats: ChatEntry[]; agents: AgentsView["items"] } {
  const items = chats?.items ?? [];
  const needle = query.trim().toLowerCase();
  if (needle === "") {
    return { chats: [...items].sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at)).slice(0, CARD_ROWS), agents: [] };
  }
  return {
    chats: items.filter((chat) => matchesChat(chat, needle)).slice(0, FOUND),
    agents: (agents?.items ?? []).filter((agent) => [agent.name, agent.description].some((text) => text.toLowerCase().includes(needle))).slice(0, FOUND),
  };
}

/** The address of a new chat, with words for its composer: they wait for Send. */
export const newChatWith = (draft?: string): string => (draft ? `/chat?new=1&draft=${encodeURIComponent(draft)}` : "/chat?new=1");
