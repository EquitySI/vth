import type { HarnessRow } from "../../design/contract/providers";
import { GroupList, RowSwitch, Section, Stack } from "../../design/primitives";
import { harnessIn, levelIn, levelName, modelIn, type EngineChoice } from "../chat/modelSheet";
import { isChief, isWorking, type AgentPageData, type AgentPlace } from "./page";

// The tab Settings of an agent: how it answers, where it runs, what it knows and does, and Delete at the end. Each row is
// saved when it is changed. The permission level is not kept by the computer yet, so its row says so and cannot be pressed.

/** What the agent answers with now, as the model sheet takes it; null: what the computer starts a chat with. */
export function engineOf(harnesses: readonly HarnessRow[], { agent }: Pick<AgentPageData, "agent">): EngineChoice | null {
  const { name, model } = agent.harness;
  return name === null ? null : { harness: name, model, level: agent.reasoning ?? levelIn(modelIn(harnessIn(harnesses, name), model), null) };
}

export interface AgentSettingsProps {
  page: AgentPageData;
  /** Of the skills it can use, how many are on; null until they are read. */
  skills: { on: number; of: number } | null;
  harnesses: readonly HarnessRow[];
  /** The computer the agent runs on. */
  computer: string;
  /** Which side its switch stands on. */
  active: boolean;
  onModel: (step: "main" | "level") => void;
  onComputers: () => void;
  onActive: (on: boolean) => unknown;
  onPlace: (place: AgentPlace) => void;
  onDelete: () => void;
}

export function AgentSettings({ page, skills, harnesses, computer, active, onModel, onComputers, onActive, onPlace, onDelete }: AgentSettingsProps) {
  const { agent, schedules } = page;
  const engine = engineOf(harnesses, page);
  const harness = engine && harnessIn(harnesses, engine.harness);
  const model = engine && modelIn(harness, engine.model);
  const working = isWorking(page);
  return (
    <Stack gap={4}>
      <Section label="How it answers">
        <GroupList
          label="How it answers"
          rows={[
            { id: "model", title: "Model", second: harness?.name ?? engine?.harness ?? undefined, value: engine === null ? "Chat default" : (model?.name ?? engine.model ?? "Default"), onPress: () => onModel("main") },
            ...(engine && (engine.level !== null || (model?.levels.length ?? 0) > 0)
              ? [{ id: "level", title: "Reasoning level", value: engine.level === null ? "Default" : levelName(engine.level), onPress: () => onModel("level") }]
              : []),
            { id: "permission", title: "Permissions", value: "Not available yet" },
          ]}
        />
      </Section>
      <Section label="Where it runs">
        <GroupList
          label="Where it runs"
          rows={[
            { id: "computer", title: "Computer", value: computer, onPress: onComputers },
            {
              id: "active",
              title: "Active",
              second: active ? "It answers in chat and its schedules run." : "Turn it on to chat with it again.",
              wrap: true,
              action: <RowSwitch label="Active" checked={active} onChange={onActive} />,
            },
          ]}
        />
      </Section>
      <Section label="What it knows and does">
        <GroupList
          label="What it knows and does"
          rows={[
            { id: "schedules", title: "Schedules", second: "What it runs on its own", value: String(schedules.length), onPress: () => onPlace("schedules") },
            { id: "skills", title: "Skills", second: "What it can do", value: skills ? `${skills.on} of ${skills.of} on` : undefined, onPress: () => onPlace("skills") },
            { id: "memory", title: "Memory", second: "What it remembers between chats", onPress: () => onPlace("memory") },
            { id: "soul", title: "Soul", second: "Who it is and how it speaks", onPress: () => onPlace("soul") },
          ]}
        />
      </Section>
      {isChief(agent) ? null : (
        <GroupList
          label="Delete the agent"
          rows={[{ id: "delete", title: "Delete", second: working ? "It works now. Wait until it is done." : "It goes to the trash of the computer", wrap: true, disabled: working, onPress: onDelete }]}
        />
      )}
    </Stack>
  );
}
