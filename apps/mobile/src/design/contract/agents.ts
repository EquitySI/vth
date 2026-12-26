import type { BotListItem } from "./bots";

// The agents as the app lists them: a bot of the computer with a picture and what it is doing.

export const AVATAR_STYLES = 8;
export const AVATAR_TINTS = 6;

/** What an agent's picture is drawn from: one of eight generated marks, seeded, on a tint. */
export interface AvatarArt {
  /** 0 to 7. */
  style: number;
  /** The text the mark is drawn from: the agent's name. */
  seed: string;
  /** 0 to 5 is a tint of the design; null follows the seed. */
  tint: number | null;
}

export type AgentStatus = "idle" | "replying" | "off" | "paused";

export interface AgentRow extends Omit<BotListItem, "latest_session"> {
  status: AgentStatus;
  /** null: the computer sends none (an older vth), so the app draws its own mark from the name. */
  avatar: AvatarArt | null;
  reasoning: string | null;
}

export interface AgentsView {
  items: AgentRow[];
}
