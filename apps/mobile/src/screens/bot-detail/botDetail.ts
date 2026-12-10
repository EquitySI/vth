import type { BotSession } from "../../design/contract/bots";

// What a bot's page keeps besides its data: how many rows each list shows. Pure, so a test checks it.

/** The rows shown first, and added by each "Show more" (Spec 16 section 17.4). */
export const PAGE = 50;

export type Listing = "sessions" | "memory";

export interface BotDetailUi {
  limits: Record<Listing, number>;
}

export const initialBotDetailUi: BotDetailUi = { limits: { sessions: PAGE, memory: PAGE } };

export function botDetailReducer(ui: BotDetailUi, action: { type: "more"; listing: Listing }): BotDetailUi {
  return { limits: { ...ui.limits, [action.listing]: ui.limits[action.listing] + PAGE } };
}

/** The sessions the page shows, Home first (it is always kept), then the newest. */
export function sessionsOf(sessions: readonly BotSession[]): BotSession[] {
  return [...sessions].sort((a, b) => Number(b.home) - Number(a.home) || Date.parse(b.updated_at) - Date.parse(a.updated_at));
}
