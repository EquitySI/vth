import { skillDelete, skillShow, skillsList } from "../../api/bots";
import { sharedSkillDelete, sharedSkillSet, sharedSkillShow, sharedSkillsList } from "../../api/dock";
import type { SkillSource } from "../../design/contract/agentSkills";
import { guard } from "../runs/client";
import type { SkillsListData } from "./skills";

// The Skills tab over the PC (UX-08j): `bots skills list|show|delete` for the agent and `bots shared-skills list|show|set|
// delete` for the skills every agent reads. A shared skill is written or deleted only after the person's yes on this
// screen: the agent itself may not (Spec 31 section 5.3), it asks the person instead.

export interface SkillsClient {
  list(agent: string): Promise<SkillsListData>;
  /** How many shared skills there are in all. */
  sharedTotal(): Promise<number>;
  /** The SKILL.md as the agent reads it. */
  text(agent: string, source: SkillSource, name: string): Promise<string>;
  /** Deletes an own skill from the agent's folder, or a shared skill from every agent. */
  remove(agent: string, source: SkillSource, name: string): Promise<void>;
  /** Copies an own skill's SKILL.md to the shared skills: every agent reads it then. */
  share(agent: string, name: string): Promise<void>;
}

/** Each call's refusal reaches the screen as the CLI's words (`guard`). */
export const skillsClient: SkillsClient = {
  list: (agent) => guard(() => skillsList(agent) as Promise<SkillsListData>, "bots skills list"),
  sharedTotal: () => guard(() => sharedSkillsList().then((items) => items.length), "bots shared-skills list"),
  text: (agent, source, name) =>
    source === "shared" ? guard(() => sharedSkillShow(name).then((found) => found.text), "bots shared-skills show") : guard(() => skillShow(agent, name).then((found) => found.text), "bots skills show"),
  remove: (agent, source, name) =>
    source === "shared" ? guard(() => sharedSkillDelete(name).then(() => undefined), "bots shared-skills delete") : guard(() => skillDelete(agent, name).then(() => undefined), "bots skills delete"),
  share: (agent, name) => guard(() => skillShow(agent, name).then((found) => sharedSkillSet(name, found.text)).then(() => undefined), "bots shared-skills set"),
};
