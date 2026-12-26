import type { AgentsView } from "../../design/contract/agents";
import type { ChatEntry, ChatList } from "../../design/contract/chatList";
import { BottomSheet, GroupList, RowMark, Section, Skeleton, Stack, Text } from "../../design/primitives";
import { chatRow } from "../chats/chatRow";
import { useNow } from "../shared/clock";
import { agentLineRow } from "./agentLineRow";
import { lineOfAgent } from "./agents";
import { foundIn, type StartUi } from "./feed";

// "Search or start new": the sheet over the Feed that finds a chat or an agent, and starts a chat with the words that were
// typed. Without words it offers what can be started and the newest chats.

export interface StartSheetProps {
  ui: StartUi;
  chats: ChatList | null;
  agents: AgentsView | null;
  /** The chats or the agents are still on their way: nothing is said to be missing yet. */
  loading: boolean;
  onQuery: (value: string) => void;
  onChat: (chat: ChatEntry) => void;
  onAgent: (id: string) => void;
  /** With words: the new chat has them in its composer; they wait for Send. */
  onNewChat: (draft?: string) => void;
  onNewAgent: () => void;
  onPair: () => void;
  onClose: () => void;
}

export function StartSheet({ ui, chats, agents, loading, onQuery, onChat, onAgent, onNewChat, onNewAgent, onPair, onClose }: StartSheetProps) {
  const now = useNow();
  const words = ui.query.trim();
  const found = foundIn(chats, agents, ui.query);
  const start =
    words === ""
      ? [
          { id: "chat", lead: <RowMark icon="message" tone="info" />, title: "New chat", onPress: () => onNewChat() },
          { id: "agent", lead: <RowMark icon="bot" tone="info" />, title: "New agent", onPress: onNewAgent },
          { id: "pair", lead: <RowMark icon="plug" tone="info" />, title: "Pair a computer", onPress: onPair },
        ]
      : [{ id: "chat", lead: <RowMark icon="message" tone="info" />, title: `New chat with "${words}"`, onPress: () => onNewChat(words) }];
  return (
    <BottomSheet title="Search or start new" onClose={onClose} search={{ label: "Search chats and agents", value: ui.query, onChange: onQuery, focus: ui.typing }}>
      <Stack gap={3}>
        <GroupList label="Start new" rows={start} />
        {found.agents.length > 0 ? (
          <Section label="Agents" count={found.agents.length}>
            <GroupList label="Agents" rows={found.agents.map((agent) => agentLineRow(lineOfAgent(agent, chats?.items ?? []), now, onAgent))} />
          </Section>
        ) : null}
        {found.chats.length > 0 ? (
          <Section label={words === "" ? "Recent chats" : "Chats"} count={words === "" ? undefined : found.chats.length}>
            <GroupList label={words === "" ? "Recent chats" : "Chats"} rows={found.chats.map((chat) => chatRow(chat, now, { computer: false, onOpen: onChat }))} />
          </Section>
        ) : null}
        {loading ? (
          <Skeleton label="Loading the chats" shape="grouped" rows={2} />
        ) : !chats || !agents ? (
          <Text tone="muted">Some chats or agents did not load, so they cannot be found here.</Text>
        ) : words !== "" && found.chats.length + found.agents.length === 0 ? (
          <Text tone="muted" announce>No chat or agent matches.</Text>
        ) : null}
      </Stack>
    </BottomSheet>
  );
}
