import type { BotChanges, BotSession, BotView } from "../../design/contract/bots";
import type { ScheduleItem } from "../../design/contract/schedules";

// The agent's page on the PC (UX11-35, design agent-page) as data: what needs the person (`bots needs`), the agent's
// schedules as the Home tab and the Schedules tab list them, the Sessions tab's search, and the draft of the Settings
// tab with what Save sends (`bots edit`, only what changed). Pure: a test checks it.

/** One row of `bots needs`: a failed run, a confirmation the agent waits for, or a request to share a skill. */
export interface NeedRow {
  /** `run:<id>`, `confirm:<id>` or `share:<id>`. */
  id: string;
  kind: "failed" | "confirmation" | "share";
  title: string;
  detail: string;
  at: string;
  session: string | null;
}

export interface NeedsView {
  bot_id: string;
  items: NeedRow[];
  total: number;
  /** How many the person has closed (seen) before. */
  closed: number;
}

export const NEED_WORD: Record<NeedRow["kind"], string> = { failed: "Failed", confirmation: "Confirm", share: "Share" };

/** A schedule of this agent as the Home tab and the Schedules tab list it. */
export interface Automation {
  id: string;
  name: string;
  /** The server's words: "Every weekday at 08:00 (UTC)". */
  when: string;
  next_run_at: string | null;
  enabled: boolean;
  /** The last run is still running. */
  running: boolean;
}

export function automationsOf(items: readonly ScheduleItem[], bot: string): Automation[] {
  return items
    .filter((item) => item.bot_id === bot)
    .map((item) => ({
      id: item.id,
      name: item.name,
      when: item.trigger_text,
      next_run_at: item.next_run_at,
      enabled: item.enabled && item.status === "active",
      running: item.last_run?.status === "running",
    }));
}

/** "in 5 min", "in 3 h", "in 2 days"; "now" when it is due. */
export function formatUntil(iso: string | null | undefined, now: Date): string {
  if (!iso) {
    return "-";
  }
  const minutes = Math.round((new Date(iso).getTime() - now.getTime()) / 60_000);
  if (minutes < 1) {
    return "now";
  }
  if (minutes < 60) {
    return `in ${minutes} min`;
  }
  const hours = Math.round(minutes / 60);
  return hours < 48 ? `in ${hours} h` : `in ${Math.round(hours / 24)} days`;
}

/** The sessions the Sessions tab's search leaves: Home first, then the newest. */
export function sessionsFound(sessions: readonly BotSession[], query: string): BotSession[] {
  const words = query.trim().toLowerCase();
  return [...sessions]
    .filter((session) => words === "" || session.title.toLowerCase().includes(words))
    .sort((a, b) => Number(b.home) - Number(a.home) || b.updated_at.localeCompare(a.updated_at));
}

/** The Settings tab's form: what the person typed and picked, not yet saved. */
export interface Draft {
  name: string;
  description: string;
  /** The harness as the agent stores it: `claude`, `codex`; null: the chat default. */
  harness: string | null;
  model: string | null;
  /** The reasoning effort, or null for the harness's own. */
  effort: string | null;
}

export const draftOf = (bot: BotView["bot"]): Draft => ({
  name: bot.name,
  description: bot.description,
  harness: bot.harness.name,
  model: bot.harness.model,
  effort: bot.harness.reasoning,
});

export function isDirty(bot: BotView["bot"], draft: Draft | null): boolean {
  if (draft === null) {
    return false;
  }
  const saved = draftOf(bot);
  return (
    draft.name.trim() !== saved.name ||
    draft.description.trim() !== saved.description ||
    draft.harness !== saved.harness ||
    draft.model !== saved.model ||
    draft.effort !== saved.effort
  );
}

/** What Save sends to `bots edit`: only what changed. Another harness clears the model and the effort it had. */
export function changesOf(bot: BotView["bot"], draft: Draft): BotChanges {
  const saved = draftOf(bot);
  const name = draft.name.trim();
  const description = draft.description.trim();
  const harness = draft.harness !== saved.harness;
  return {
    general: {
      ...(name !== saved.name ? { name } : {}),
      ...(description !== saved.description ? { description } : {}),
      ...(harness ? { harness: draft.harness } : {}),
      ...(harness || draft.model !== saved.model ? { model: draft.model } : {}),
      ...(harness || draft.effort !== saved.effort ? { reasoning: draft.effort } : {}),
    },
  };
}

/** The bot's name as the form says it: empty is refused, and so is a name another agent has. */
export function draftProblem(draft: Draft, taken: readonly string[]): string | null {
  const name = draft.name.trim();
  if (name === "") {
    return "Give it a name.";
  }
  if (taken.some((other) => other.toLowerCase() === name.toLowerCase())) {
    return "An agent with this name already exists. Pick another name.";
  }
  return name.length > 64 ? "Use at most 64 characters." : null;
}
