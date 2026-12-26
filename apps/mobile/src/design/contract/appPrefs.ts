// What a person changes in the phone and tablet app, and only on the device in their hand: the order of the places, how the
// app looks, what the Feed shows and what a new chat starts with. No server call: the app keeps them in the device's own
// key-value store (`src/prefs/store.ts`). A new preference gets a default here, so what is stored without it stays valid.

/** `auto` follows the system. */
export type ThemePref = "auto" | "light" | "dark";
export const THEMES: readonly ThemePref[] = ["auto", "light", "dark"];

/** The places of the app. Plugins and the PC's own pages are never one of them. */
export type PlaceId = "feed" | "agents" | "chats" | "live" | "activity" | "schedules" | "usage" | "settings";

/** The order a new device has: the first four are in the bar. Live is one of them because Halt is a safety action. */
export const DEFAULT_TABS: readonly PlaceId[] = ["feed", "agents", "chats", "live", "activity", "schedules", "usage", "settings"];

/** How many places the bar shows; the others are under More. */
export const BAR_PLACES = 4;

/** Always the first place: it cannot be moved, and no place can be moved above it. */
export const FIRST_PLACE: PlaceId = "feed";

/** The colour of links, focus and marks (`accents` in tokens.ts has the values). */
export type AccentId = "blue" | "violet" | "teal" | "pink" | "graphite";
export const ACCENTS: readonly AccentId[] = ["blue", "violet", "teal", "pink", "graphite"];

export type TextSizeId = "small" | "standard" | "large" | "largest";
export const TEXT_SIZES: readonly TextSizeId[] = ["small", "standard", "large", "largest"];

/** How close the rows of a list are; a row is never under 44 pt. */
export type DensityId = "compact" | "standard" | "roomy";
export const DENSITIES: readonly DensityId[] = ["compact", "standard", "roomy"];

/** The cards of the Feed. */
export type FeedCardId = "waiting" | "alerts" | "live" | "agents" | "chats" | "computers";

export interface FeedCardChoice {
  id: FeedCardId;
  /** False: the card is left out of the Feed. Its place in the order is kept. */
  shown: boolean;
}

export const DEFAULT_FEED_CARDS: readonly FeedCardChoice[] = [
  { id: "waiting", shown: true },
  { id: "alerts", shown: true },
  { id: "live", shown: true },
  { id: "agents", shown: true },
  { id: "chats", shown: true },
  { id: "computers", shown: true },
];

/** What a new chat starts with. null leaves the choice to the computer: its chief agent, the agent's own harness and
 * model. `harness` and `model` are ids of `chat harnesses list` and `chat models`. */
export interface NewChatDefaults {
  agent: string | null;
  harness: string | null;
  model: string | null;
}

/** What opening an agent shows first. */
export type AgentViewId = "chats" | "settings";
export const AGENT_VIEWS: readonly AgentViewId[] = ["chats", "settings"];

export interface AppPrefs {
  /** Every place once, the first one always `FIRST_PLACE`. */
  tabs: readonly PlaceId[];
  theme: ThemePref;
  accent: AccentId;
  textSize: TextSizeId;
  density: DensityId;
  /** Every card once, in the order they are drawn. */
  feedCards: readonly FeedCardChoice[];
  newChat: NewChatDefaults;
  agentView: AgentViewId;
}

export const DEFAULT_PREFS: AppPrefs = {
  tabs: DEFAULT_TABS,
  theme: "auto",
  accent: "blue",
  textSize: "standard",
  density: "standard",
  feedCards: DEFAULT_FEED_CARDS,
  newChat: { agent: null, harness: null, model: null },
  agentView: "chats",
};

/** What a screen gets: the preferences, a change of some, and a reset of the named ones (all of them with no name). */
export interface AppPrefsState {
  prefs: AppPrefs;
  change: (part: Partial<AppPrefs>) => void;
  reset: (...names: (keyof AppPrefs)[]) => void;
}

const isOneOf = <T extends string>(all: readonly T[], value: unknown): value is T => all.some((item) => item === value);

/** Every place once with Feed first: what is not known is dropped, and a place the stored order does not name yet (a newer
 * app) comes after the others. */
export function orderedTabs(value: unknown): PlaceId[] {
  const asked = Array.isArray(value) ? value.filter((id) => isOneOf(DEFAULT_TABS, id)) : [];
  return [...new Set<PlaceId>([FIRST_PLACE, ...asked, ...DEFAULT_TABS])];
}

function orderedCards(value: unknown): FeedCardChoice[] {
  const known = DEFAULT_FEED_CARDS.map((card) => card.id);
  const asked = (Array.isArray(value) ? (value as (Partial<FeedCardChoice> | null)[]) : []).flatMap((card) =>
    isOneOf(known, card?.id) ? [{ id: card.id, shown: card.shown !== false }] : [],
  );
  const cards = new Map<FeedCardId, FeedCardChoice>();
  for (const card of [...asked, ...DEFAULT_FEED_CARDS]) {
    if (!cards.has(card.id)) {
      cards.set(card.id, card);
    }
  }
  return [...cards.values()];
}

const textOrNull = (value: unknown): string | null => (typeof value === "string" && value !== "" ? value : null);

/** The preferences from what the device kept: whatever is missing or not known is the default, so an older or a damaged
 * entry never breaks the app. */
export function restoredPrefs(raw: unknown): AppPrefs {
  const kept = (typeof raw === "object" && raw !== null ? raw : {}) as Partial<Record<keyof AppPrefs, unknown>>;
  const chat = (typeof kept.newChat === "object" && kept.newChat !== null ? kept.newChat : {}) as Partial<Record<keyof NewChatDefaults, unknown>>;
  return {
    tabs: orderedTabs(kept.tabs),
    theme: isOneOf(THEMES, kept.theme) ? kept.theme : DEFAULT_PREFS.theme,
    accent: isOneOf(ACCENTS, kept.accent) ? kept.accent : DEFAULT_PREFS.accent,
    textSize: isOneOf(TEXT_SIZES, kept.textSize) ? kept.textSize : DEFAULT_PREFS.textSize,
    density: isOneOf(DENSITIES, kept.density) ? kept.density : DEFAULT_PREFS.density,
    feedCards: orderedCards(kept.feedCards),
    newChat: { agent: textOrNull(chat.agent), harness: textOrNull(chat.harness), model: textOrNull(chat.model) },
    agentView: isOneOf(AGENT_VIEWS, kept.agentView) ? kept.agentView : DEFAULT_PREFS.agentView,
  };
}
