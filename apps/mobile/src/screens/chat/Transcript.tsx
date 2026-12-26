import type { ReactNode } from "react";
import type { ChatBotChoice } from "../../design/contract/chat";
import type { AgentRef, ToolItem } from "../../design/contract/chatStream";
import { AgentMessage, Avatar, ErrorRow, NoticeLine, OutputMessage, ReasoningRow, RichText, ToolCall, ToolFold, Transcript, UserBubble } from "../../design/primitives";
import { clockText, durationText } from "./format";
import { announceOf, rowsOf, type ChatItem } from "./rows";

// The rows of a chat (rows.ts) as they are drawn: what the person wrote, what the agent thought, did, asked and answered.

export interface ChatTranscriptProps {
  items: readonly ChatItem[];
  /** Who answers. */
  author: string;
  agents: readonly ChatBotChoice[];
  now: Date;
  /** Open what a reply or a card names. */
  onOpen: (address: string) => void;
  onRetry: (again: NonNullable<ChatItem["again"]>) => void;
  onSwitch: () => void;
  /** An answer is being written here. */
  busy: boolean;
  tail?: ReactNode;
  empty?: ReactNode;
}

type ItemProps = Pick<ChatTranscriptProps, "author" | "agents" | "onOpen" | "onRetry" | "onSwitch"> & { item: ChatItem };

function Call({ item }: { item: ToolItem }) {
  return <ToolCall kind={item.tool} title={item.title} status={item.status} duration={item.ms === null ? undefined : durationText(item.ms)} output={item.output} error={item.error} />;
}

function Item({ item, author, agents, onOpen, onRetry, onSwitch }: ItemProps) {
  const said = (who: string) => (item.at === "" ? who : `${who}, ${clockText(item.at)}`);
  const face = ({ id, name }: AgentRef) => <Avatar size={24} name={name} art={agents.find((agent) => agent.id === id)?.avatar} />;
  switch (item.kind) {
    case "user":
      return (
        <UserBubble label={said("You")} queued={item.queued}>
          {item.text}
        </UserBubble>
      );
    case "assistant":
      return (
        <OutputMessage label={said(author)} streaming={item.streaming} copy={item.streaming ? undefined : item.text} meta={item.line}>
          <RichText text={item.text} muted={item.muted} onOpen={onOpen} />
        </OutputMessage>
      );
    case "reasoning":
      return <ReasoningRow streaming={item.state === "streaming"} seconds={item.seconds} text={item.text} />;
    case "tool":
      return <Call item={item} />;
    case "agent":
      return (
        <AgentMessage
          from={item.from.name}
          to={item.to.name}
          fromAvatar={face(item.from)}
          toAvatar={face(item.to)}
          incoming={item.direction === "incoming"}
          text={item.text}
          status={item.state}
          address={item.chat_url}
          onOpen={onOpen}
        />
      );
    case "notice":
      return <NoticeLine>{item.text}</NoticeLine>;
    case "error": {
      const { again } = item;
      return <ErrorRow reason={item.reason} onRetry={again ? () => onRetry(again) : undefined} onSwitch={item.switchable ? onSwitch : undefined} />;
    }
  }
}

export function ChatTranscript({ items, author, agents, now, onOpen, onRetry, onSwitch, busy, tail, empty }: ChatTranscriptProps) {
  const rows = rowsOf(items, now).map((row) => ({
    id: row.id,
    day: row.day,
    node:
      row.kind === "tools" ? (
        <ToolFold count={row.calls.length} failed={row.failed} defaultOpen={row.running}>
          {row.calls.map((call) => (
            <Call key={call.id} item={call} />
          ))}
        </ToolFold>
      ) : (
        <Item item={row.item} author={author} agents={agents} onOpen={onOpen} onRetry={onRetry} onSwitch={onSwitch} />
      ),
  }));
  return <Transcript label={`Messages with ${author}`} rows={rows} busy={busy} announce={announceOf(items, author)} tail={tail} empty={empty} />;
}
