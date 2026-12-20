import { useQuery } from "@tanstack/react-query";
import { useReducer, useState } from "react";
import { copyText } from "../../design/primitives";
import { toErrorView, useResource } from "../shared/resource";
import { AgentSkillsTab } from "./AgentSkillsTab";
import { initialSkillsUi, skillRows, skillsReducer, type ShareRequest, type SkillRow } from "./skills";
import { skillsClient, type SkillsClient } from "./skillsClient";

// The container of the Skills tab (UX-08j, UX11-35): loads the agent's skills, the count of shared ones and the agent's
// requests to share or delete a shared skill, the SKILL.md that is opened, and runs the switches, the delete and share
// the person said yes to, and the answer to a request. "Ask now" is the host's: it opens the agent's chat with the prompt
// in the composer.

export interface SkillsSectionProps {
  agent: string;
  /** The agent's name, as the words say it. */
  name: string;
  now: () => string;
  onAskNow: (prompt: string) => void;
  client?: SkillsClient | undefined;
}

export function SkillsSection({ agent, name, now, onAskNow, client = skillsClient }: SkillsSectionProps) {
  const list = useResource<SkillRow[]>(() => client.list(agent).then(skillRows), { now });
  const total = useResource<number | null>(() => client.sharedTotal().catch(() => null), { now });
  const pending = useResource<ShareRequest[]>(() => client.pending(agent).catch(() => []), { now });
  const [ui, dispatch] = useReducer(skillsReducer, initialSkillsUi);
  const [switching, setSwitching] = useState<string[]>([]);
  const open = ui.file ? (list.state.data ?? []).find((row) => row.id === ui.file) : undefined;
  const file = useQuery({
    queryKey: ["bots", agent, "skill-text", open?.source, open?.name],
    queryFn: () => client.text(agent, open?.source ?? "own", open?.name ?? ""),
    enabled: open !== undefined,
    staleTime: 5_000,
  });
  const fileText = open === undefined ? null : file.isError ? `The SKILL.md did not load: ${toErrorView(file.error).message}` : (file.data ?? null);

  const confirm = () => {
    const question = ui.question;
    const row = question ? (list.state.data ?? []).find((entry) => entry.id === question.id) : undefined;
    if (!question || !row || ui.sending) {
      return;
    }
    dispatch({ type: "sending" });
    const write = question.kind === "share" ? client.share(agent, row.name) : client.remove(agent, row.source, row.name);
    const done = question.kind === "share" ? `${row.name} is shared with all agents` : row.source === "shared" ? `${row.name} is deleted for all agents` : `${row.name} is deleted`;
    void write.then(
      () => {
        dispatch({ type: "done", text: done });
        list.refresh();
        total.refresh();
      },
      (error: unknown) => dispatch({ type: "refused", message: toErrorView(error).message }),
    );
  };

  const turn = (row: SkillRow, on: boolean) => {
    setSwitching((earlier) => [...earlier, row.id]);
    list.patch((rows) => rows.map((entry) => (entry.id === row.id ? { ...entry, enabled: on } : entry)));
    void client.setEnabled(agent, row.name, on).then(
      () => {
        setSwitching((earlier) => earlier.filter((id) => id !== row.id));
        list.refresh();
      },
      (error: unknown) => {
        setSwitching((earlier) => earlier.filter((id) => id !== row.id));
        list.patch((rows) => rows.map((entry) => (entry.id === row.id ? { ...entry, enabled: !on } : entry)));
        dispatch({ type: "refused", message: toErrorView(error).message });
      },
    );
  };

  const answer = (request: ShareRequest, yes: boolean) => {
    if (ui.sending) {
      return;
    }
    dispatch({ type: "sending" });
    const done = yes ? (request.action === "add" ? `${request.skill} is shared with all agents` : `${request.skill} is deleted for all agents`) : `The request for ${request.skill} is denied`;
    void client.answer(request.id, yes).then(
      () => {
        dispatch({ type: "done", text: done });
        pending.refresh();
        list.refresh();
        total.refresh();
      },
      (error: unknown) => dispatch({ type: "refused", message: toErrorView(error).message }),
    );
  };

  return (
    <AgentSkillsTab
      asked={pending.state.data?.[0] ?? null}
      switching={switching}
      state={list.state}
      sharedTotal={total.state.data ?? null}
      fileText={fileText}
      ui={ui}
      agent={name}
      handlers={{
        onRetry: list.retry,
        onUi: dispatch,
        onCopy: (text) => void copyText(text),
        onAskNow,
        onConfirm: confirm,
        onSwitch: turn,
        onAnswer: answer,
      }}
    />
  );
}
