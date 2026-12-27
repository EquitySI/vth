import { useState } from "react";
import type { ScreenState } from "../../design/contract/common";
import { HARNESS_STATE_WORD, type HarnessRow } from "../../design/contract/providers";
import { own } from "../../design/i18n";
import { Avatar, BottomSheet, EmptyState, GroupList, Notice, Parts, PreviewBox, RowIcon, Section, Skeleton, Text, type GroupRow } from "../../design/primitives";
import { useAppPrefs } from "../shared/appPrefs";
import { NOT_PAIRED } from "../shared/refresh";
import { SettingsPage } from "./SettingsPage";
import { newChatStart, withModels, type ListedModels, type NewChatChoices, type NewChatStart } from "./newChat";

// The agent and the model a new chat starts with on this device. Both can be left to the computer, and both can still be
// changed in the chat itself.

export type NewChatSheet = "agent" | "model";

export interface NewChatPageProps {
  state: ScreenState<NewChatChoices>;
  listed: ListedModels;
  sheet: NewChatSheet | null;
  onSheet: (sheet: NewChatSheet | null) => void;
  /** Asks for the models of a harness again. */
  onModels: (harness: string) => void;
  onRetry: () => void;
  onBack: () => void;
}

const AGENT_LEFT = "The computer chooses";
const MODEL_LEFT = "The agent's own";
const CHOSEN = "The one you chose";

export function NewChatPage(props: NewChatPageProps) {
  const { state, listed, onRetry, onBack } = props;
  const { prefs, reset } = useAppPrefs();
  const { agent, harness, model } = prefs.newChat;
  return (
    <SettingsPage title="New chats" onBack={onBack} reset={{ label: "Reset new chats", off: agent === null && harness === null && model === null, onPress: () => reset("newChat") }}>
      {state.status === "loading" ? (
        <Skeleton label="Loading the agents and the models" shape="grouped" rows={2} slow={state.slow} />
      ) : state.error?.code === NOT_PAIRED ? (
        <Kept agent={agent !== null} model={harness !== null} />
      ) : !state.data ? (
        <Notice tone="danger" title="The agents and the models did not load" action={{ label: "Try again", onPress: onRetry }}>
          {state.error?.message}
        </Notice>
      ) : (
        <Choices {...props} data={{ agents: state.data.agents, harnesses: withModels(state.data.harnesses, listed) }} />
      )}
    </SettingsPage>
  );
}

/** Without a key for the computer nothing names what was chosen: whether something was, and Reset, still work. */
function Kept({ agent, model }: { agent: boolean; model: boolean }) {
  return (
    <Section label="Starts with">
      <GroupList
        label="Starts with"
        rows={[
          { id: "agent", lead: <RowIcon name="bot" />, title: "Agent", second: agent ? CHOSEN : AGENT_LEFT },
          { id: "model", lead: <RowIcon name="sparkles" />, title: "Model", second: model ? CHOSEN : MODEL_LEFT },
        ]}
      />
    </Section>
  );
}

function engineWords({ engine }: NewChatStart, id: string | null) {
  return engine ? <Parts items={[engine.model?.name ?? id ?? "Its own model", engine.harness.name]} /> : MODEL_LEFT;
}

function Choices({ data, listed, sheet, onSheet, onModels }: NewChatPageProps & { data: NewChatChoices }) {
  const { prefs } = useAppPrefs();
  const start = newChatStart(data, prefs.newChat);
  const engine = engineWords(start, prefs.newChat.model);
  const close = () => onSheet(null);
  return (
    <>
      <PreviewBox label="Your next new chat">
        <GroupList
          label="Your next new chat"
          rows={[
            {
              id: "next",
              lead: start.agent ? <Avatar name={start.agent.name} art={start.agent.avatar} /> : <RowIcon name="message" />,
              title: start.agent ? own(start.agent.name) : "A chat with no agent",
              second: engine,
              meta: start.agent?.description ? own(start.agent.description) : null,
              wrap: true,
            },
          ]}
        />
      </PreviewBox>
      <Problems start={start} />
      <Section label="Starts with">
        <GroupList
          label="Starts with"
          rows={[
            { id: "agent", lead: <RowIcon name="bot" />, title: "Agent", second: start.agentProblem || prefs.newChat.agent === null ? AGENT_LEFT : start.agent && own(start.agent.name), onPress: () => onSheet("agent") },
            { id: "model", lead: <RowIcon name="sparkles" />, title: "Model", second: engine, onPress: () => onSheet("model") },
          ]}
        />
      </Section>
      <Text tone="muted" size="sm">
        You can still change both in the chat. A chat that is already open keeps what it has.
      </Text>
      {sheet === "agent" ? <AgentSheet data={data} onClose={close} /> : sheet === "model" ? <ModelSheet data={data} listed={listed} onModels={onModels} onClose={close} /> : null}
    </>
  );
}

function Problems({ start }: { start: NewChatStart }) {
  const instead = start.agent ? own(start.agent.name) : "a chat with no agent";
  return (
    <>
      {start.agentProblem ? (
        <Notice tone="warning" title={start.agentProblem === "off" ? "The agent you chose is off" : "The agent you chose is not on this computer"}>
          {`New chats start with ${instead} until you choose another.`}
        </Notice>
      ) : null}
      {start.modelProblem ? (
        <Notice tone="warning" title={start.modelProblem === "not-ready" ? "The model you chose is not ready" : "The model you chose is not on this computer"}>
          New chats use the agent&apos;s own model until you choose another.
        </Notice>
      ) : null}
    </>
  );
}

/** A longer list of agents gets a search field. */
const LONG = 8;

function AgentSheet({ data, onClose }: { data: NewChatChoices; onClose: () => void }) {
  const { prefs, change } = useAppPrefs();
  const [query, setQuery] = useState("");
  const pick = (agent: string | null) => {
    change({ newChat: { ...prefs.newChat, agent } });
    onClose();
  };
  const wanted = query.trim().toLowerCase();
  const found = data.agents.filter((agent) => `${agent.name} ${agent.description}`.toLowerCase().includes(wanted));
  const left: GroupRow = { id: "", lead: <RowIcon name="laptop" />, title: AGENT_LEFT, second: "Its chief agent", checked: prefs.newChat.agent === null, onPress: () => pick(null) };
  return (
    <BottomSheet title="Agent" onClose={onClose} search={data.agents.length > LONG ? { label: "Search agents", value: query, onChange: setQuery } : undefined}>
      <GroupList
        label="Agent"
        rows={[
          ...(wanted === "" ? [left] : []),
          ...found.map((agent) => ({
            id: agent.id,
            lead: <Avatar name={agent.name} art={agent.avatar} />,
            title: own(agent.name),
            second: agent.enabled ? own(agent.description) : "Off: turn it on in Agents first",
            checked: agent.id === prefs.newChat.agent,
            muted: !agent.enabled,
            wrap: true,
            disabled: !agent.enabled,
            onPress: () => pick(agent.id),
          })),
        ]}
      />
      {found.length === 0 && wanted !== "" ? <EmptyState icon="search" title="No agent has this name" headingLevel={3} /> : null}
    </BottomSheet>
  );
}

function ModelSheet({ data, listed, onModels, onClose }: { data: NewChatChoices; listed: ListedModels; onModels: (harness: string) => void; onClose: () => void }) {
  const { prefs, change } = useAppPrefs();
  const { harness, model } = prefs.newChat;
  const pick = (next: { harness: string | null; model: string | null }) => {
    change({ newChat: { ...prefs.newChat, ...next } });
    onClose();
  };
  const rowsOf = (item: HarnessRow): GroupRow[] => {
    if (item.state !== "ready") {
      return [{ id: "off", title: "Not ready", second: HARNESS_STATE_WORD[item.state], muted: true }];
    }
    if (item.models.length > 0) {
      return item.models.map((entry) => ({
        id: entry.id,
        title: entry.name,
        second: entry.note === null ? undefined : own(entry.note),
        wrap: true,
        checked: item.id === harness && entry.id === model,
        onPress: () => pick({ harness: item.id, model: entry.id }),
      }));
    }
    return listed[item.id] === null
      ? [{ id: "failed", title: "Its models did not load", second: "Try again", onPress: () => onModels(item.id) }]
      : [{ id: "none", title: "It lists no models", muted: true }];
  };
  return (
    <BottomSheet title="Model" onClose={onClose}>
      <GroupList label="Model" rows={[{ id: "", title: MODEL_LEFT, second: "Each agent keeps its harness and model", wrap: true, checked: harness === null, onPress: () => pick({ harness: null, model: null }) }]} />
      {data.harnesses.map((item) => (
        <Section key={item.id} label={item.name} headingLevel={3}>
          {item.state === "ready" && item.models.length === 0 && listed[item.id] === undefined ? (
            <Skeleton label="Loading models" shape="grouped" rows={2} />
          ) : (
            <GroupList label={item.name} rows={rowsOf(item)} />
          )}
        </Section>
      ))}
    </BottomSheet>
  );
}
