// The skills of an agent (UX-06): one level, a list of rows, each a name, one line and a switch. A template starts with
// its own set on. A skill needs a feature of the app; an agent that cannot reach it has the skill off, with the reason.
// How a skill answers (text, tables, images, links in markdown) is slice A3's; this holds the list, the switches and the
// data each skill reads.

export type SkillId =
  | "query-data"
  | "get-data"
  | "visualize"
  | "rank-alphas"
  | "run-backtest"
  | "explain-run"
  | "read-alerts"
  | "schedule-task";

/** What the app offers that a skill can read or start; an agent reaches some of them. */
export type Feature = "data" | "downloads" | "alphas" | "runs" | "backtests" | "alerts" | "schedules";

/** The kinds of markdown a skill answers with (A3 draws them). */
export type AnswerKind = "text" | "table" | "image" | "link";

export interface SkillDef {
  id: SkillId;
  name: string;
  /** One line. */
  description: string;
  /** An icon name of the primitives' set. */
  icon: string;
  needs: Feature;
  /** The data the skill reads: A3's answers are made from these. */
  reads: string[];
  answers: AnswerKind[];
}

/** Where a skill comes from. The agent's own folder wins over the shared ones, which win over the built-in ones. */
export type SkillSource = "own" | "shared" | "builtin";

/** At most this many skills are shared by all agents. */
export const SHARED_LIMIT = 50;

/** What a skill file holds at most (UX-07 E1): the description in characters and the file in bytes. */
export const SKILL_LIMITS = { description: 300, bytes: 64 * 1024 } as const;

/** One row of the Skills tab. */
export interface AgentSkill {
  /** `own:name`, `shared:name` or `builtin:name`. */
  id: string;
  name: string;
  /** One line. */
  description: string;
  /** An icon name of the primitives' set. */
  icon: string;
  source: SkillSource;
  enabled: boolean;
  /** Why the agent cannot have it on: "Cannot start runs: this agent only reads." Null when it can. */
  blocked: string | null;
  /** A skill of the same name from a higher source wins (own, then shared, then built in): the one that does, or null. */
  overridden: SkillSource | null;
  /** The agent wrote it a moment ago. */
  isNew: boolean;
  /** The SKILL.md as the agent reads it. */
  skillMd: string;
}

/** A shared skill the agent wants to add or delete: it waits for the person's yes. */
export interface PendingShare {
  skill: AgentSkill;
  action: "add" | "delete";
}

export interface AgentSkillsView {
  agent_id: string;
  items: AgentSkill[];
  /** How many shared skills there are in all (the list may hold fewer for an agent that does not see them). */
  shared_total: number;
  pending: PendingShare | null;
}

/** The names of the skills, for the chips of a template card. */
export const SKILL_NAMES: Record<SkillId, string> = {
  "query-data": "Query data",
  "get-data": "Get data",
  visualize: "Visualize",
  "rank-alphas": "Rank alphas",
  "run-backtest": "Run backtest",
  "explain-run": "Explain a run",
  "read-alerts": "Read alerts and jobs",
  "schedule-task": "Schedule a task",
};
