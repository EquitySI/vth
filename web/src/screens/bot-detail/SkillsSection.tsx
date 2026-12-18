import { useQuery } from "@tanstack/react-query";
import { useReducer } from "react";
import { copyText } from "../../design/primitives";
import { toErrorView, useResource } from "../shared/resource";
import { AgentSkillsTab } from "./AgentSkillsTab";
import { initialSkillsUi, skillRows, skillsReducer, type SkillRow } from "./skills";
import { skillsClient, type SkillsClient } from "./skillsClient";

// The container of the Skills tab (UX-08j): loads the agent's skills and the count of shared ones, the SKILL.md that is
// opened, and runs the delete and share the person said yes to. "Ask now" is the host's: it opens the agent's chat with
// the prompt in the composer.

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
  const [ui, dispatch] = useReducer(skillsReducer, initialSkillsUi);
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

  return (
    <AgentSkillsTab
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
      }}
    />
  );
}
