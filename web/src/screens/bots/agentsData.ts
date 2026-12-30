import type { BotInfo, Department } from "../../api/bots-types";
import type { DockSession } from "../../api/dock-types";
import type { AgentRow, AgentStatus, AvatarArt } from "../../design/contract/agents";
import type { Feature, SkillId } from "../../design/contract/agentSkills";
import { SKILL_NAMES } from "../../design/contract/agentSkills";
import type { AgentTemplate } from "../../design/contract/agentTemplates";
import type { DepartmentRow } from "../../design/contract/bots";
import type { HarnessId } from "../../design/contract/chatStream";
import { artTint } from "../../design/primitives";

// The Agents list as data (UX11-34) over what the PC answers: `bots list` (with `replying`, `paused`, `last_spoke_at`),
// `departments list`, `chat sessions list`, `bots avatar` for each agent and `bots templates list` (with `role`,
// `department`, `harness`, `model`, `head`, `reach`, `avatar`, `available`, `reason`). Pure: a test checks it.

/** `bots templates list` as the PC sends it (UX11-13); the fields after `skills` may be missing on an older PC. */
export interface TemplateRow {
  id: string;
  version: number;
  name: string;
  description: string;
  skills: string[];
  role?: string | null;
  department?: string | null;
  harness?: string | null;
  model?: string | null;
  head?: boolean | null;
  reach?: string[] | null;
  avatar?: { style: number; tint: number | null } | null;
  available?: boolean | null;
  reason?: string | null;
}

/** `bots avatar AGENT [--read]` (`vt.bots.avatar.v1`). */
export interface AvatarRead {
  bot_id: string;
  style: number;
  tint: number | null;
  /** A colour of one's own, `#rrggbb`; an older PC does not send it. */
  custom?: string | null;
  picture: { mime: string; bytes: number; sha256: string; path: string; base64?: string } | null;
}

/** An agent's mark as the screens draw it: the art of the mark, and the picture as a data address when it has one. */
export interface AgentFace {
  style: number;
  tint: number | null;
  custom?: string | null | undefined;
  /** `data:image/png;base64,...`, or null for the generated mark. */
  src: string | null;
}

/** A row of the list: the design's agent with the picture the PC keeps. */
export interface AgentItem extends AgentRow {
  /** The picture as a data address, or null: the mark of `avatar` is drawn. */
  picture: string | null;
  /** When it last answered, or null. */
  last_spoke_at: string | null;
}

export interface AgentsData {
  items: AgentItem[];
  departments: DepartmentRow[];
}

/** Off, then replying, then paused, else idle: what one word says of an agent. */
export function statusOf(bot: Pick<BotInfo, "enabled" | "replying" | "paused">): AgentStatus {
  if (!bot.enabled) {
    return "off";
  }
  if (bot.replying) {
    return "replying";
  }
  return bot.paused ? "paused" : "idle";
}

const OWN_COLOUR = /^#[0-9a-f]{6}$/i;

/** The art of a mark the PC keeps: the seed is the name, as the design draws it. A colour that is not `#rrggbb` is none. */
export const artOf = (name: string, face: Pick<AgentFace, "style" | "tint" | "custom"> | null): AvatarArt => ({
  style: face?.style ?? 0,
  seed: name,
  tint: face?.tint ?? null,
  custom: face?.custom && OWN_COLOUR.test(face.custom) ? face.custom : null,
  picture: null,
});

/** The tint `bots avatar` writes for a mark, when the PC has the mark `was`. No option of the command takes a tint or a
 * colour away, so "Follow the name" over one of them writes the tint the name gives; over none it writes none. */
export const writtenTint = (art: AvatarArt, was: Pick<AgentFace, "tint" | "custom"> | null): number | null =>
  art.tint ?? (art.custom === null && was !== null && (was.tint !== null || Boolean(was.custom)) ? artTint(art) : null);

export const pictureSrc = (read: AvatarRead): string | null => (read.picture?.base64 ? `data:${read.picture.mime};base64,${read.picture.base64}` : null);

/** "investment" as a card says it: "Investment". */
export const departmentWord = (id: string): string => (id === "" ? "" : `${id.charAt(0).toUpperCase()}${id.slice(1).replace(/-/g, " ")}`);

const HARNESS_IDS: readonly HarnessId[] = ["claude", "codex", "antigravity", "pi"];

/** The harness of a template as the cards draw it; one the cards do not know is drawn as claude's mark is not: null. */
export const harnessIdOf = (name: string | null | undefined): HarnessId | null => HARNESS_IDS.find((id) => id === name) ?? null;

/** A template as the design's card takes it. A role with no harness the cards know is kept, marked not available. */
export function templateOf(row: TemplateRow): AgentTemplate {
  const harness = harnessIdOf(row.harness);
  const known = harness !== null;
  return {
    id: row.id,
    name: row.role || row.name,
    job: row.description,
    harness: harness ?? "claude",
    model: row.model ?? "",
    skills: row.skills as SkillId[],
    department: departmentWord(row.department ?? ""),
    head: row.head ?? false,
    reach: (row.reach ?? []) as Feature[],
    avatar: artOf(row.role || row.name, row.avatar ?? null),
    available: known && row.available !== false,
    reason: row.available === false ? (row.reason ?? "Not available yet.") : known ? null : "Its harness is not one this app can start yet.",
  };
}

/** The names of a template's skills for the chips of its card. */
export const skillWords = (skills: readonly string[]): string[] => skills.map((skill) => SKILL_NAMES[skill as SkillId] ?? skill);

function sessionsByBot(sessions: readonly DockSession[]): Map<string, DockSession[]> {
  const byBot = new Map<string, DockSession[]>();
  for (const session of sessions) {
    if (session.bot_id !== null) {
      byBot.set(session.bot_id, [...(byBot.get(session.bot_id) ?? []), session]);
    }
  }
  return byBot;
}

export interface AgentsInput {
  bots: readonly BotInfo[];
  departments: readonly Department[];
  /** Every session, newest first. */
  sessions: readonly DockSession[];
  templates: readonly TemplateRow[];
  faces: ReadonlyMap<string, AgentFace>;
}

/** The list in display order: the chief, each department's members in their order, then the rest. */
export function agentsOf({ bots, departments, sessions, templates, faces }: AgentsInput): AgentsData {
  const ordered = [...departments].sort((a, b) => a.position - b.position);
  const byId = new Map(bots.map((bot) => [bot.id, bot]));
  const chief = bots.find((bot) => bot.kind === "father") ?? null;
  const list: BotInfo[] = chief ? [chief] : [];
  const placed = new Set(list.map((bot) => bot.id));
  for (const department of ordered) {
    for (const id of department.members) {
      const bot = byId.get(id);
      if (bot !== undefined && !placed.has(id)) {
        list.push(bot);
        placed.add(id);
      }
    }
  }
  list.push(...bots.filter((bot) => !placed.has(bot.id)));
  const own = sessionsByBot(sessions);
  const role = new Map(templates.map((template) => [template.id, template]));
  const headOf = new Map(ordered.map((department) => [department.id, department.head]));
  const lead = (bot: BotInfo): string | null => {
    if (bot.kind === "father") {
      return null;
    }
    const head = bot.department && !bot.is_head ? (headOf.get(bot.department) ?? null) : null;
    return (head ? byId.get(head)?.name : undefined) ?? chief?.name ?? null;
  };
  const items = list.map((bot): AgentItem => {
    const mine = own.get(bot.id) ?? [];
    const latest = mine[0];
    const face = faces.get(bot.id) ?? null;
    const template = bot.template ? role.get(bot.template) : undefined;
    return {
      id: bot.id,
      name: bot.name,
      description: bot.description,
      kind: bot.kind,
      enabled: bot.enabled,
      department: bot.department,
      is_head: bot.is_head,
      harness: { name: bot.harness.name, model: bot.harness.model },
      latest_session: latest ? { id: latest.id, title: latest.title, updated_at: latest.updated_at } : null,
      role: bot.kind === "father" ? "Chief of staff" : (template?.role ?? template?.name ?? ""),
      status: statusOf(bot),
      sessions: mine.length,
      lead: lead(bot),
      avatar: artOf(bot.name, face),
      template: bot.template ?? null,
      reach: (template?.reach ?? []) as Feature[],
      model_name: bot.harness.model,
      effort: bot.harness.reasoning ?? null,
      skills: [],
      picture: face?.src ?? null,
      last_spoke_at: bot.last_spoke_at ?? null,
    };
  });
  return { items, departments: ordered.map((department) => ({ id: department.id, name: department.name, head: department.head })) };
}

/** The templates the person can still hire: an agent made from one is on the team already. */
export function hiredTemplates(view: AgentsData | null): Set<string> {
  return new Set((view?.items ?? []).map((agent) => agent.template).filter((id): id is string => id !== null));
}
