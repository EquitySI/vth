import { SHARED_LIMIT, SKILL_LIMITS, type SkillSource } from "../../design/contract/agentSkills";

// The Skills tab of an agent (UX-08j, design agent-skills) as data: the rows of `bots skills list` (the skills that win,
// and under `hidden` the ones a skill of the same name from a higher source hides, UX-08i), the source chips with their
// counts, the search, the page of the list, the open SKILL.md, the delete question, the share question (a shared skill
// needs the person's yes), and the prompt a person sends the agent to have it write a skill. Pure: a test checks it.

/** A row of `bots skills list` as the PC sends it; the fields after `problem` came later and may be missing. */
export interface SkillListRow {
  name: string;
  description: string;
  bytes: number;
  sha256: string;
  updated_at: string | null;
  valid: boolean;
  problem: string | null;
  source?: string | null;
  builtin?: boolean | null;
  overridden?: string | null;
  /** On for this agent (`bots skills enable|disable`); missing from an older PC: on. */
  enabled?: boolean | null;
  /** Why the agent cannot have it on, word for word; null when it can. */
  blocked_reason?: string | null;
  /** The agent wrote it since the person last looked. */
  new?: boolean | null;
}

export interface SkillsListData {
  bot_id: string;
  items: SkillListRow[];
  hidden?: SkillListRow[] | null;
}

/** One row of the tab. */
export interface SkillRow {
  /** `own:name`, `shared:name` or `builtin:name`. */
  id: string;
  name: string;
  description: string;
  source: SkillSource;
  /** Why the agent cannot read it (a SKILL.md it cannot parse), word for word; null when it can. */
  problem: string | null;
  /** The source whose skill of the same name wins, or null when this one is used. */
  overridden: SkillSource | null;
  enabled: boolean;
  /** Why the agent cannot have it on, word for word; null when it can. */
  blocked: string | null;
  isNew: boolean;
}

/** A shared skill the agent asked to add or delete (`bots shared-skills pending --bot`): it waits for the person's yes. */
export interface ShareRequest {
  id: string;
  bot_id: string;
  skill: string;
  action: "add" | "delete";
  description?: string | null;
  requested_at: string;
}

const SOURCES: readonly SkillSource[] = ["own", "shared", "builtin"];
const sourceOf = (row: SkillListRow): SkillSource => SOURCES.find((source) => source === row.source) ?? (row.builtin ? "builtin" : "own");
const winnerOf = (value: string | null | undefined): SkillSource | null => SOURCES.find((source) => source === value) ?? null;

/** The rows of the tab: the skills in use, then the hidden ones, each marked by what hides it. */
export function skillRows(data: SkillsListData): SkillRow[] {
  const row = (item: SkillListRow, hidden: boolean): SkillRow => {
    const source = sourceOf(item);
    return {
      id: `${source}:${item.name}`,
      name: item.name,
      description: item.description,
      source,
      problem: item.valid ? null : (item.problem ?? "The SKILL.md cannot be read."),
      overridden: hidden ? (winnerOf(item.overridden) ?? "own") : null,
      enabled: item.enabled ?? true,
      blocked: item.blocked_reason ?? null,
      isNew: item.new === true,
    };
  };
  return [...data.items.map((item) => row(item, false)), ...(data.hidden ?? []).map((item) => row(item, true))];
}

export type SkillFilter = "all" | SkillSource;
export const SKILL_FILTERS: readonly SkillFilter[] = ["all", "own", "shared", "builtin"];

/** How many rows the list draws, and how many more "Show more" adds. */
export const SKILLS_PAGE = 40;

export const SOURCE_WORD: Record<SkillSource, string> = { own: "Own", shared: "Shared", builtin: "Built in" };
export const FILTER_WORD: Record<SkillFilter, string> = { all: "All", ...SOURCE_WORD };

/** The one line that says which skill wins when two have the same name. */
export const PRECEDENCE_LINE = "When two skills have the same name, the agent's own wins over a shared one, and a shared one over a built-in one.";

/** A question the tab asks before it writes: delete an own or a shared skill, or share an own one with all agents. */
export interface SkillQuestion {
  kind: "delete" | "share";
  id: string;
}

export interface SkillsUi {
  query: string;
  source: SkillFilter;
  shown: number;
  /** The id of the skill whose SKILL.md is open. */
  file: string | null;
  question: SkillQuestion | null;
  /** The name typed in the Install box. */
  name: string;
  copied: boolean;
  /** A write is on its way: the question's buttons wait. */
  sending: boolean;
  /** What the PC refused, word for word. */
  refusal: string | null;
  /** What was just done: "my-skill is shared with all agents". */
  done: string | null;
}

export const initialSkillsUi: SkillsUi = { query: "", source: "all", shown: SKILLS_PAGE, file: null, question: null, name: "", copied: false, sending: false, refusal: null, done: null };

export type SkillsAction =
  | { type: "query"; value: string }
  | { type: "source"; value: SkillFilter }
  | { type: "more" }
  | { type: "file"; id: string | null }
  | { type: "ask"; question: SkillQuestion | null }
  | { type: "name"; value: string }
  | { type: "copied" }
  | { type: "sending" }
  | { type: "refused"; message: string }
  | { type: "done"; text: string };

export function skillsReducer(ui: SkillsUi, action: SkillsAction): SkillsUi {
  switch (action.type) {
    case "query":
      return { ...ui, query: action.value, shown: SKILLS_PAGE };
    case "source":
      return { ...ui, source: action.value, shown: SKILLS_PAGE };
    case "more":
      return { ...ui, shown: ui.shown + SKILLS_PAGE };
    case "file":
      return { ...ui, file: action.id };
    case "ask":
      return { ...ui, question: action.question, sending: false, refusal: null };
    case "name":
      return { ...ui, name: action.value, copied: false };
    case "copied":
      return { ...ui, copied: true };
    case "sending":
      return { ...ui, sending: true, refusal: null };
    case "refused":
      return { ...ui, sending: false, refusal: action.message };
    case "done":
      return { ...ui, sending: false, question: null, refusal: null, done: action.text };
  }
}

const ORDER: Record<SkillSource, number> = { own: 0, shared: 1, builtin: 2 };

/** The rows the source chip and the search leave: own first, then shared, then built in, each in the list's order. */
export function visibleSkills(rows: readonly SkillRow[], ui: Pick<SkillsUi, "query" | "source">): SkillRow[] {
  const words = ui.query.trim().toLowerCase();
  return rows
    .filter((row) => (ui.source === "all" || row.source === ui.source) && (words === "" || `${row.name} ${row.description}`.toLowerCase().includes(words)))
    .map((row, at) => ({ row, at }))
    .sort((a, b) => ORDER[a.row.source] - ORDER[b.row.source] || a.at - b.at)
    .map((entry) => entry.row);
}

export interface SkillCounts {
  all: number;
  own: number;
  shared: number;
  builtin: number;
  /** How many the agent uses: readable and not hidden by another. */
  used: number;
  /** How many of the ones it can use are switched on, readable and not blocked. */
  on: number;
  /** The ones it can use: not hidden by another. */
  usable: number;
}

export function skillCounts(rows: readonly SkillRow[]): SkillCounts {
  return {
    all: rows.length,
    own: rows.filter((row) => row.source === "own").length,
    shared: rows.filter((row) => row.source === "shared").length,
    builtin: rows.filter((row) => row.source === "builtin").length,
    used: rows.filter((row) => row.problem === null && row.overridden === null).length,
    on: rows.filter((row) => row.overridden === null && row.enabled && row.blocked === null && row.problem === null).length,
    usable: rows.filter((row) => row.overridden === null).length,
  };
}

/** The line under the heading: how many are on, and how many of the shared limit are taken. */
export function countsLine(counts: SkillCounts, sharedTotal: number | null): string {
  const on = `${counts.on} of ${counts.usable} ${counts.usable === 1 ? "skill" : "skills"} on.`;
  return sharedTotal === null ? on : `${on} Shared ${sharedTotal} of ${SHARED_LIMIT}.`;
}

/** A name a skill folder can have: lower case words with hyphens. */
export const NAME_PATTERN = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;

export function nameProblem(name: string): string | null {
  if (name.trim() === "") {
    return "Give the skill a name.";
  }
  return NAME_PATTERN.test(name.trim()) ? null : "Use lower case letters, digits and hyphens: weekly-fee-check.";
}

/** What a person sends the agent to have it write a skill: the name, the limits and the shape of the file. */
export function installPrompt(name: string): string {
  const slug = name.trim() === "" ? "[name]" : name.trim();
  return [
    `Install a skill named ${slug} with this SKILL.md:`,
    "",
    "---",
    `name: ${slug}`,
    `description: [one line, at most ${SKILL_LIMITS.description} characters]`,
    "---",
    "[what the skill does, step by step, in plain words]",
  ].join("\n");
}

/** What may be done to a row: an own or shared skill that is used can be deleted, an own one can be shared. A built-in
 * skill is the app's, and a hidden one is changed where it wins. */
export function rowActions(row: SkillRow): { delete: boolean; share: boolean } {
  const used = row.overridden === null;
  // A shared skill hidden by the agent's own copy can still be deleted for all agents (after the question).
  return { delete: row.source === "shared" || (used && row.source !== "builtin"), share: used && row.source === "own" && row.problem === null };
}
