import type { HarnessId } from "./chatStream";
import type { AvatarArt } from "./agents";
import type { Feature, SkillId } from "./agentSkills";

// The template agents the app offers on first run and in New agent (UX-06): a role, a mark, a one-line job, the harness
// and model it starts on, the skills it starts with and its department. A role the app cannot give an agent yet is
// listed with the reason and cannot be hired.

export interface AgentTemplate {
  id: string;
  /** The role, in English; the catalog translates it. */
  name: string;
  /** One line: what it does. */
  job: string;
  /** The name of its harness; "" when the PC names none. */
  harness: HarnessId;
  /** The harness as the PC shows it (its `display_name`); left out, its name. */
  harness_name?: string | undefined;
  /** The model's name as the picker says it. */
  model: string;
  skills: SkillId[];
  /** The department it sits in; the head of it is `head`. */
  department: string;
  head: boolean;
  /** What the agent can reach. */
  reach: Feature[];
  avatar: AvatarArt;
  available: boolean;
  /** Why a role that is not available cannot be hired. */
  reason: string | null;
}

export interface TemplatesView {
  items: AgentTemplate[];
  /** How many the catalog holds in all (the list is cut when it is large). */
  total: number;
}

/** What hiring one template sends: the name is the role's until the person changes it. */
export interface HireInput {
  template: string;
}

export interface HireOutcome {
  template: string;
  /** The agent made, or the reason it was not. */
  agent: string | null;
  error: string | null;
}

export interface HireResult {
  hired: HireOutcome[];
  failed: HireOutcome[];
}
