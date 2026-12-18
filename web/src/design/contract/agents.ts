import type { BotListItem, BotSession, DepartmentRow } from "./bots";
import type { AgentSkillsView, Feature, SkillId } from "./agentSkills";
import type { HireResult, TemplatesView } from "./agentTemplates";
import type { HarnessId, HarnessInfo } from "./chatStream";
import type { ProviderInfo } from "./providers";
import type { IsoTime } from "./common";

// The data of the Agents list, the agent's page and the create flow (UX-05 PR 3, slice A1). It builds on `contract/bots`
// (the agent is a bot with a face): the list item gains an avatar, a role, a status, a count of sessions and a lead.
// A field the specs lack is marked GAP and goes to the pull request as a data-contract gap.

export const AVATAR_STYLES = 8;

/** A picture the owner gave: a mock, it holds the name of the file and how it was cropped. */
export interface AvatarPicture {
  name: string;
  /** 1 to 3. */
  zoom: number;
  /** Where the crop's centre sits, from -1 to 1 on each side. */
  x: number;
  y: number;
}

/** What an agent's picture is made of: a generated mark (one of 8 styles, seeded), a tint behind it, or a picture. GAP: the
 * specs store no avatar; `bots agent set --avatar` is assumed. */
export interface AvatarArt {
  /** 0 to 7. */
  style: number;
  /** The text the mark is drawn from: the name unless the owner changed it. */
  seed: string;
  /** 0 to 5 is a tint of the design; null follows the seed. */
  tint: number | null;
  /** A colour the owner picked (a CSS colour), or null. */
  custom: string | null;
  picture: AvatarPicture | null;
}

export type AgentStatus = "idle" | "replying" | "off" | "paused";

export interface AgentRow extends BotListItem {
  /** Its job title, one short line. */
  role: string;
  status: AgentStatus;
  /** How many sessions it has, Home included. */
  sessions: number;
  /** The name of the one it works for: the head of its department, or the chief; null for the chief. */
  lead: string | null;
  avatar: AvatarArt;
  /** The template it was hired from, or null. */
  template: string | null;
  /** What it can reach in the app. */
  reach: Feature[];
  /** The name of its model as the picker says it ("Sonnet 5.5"); null for the chat default. */
  model_name: string | null;
  /** The reasoning effort it answers with ("high"); null: the harness's own. */
  effort?: string | null | undefined;
  /** The skills that are on. */
  skills: SkillId[];
}

export interface AgentsView {
  items: AgentRow[];
  departments: DepartmentRow[];
}

/** Something that needs the owner: a question, a failed run, an approval. */
export interface NeedItem {
  id: string;
  kind: "question" | "failed" | "approval";
  title: string;
  detail: string;
  at: IsoTime;
  /** The session it is in. */
  session: string | null;
}

/** A schedule of this agent as the Home tab lists it. */
export interface Automation {
  id: string;
  name: string;
  /** "Every weekday at 08:00". */
  when: string;
  next_run_at: IsoTime | null;
  enabled: boolean;
  running: boolean;
}

export interface AgentSession extends BotSession {
  harness: HarnessId | null;
}

export interface AgentPage {
  agent: AgentRow;
  /** Newest first; the Home session is among them. */
  sessions: AgentSession[];
  needs: NeedItem[];
  /** How many that needed the owner are closed. */
  closed: number;
  automations: Automation[];
  /** The owner of the workspace the agent reports to: "You". */
  owner: string;
}

export interface NewAgentInput {
  name: string;
  /** "Who it is and what it does". */
  description: string;
  harness: HarnessId | null;
  model: string | null;
  avatar: AvatarArt;
  template: string | null;
}

export interface AgentChanges {
  name?: string;
  description?: string;
  avatar?: AvatarArt;
  /** `name` is the chat's own name for the four it knows (`antigravity`), else the provider's (`devin`). */
  harness?: { name: string | null; model: string | null; effort?: string | null | undefined };
  enabled?: boolean;
  paused?: boolean;
}

export type AgentsEvent =
  | { type: "replying"; id: string; on: boolean }
  | { type: "session"; id: string; session: BotSession }
  /** An agent was changed (its harness in a chat, its name in Settings): every screen that shows it takes the new row. */
  | { type: "updated"; agent: AgentRow }
  /** An agent was made or hired, or deleted: the sidebar and the list take the new set. */
  | { type: "added"; agent: AgentRow }
  | { type: "removed"; id: string };

export interface AgentsApi {
  list(signal?: AbortSignal): Promise<AgentsView>;
  page(id: string, signal?: AbortSignal): Promise<AgentPage>;
  /** The name is checked by the screen first; a taken one is refused here too (`BOT_EXISTS`). */
  create(input: NewAgentInput, signal?: AbortSignal): Promise<AgentRow>;
  update(id: string, changes: AgentChanges, signal?: AbortSignal): Promise<AgentRow>;
  /** Never the chief of staff (`BOT_FORBIDDEN`). */
  remove(id: string, signal?: AbortSignal): Promise<{ id: string; deleted: true }>;
  /** The old Home is kept as "Home until <date>"; the new one is empty. */
  renewHome(id: string, signal?: AbortSignal): Promise<{ old: AgentSession; home: AgentSession }>;
  /** A session with the harness picked in the New session menu; `as` is the chat session that was made for it. */
  newSession(id: string, harness: HarnessId, as?: { id: string; title: string }, signal?: AbortSignal): Promise<AgentSession>;
  /** The four harnesses with their models, and whether each is signed in. */
  harnesses(signal?: AbortSignal): Promise<HarnessInfo[]>;
  /** The nine harnesses the app runs, each with its state on this computer, its models and efforts. */
  providers(signal?: AbortSignal): Promise<ProviderInfo[]>;
  skills(id: string, signal?: AbortSignal): Promise<AgentSkillsView>;
  /** `skill` is the id of a row (`own:name`, `shared:name`, `builtin:name`). */
  setSkill(id: string, skill: string, on: boolean, signal?: AbortSignal): Promise<AgentSkillsView>;
  /** Deletes an own or a shared skill; the screen asked the person first. A built-in skill is only switched off. */
  deleteSkill(id: string, skill: string, signal?: AbortSignal): Promise<AgentSkillsView>;
  /** The person's answer to "Share this skill with all agents?" (or delete it from all). */
  answerShare(id: string, share: boolean, signal?: AbortSignal): Promise<AgentSkillsView>;
  templates(query: string, signal?: AbortSignal): Promise<TemplatesView>;
  /** Hires these templates one after the other; `onProgress` is told after each. */
  hire(templates: readonly string[], onProgress: (done: number, total: number) => void, signal?: AbortSignal): Promise<HireResult>;
  subscribe(onEvent: (event: AgentsEvent) => void): () => void;
}

