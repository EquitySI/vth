import type { BotView, ProfileFileName, SkillRow } from "../../design/contract/bots";
import { MEMORY_LIMIT_BYTES } from "../../design/contract/bots";
import { formatCount } from "../shared/format";

// How a bot's page reads: sizes in bytes, where a skill comes from, how full the memory is, who runs the bot.

const NBSP = " ";
const DOT = " · ";

/** The most each profile file may hold, in bytes (Spec 39 sections 2.1, 2.3 and 2.5). */
export const FILE_LIMITS: Record<ProfileFileName, number> = { "AGENTS.md": 65_536, "SOUL.md": 16_384, "MEMORY.md": 65_536 };

/** The bytes of a text in UTF-8: what the limits count. */
export function utf8Length(text: string): number {
  let bytes = 0;
  for (const char of text) {
    const code = char.codePointAt(0) ?? 0;
    bytes += code < 0x80 ? 1 : code < 0x800 ? 2 : code < 0x10000 ? 3 : 4;
  }
  return bytes;
}

/** `264 of 16,384 bytes`: how much of a file's limit its text uses. */
export function limitText(bytes: number, limit: number): string {
  return `${formatCount(bytes)}${NBSP}of${NBSP}${formatCount(limit)}${NBSP}bytes`;
}

/** 1,840 bytes; 61.4 KiB; 1.2 MiB. A number and its unit never break apart. */
export function bytesText(bytes: number | null): string {
  if (bytes === null) {
    return "-";
  }
  if (bytes < 10_000) {
    return `${formatCount(bytes)}${NBSP}${bytes === 1 ? "byte" : "bytes"}`;
  }
  if (bytes < 1_048_576) {
    return `${(bytes / 1024).toFixed(1)}${NBSP}KiB`;
  }
  if (bytes < 1_073_741_824) {
    return `${(bytes / 1_048_576).toFixed(1)}${NBSP}MiB`;
  }
  return `${(bytes / 1_073_741_824).toFixed(1)}${NBSP}GiB`;
}

export const SOURCE_LABEL: Record<SkillRow["source"], string> = { own: "Own", shared: "Shared", builtin: "Built in" };

/** Own skills first (a bot's own replace the others of the same name), then shared, then built in; by name inside. */
export function sortedSkills(skills: readonly SkillRow[]): SkillRow[] {
  const rank: Record<SkillRow["source"], number> = { own: 0, shared: 1, builtin: 2 };
  return [...skills].sort((a, b) => rank[a.source] - rank[b.source] || a.name.localeCompare(b.name));
}

export interface MemoryUsage {
  /** 0 to 1; a memory over its limit fills the bar. */
  value: number;
  tone: "accent" | "warning" | "danger";
  text: string;
}

/** How full the memory is: warning from 80 % of the limit, danger over it (Spec 31 section 2.8). */
export function memoryUsage(bytes: number, limit: number = MEMORY_LIMIT_BYTES): MemoryUsage {
  const share = bytes / limit;
  const percent = Math.round(share * 100);
  return {
    value: Math.min(1, share),
    tone: share > 1 ? "danger" : share >= 0.8 ? "warning" : "accent",
    text: `${bytesText(bytes)} of ${bytesText(limit)} (${percent}${NBSP}%)`,
  };
}

/** `claude · sonnet · reasoning high`; the chat default when the bot has no harness of its own. */
export function harnessLine(harness: BotView["bot"]["harness"], nameOf?: (harness: string) => string): string {
  if (harness.name === null) {
    return "Chat default";
  }
  return [nameOf?.(harness.name) ?? harness.name, harness.model, harness.reasoning ? `reasoning ${harness.reasoning}` : null].filter((part) => part !== null).join(DOT);
}

/** Where an agent sits: its department with the role it has there. */
export function placeOf(bot: BotView["bot"]): string {
  return bot.kind === "father" ? "Chief of staff" : bot.department_name ? `${bot.department_name}${bot.is_head ? " (head)" : ""}` : "No department";
}

/** The second line of an agent's page: its role, who it works for and the owner. `lead` is not there until the team is
 * read; an agent that no template made has no role, so its place in the team stands for it. */
export function subtitleOf(bot: BotView["bot"], team: { role: string; lead: string | null } | null): string {
  if (team === null) {
    return placeOf(bot);
  }
  return [team.role || placeOf(bot), team.lead === null ? "Leads the team" : `Works for ${team.lead}`, "Owner: You"].join(DOT);
}
