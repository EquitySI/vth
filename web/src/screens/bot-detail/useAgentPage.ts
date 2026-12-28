import { useState } from "react";
import { botsList, departmentsList } from "../../api/bots";
import { run } from "../../api/cli";
import { sessionRenew } from "../../api/dock";
import type { BotInfo } from "../../api/bots-types";
import type { SchedulesApi } from "../../design/contract/schedules";
import { agentsClient, facesOf, type AvatarChoice } from "../bots/agentsClient";
import { agentsOf, type AgentFace, type TemplateRow } from "../bots/agentsData";
import { guard } from "../runs/client";
import { toErrorView, useResource } from "../shared/resource";
import { automationsOf, type Automation, type NeedsView } from "./agentPage";

// What the agent's page on the PC reads beside `bots show` (UX11-35): what needs the person (`bots needs`), its schedules
// (`bots schedules list --bot`), its picture (`bots avatar`), its row of `bots list` (Replying, Paused, and the names the
// Settings form may not take), and who it works for (`departments list`, `bots templates list`). And what it does from the page: Run now, Renew Home and the avatar.

export interface AgentExtras {
  bot: BotInfo | null;
  /** The names of the other agents. */
  taken: string[];
  face: AgentFace | null;
  /** Its role and who it works for; null when the team could not be read. */
  team: { role: string; lead: string | null } | null;
}

const EMPTY_NEEDS: NeedsView = { bot_id: "", items: [], total: 0, closed: 0 };

const needsOf = (answer: Partial<NeedsView>): NeedsView => ({ bot_id: answer.bot_id ?? "", items: answer.items ?? [], total: answer.total ?? 0, closed: answer.closed ?? 0 });

/** `on` is false on the phone and the tablet, whose page reads none of it. */
export function useAgentPage(id: string, schedules: SchedulesApi, now: () => string, on: boolean, refreshMs?: number) {
  const timed = refreshMs === undefined || !on ? {} : { refreshMs };
  const needs = useResource<NeedsView>(() => (on ? guard(() => run<Partial<NeedsView>>(["bots", "needs", "--", id]), "bots needs").then(needsOf) : Promise.resolve(EMPTY_NEEDS)), { now, ...timed });
  const plans = useResource<Automation[]>(
    (signal) => (on ? schedules.list({ bot: id, status: "all" }, signal).then((view) => automationsOf(view.items ?? [], id)) : Promise.resolve([])),
    { now, ...timed },
  );
  const extras = useResource<AgentExtras>(
    async () => {
      if (!on) {
        return { bot: null, taken: [], face: null, team: null };
      }
      const [list, faces, departments, templates] = await Promise.all([
        botsList().catch(() => null),
        facesOf([id]),
        departmentsList().then((answer) => answer.items ?? [], () => []),
        run<{ items?: TemplateRow[] }>(["bots", "templates", "list"]).then((answer) => answer.items ?? [], () => []),
      ]);
      const items = list?.items ?? [];
      const agent = agentsOf({ bots: items, departments, sessions: [], templates, faces }).items.find((item) => item.id === id);
      return {
        bot: items.find((item) => item.id === id) ?? null,
        taken: items.filter((item) => item.id !== id).map((item) => item.name),
        face: faces.get(id) ?? null,
        team: agent ? { role: agent.role, lead: agent.lead } : null,
      };
    },
    { now, ...timed },
  );
  const [running, setRunning] = useState<string[]>([]);
  const [problem, setProblem] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const runNow = (schedule: string) => {
    setProblem(null);
    setRunning((earlier) => [...earlier, schedule]);
    void schedules.run(id, schedule).then(
      () => {
        setRunning((earlier) => earlier.filter((entry) => entry !== schedule));
        plans.refresh();
        needs.refresh();
      },
      (error: unknown) => {
        setRunning((earlier) => earlier.filter((entry) => entry !== schedule));
        setProblem(toErrorView(error).message);
      },
    );
  };

  const renewHome = () => guard(() => sessionRenew(id), "chat sessions renew");

  const setAvatar = (choice: AvatarChoice) => agentsClient.setAvatar(id, choice).then(() => extras.refresh());

  return {
    needs: needs.state.data ?? EMPTY_NEEDS,
    needsState: needs.state,
    retryNeeds: needs.retry,
    plans: plans.state,
    retryPlans: plans.retry,
    extras: extras.state.data,
    refreshExtras: extras.refresh,
    running,
    runNow,
    renewHome,
    setAvatar,
    problem,
    setProblem,
    notice,
    setNotice,
  };
}

export type AgentPageData = ReturnType<typeof useAgentPage>;
