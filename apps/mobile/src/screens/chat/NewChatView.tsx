import { useState } from "react";
import type { AgentRow } from "../../design/contract/agents";
import type { ScreenState } from "../../design/contract/common";
import { own } from "../../design/i18n";
import { Avatar, BottomSheet, ChatPage, ChatStart, Composer, GroupList, Notice, PaneHint, Skeleton, Text } from "../../design/primitives";
import { AppModel } from "./AppComposerTools";
import type { ModelStep } from "./ModelSheet";
import { SEND_LIMIT, counterShown, sendProblem } from "./chat";
import { limitText } from "./format";
import { harnessIn, type EngineChoice } from "./modelSheet";
import { SUGGESTIONS, type NewChatData } from "./newChat";

// A new chat: calm on purpose. Who answers, one line, three things to ask, and the message box at the bottom with the model
// it will use. Nothing is made until the first message is sent; then the chat opens with that message in it.

/** A longer list of agents gets a search field. */
const LONG = 8;

const PLAIN = "Plain chat";

export interface NewChatHandlers {
  onRetry: () => void;
  /** Back to the list of chats; left out where the list is beside it. */
  onBack?: (() => void) | undefined;
  /** null: a plain chat. */
  onAgent: (id: string | null) => void;
  onEngine: (engine: EngineChoice) => void;
  onDraft: (text: string) => void;
  onSend: () => void;
  /** To the agents, when there is none. */
  onAgents: () => void;
}

export interface NewChatViewProps {
  state: ScreenState<NewChatData>;
  /** null: a plain chat. */
  agent: AgentRow | null;
  engine: EngineChoice;
  /** The models of the harness are on their way. */
  models?: "loading" | undefined;
  draft: string;
  starting?: boolean | undefined;
  /** Why the last try did not start a chat, and whether the computer may have it. */
  problem?: { open: boolean; message: string } | null | undefined;
  handlers: NewChatHandlers;
  /** What is drawn open from the start. */
  open?: "agents" | ModelStep | undefined;
}

function AgentSheet({ agents, agent, onAgent, onClose }: { agents: readonly AgentRow[]; agent: AgentRow | null; onAgent: (id: string | null) => void; onClose: () => void }) {
  const [query, setQuery] = useState("");
  const words = query.trim().toLowerCase();
  const shown = agents.filter((entry) => `${entry.name} ${entry.description}`.toLowerCase().includes(words));
  const pick = (id: string | null) => {
    onAgent(id);
    onClose();
  };
  return (
    <BottomSheet title="Who answers" onClose={onClose} search={agents.length > LONG ? { label: "Search agents", value: query, onChange: setQuery } : undefined}>
      {shown.length === 0 ? (
        <Text tone="muted">No agent matches.</Text>
      ) : (
        <GroupList
          label="Agents"
          rows={shown.map((entry) => ({
            id: entry.id,
            lead: <Avatar name={entry.name} art={entry.avatar} />,
            title: own(entry.name),
            second: !entry.enabled ? "Off" : entry.kind === "father" ? "Leads the team" : own(entry.description),
            muted: !entry.enabled,
            disabled: !entry.enabled,
            checked: entry.id === agent?.id,
            onPress: () => pick(entry.id),
          }))}
        />
      )}
      {words === "" ? (
        <GroupList
          label="Without an agent"
          rows={[{ id: "plain", title: PLAIN, second: "The model alone: no memory and no skills", wrap: true, checked: agent === null, onPress: () => pick(null) }]}
        />
      ) : null}
    </BottomSheet>
  );
}

export function NewChatView({ state, agent, engine, models, draft, starting = false, problem = null, handlers, open }: NewChatViewProps) {
  const [choosing, setChoosing] = useState(open === "agents");
  const page = { title: "New chat", back: handlers.onBack ? { label: "Chats", onPress: handlers.onBack } : undefined };
  const { data } = state;
  if (state.status === "loading") {
    return (
      <ChatPage {...page}>
        <Skeleton label="Loading the agents and models" shape="grouped" rows={4} slow={state.slow} />
      </ChatPage>
    );
  }
  if (data === null) {
    return (
      <ChatPage {...page}>
        <Notice tone="danger" title="The agents and models did not load" action={{ label: "Try again", onPress: handlers.onRetry }}>
          {state.error?.message ?? "The PC did not answer."}
        </Notice>
      </ChatPage>
    );
  }
  const harness = harnessIn(data.harnesses, engine.harness);
  const ready = harness?.state === "ready";
  const name = harness?.name ?? engine.harness;
  const long = sendProblem(draft) === "too-long";
  const footer = (
    <>
      {problem ? (
        <Notice tone={problem.open ? "warning" : "danger"} title={problem.open ? "The computer did not confirm the chat" : "The chat did not start"}>
          {problem.message}
        </Notice>
      ) : null}
      {ready ? null : (
        <Notice tone="warning" title="Set up on your PC">
          {harness?.state === "sign-in"
            ? `The harness ${name} is not signed in on the PC. Sign in there, or pick another harness.`
            : name === ""
              ? "No harness is set up on the PC. Set one up there to chat."
              : `The harness ${name} is not set up on the PC. Set it up there, or pick another harness.`}
        </Notice>
      )}
      <Composer
        value={draft}
        onChange={handlers.onDraft}
        onSend={handlers.onSend}
        placeholder={starting ? "Starting the chat" : ready ? `Ask ${own(agent?.name ?? name)}` : harness?.state === "sign-in" ? "Sign in to send" : "Set up on your PC"}
        disabled={starting || !ready}
        sendDisabled={long}
        note={
          counterShown(draft) ? (
            <Text size="sm" tone={long ? "danger" : "muted"} announce>
              {long ? `${limitText(draft.length, SEND_LIMIT)}. Shorten the message to send it.` : limitText(draft.length, SEND_LIMIT)}
            </Text>
          ) : null
        }
        tools={
          data.harnesses.length === 0 ? null : (
            <AppModel harnesses={data.harnesses} value={engine} loading={models === "loading"} disabled={starting} onEngine={handlers.onEngine} open={open === "agents" ? undefined : open} />
          )
        }
      />
    </>
  );
  return (
    <>
      <ChatPage {...page} footer={footer}>
        {data.agents.length === 0 ? (
          <PaneHint icon="bot" title="No agents yet" action={{ label: "Open Agents", onPress: handlers.onAgents }}>
            You can still ask the model alone below.
          </PaneHint>
        ) : (
          <ChatStart
            name={agent ? own(agent.name) : PLAIN}
            art={agent?.avatar}
            greeting="How can I help?"
            agentLabel="Change who answers"
            onAgent={() => setChoosing(true)}
            suggestions={draft === "" && !starting ? SUGGESTIONS : []}
            onSuggestion={handlers.onDraft}
            disabled={starting}
          />
        )}
      </ChatPage>
      {choosing ? <AgentSheet agents={data.agents} agent={agent} onAgent={handlers.onAgent} onClose={() => setChoosing(false)} /> : null}
    </>
  );
}
