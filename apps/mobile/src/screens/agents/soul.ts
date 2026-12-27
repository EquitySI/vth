import type { BotSoul } from "../../api/types";
import { failureOf, type Tap } from "../shared/tap";
import type { AgentsClient } from "./client";

// Saving a soul. It is written over the version that was read, so what somebody else wrote on the computer in between is
// never lost without a choice: the computer refuses, and the person reloads or overwrites.

/** The most a soul holds, in bytes. */
export const SOUL_LIMIT = 16_384;

export type SoulSaved =
  | { is: "saved"; soul: BotSoul }
  /** Another version is on the computer: nothing was written. */
  | { is: "changed" }
  | { is: "failed"; text: string };

type SoulCalls = Pick<AgentsClient, "soul" | "saveSoul">;

/** null: a save is on its way already, so nothing was sent. */
export async function saveSoul(tap: Tap, client: SoulCalls, agent: string, text: string, read: string): Promise<SoulSaved | null> {
  const outcome = await tap("soul", (id) => client.saveSoul(agent, text, read, id));
  if (outcome === null) {
    return null;
  }
  if (outcome.is === "done") {
    return { is: "saved", soul: outcome.value };
  }
  if (outcome.is === "refused") {
    return outcome.code === "BOT_CONFLICT" ? { is: "changed" } : { is: "failed", text: outcome.text };
  }
  // The answer was lost: the computer has the new text, still the old one, or somebody else's.
  try {
    const now = await client.soul(agent);
    return now.text === text ? { is: "saved", soul: now } : now.sha256 === read ? { is: "failed", text: outcome.text } : { is: "changed" };
  } catch {
    return { is: "failed", text: outcome.text };
  }
}

/** Writes over the version that is there now; one that changes while this goes out asks again. */
export async function overwriteSoul(tap: Tap, client: SoulCalls, agent: string, text: string): Promise<SoulSaved | null> {
  let now: BotSoul;
  try {
    now = await client.soul(agent);
  } catch (error) {
    return { is: "failed", text: failureOf(error).text };
  }
  return saveSoul(tap, client, agent, text, now.sha256);
}
