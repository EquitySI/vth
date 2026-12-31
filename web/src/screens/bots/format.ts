import type { BotHarness, BotListItem } from "../../design/contract/bots";
import { formatAgo } from "../shared/format";

// How a bot reads in a list: who answers in chat, whether it is on, when it last talked.

const DOT = " · ";

/** `claude · sonnet`, `codex`, or the chat default when the bot has no harness of its own. */
export function harnessText(harness: BotHarness): string {
  if (harness.name === null) {
    return "Chat default";
  }
  return harness.model ? `${harness.name}${DOT}${harness.model}` : harness.name;
}

export interface BotStatus {
  label: "Idle" | "Off";
  tone: "default" | "muted";
}

/** On or off. No command says whether a turn runs (Spec 16 section 13.4), so nothing here does. */
export function botStatus(bot: Pick<BotListItem, "enabled">): BotStatus {
  return bot.enabled ? { label: "Idle", tone: "default" } : { label: "Off", tone: "muted" };
}

export function lastSessionText(bot: Pick<BotListItem, "latest_session">, now: Date): string {
  const session = bot.latest_session;
  return session ? `Last conversation: ${session.title}, ${formatAgo(session.updated_at, now).replace(/(\d) (min|h|days)/, "$1\u00A0$2")}` : "No conversation yet";
}

/** `Sonnet 5.5`, `gpt-5-codex`: the model it answers with, the harness's name when it has none, or the chat default. */
export const modelText = (agent: { harness: BotHarness; model_name: string | null }, nameOf?: (harness: string) => string): string =>
  agent.harness.name === null ? "Chat default" : (agent.model_name ?? nameOf?.(agent.harness.name) ?? agent.harness.name);
