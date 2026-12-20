import { skillDelete, skillShow, skillsList } from "../../api/bots";
import { run } from "../../api/cli";
import { sharedSkillDelete, sharedSkillSet, sharedSkillShow, sharedSkillsList } from "../../api/dock";
import type { SkillSource } from "../../design/contract/agentSkills";
import { guard } from "../runs/client";
import type { ShareRequest, SkillsListData } from "./skills";

// The Skills tab over the PC (UX-08j, UX11-35): `bots skills list|show|delete|enable|disable` for the agent and
// `bots shared-skills list|show|set|delete|pending|approve|deny` for the skills every agent reads. A shared skill is
// written or deleted only after the person's yes on this screen: the agent itself may not (Spec 31 section 5.3), it asks
// the person instead, and its request waits in `bots shared-skills pending`.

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
  /** `bots skills enable|disable`: the skill is on or off for this agent only. */
  setEnabled(agent: string, name: string, on: boolean): Promise<void>;
  /** The agent's requests to add or delete a shared skill, oldest first. */
  pending(agent: string): Promise<ShareRequest[]>;
  /** The person's yes (`approve`) or no (`deny`) to a request. */
  answer(request: string, yes: boolean): Promise<void>;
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
  setEnabled: (agent, name, on) => guard(() => run(["bots", "skills", on ? "enable" : "disable", "--", agent, name]).then(() => undefined), "bots skills enable"),
  pending: (agent) => guard(() => run<{ items: ShareRequest[] }>(["bots", "shared-skills", "pending", "--bot", agent]).then((answer) => answer.items ?? []), "bots shared-skills pending"),
  answer: (request, yes) => guard(() => run(["bots", "shared-skills", yes ? "approve" : "deny", "--", request]).then(() => undefined), "bots shared-skills approve"),
};
