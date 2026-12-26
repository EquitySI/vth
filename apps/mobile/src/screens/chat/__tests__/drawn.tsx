import { AgentMessage } from "../../../design/primitives/agentmessage";
import { ErrorRow } from "../../../design/primitives/errorrow";
import { NoticeLine, OutputMessage, UserBubble } from "../../../design/primitives/message";
import { ReasoningRow } from "../../../design/primitives/reasoningrow";
import { RichText } from "../../../design/primitives/richtext";
import { ToolCall, ToolFold } from "../../../design/primitives/toolcall";
import { Transcript, type TranscriptProps } from "../../../design/primitives/transcript";
import type { ToolItem } from "../../../design/contract/chatStream";
import { durationText } from "../format";
import { announceOf, rowsOf, transcriptOf, type ChatItem, type TranscriptInput } from "../rows";
import { AUTHOR, BOTS, QUESTION } from "./recordedTurn";

// The transcript as the open chat will draw it, for the tests of the states until the screen itself does.

export const NOW = new Date("2026-12-27T08:00:00Z");

export interface Presses {
  onOpen?: (address: string) => void;
  onRetry?: () => void;
  onSwitch?: () => void;
}

function Call({ item }: { item: ToolItem }) {
  return <ToolCall kind={item.tool} title={item.title} status={item.status} duration={item.ms === null ? undefined : durationText(item.ms)} output={item.output} error={item.error} />;
}

function Item({ item, presses }: { item: ChatItem; presses: Presses }) {
  switch (item.kind) {
    case "user":
      return (
        <UserBubble label="You, 07:56" queued={item.queued}>
          {item.text}
        </UserBubble>
      );
    case "assistant":
      return (
        <OutputMessage label={AUTHOR.name} streaming={item.streaming} copy={item.streaming ? undefined : item.text} meta={item.line}>
          <RichText text={item.text} muted={item.muted} onOpen={presses.onOpen} />
        </OutputMessage>
      );
    case "reasoning":
      return <ReasoningRow streaming={item.state === "streaming"} seconds={item.seconds} text={item.text} />;
    case "tool":
      return <Call item={item} />;
    case "agent":
      return <AgentMessage from={item.from.name} to={item.to.name} incoming={item.direction === "incoming"} text={item.text} status={item.state} address={item.chat_url} onOpen={presses.onOpen} />;
    case "notice":
      return <NoticeLine>{item.text}</NoticeLine>;
    case "error":
      return <ErrorRow reason={item.reason} onRetry={item.retryable ? presses.onRetry : undefined} onSwitch={item.switchable ? presses.onSwitch : undefined} />;
  }
}

export interface DrawnProps extends Presses {
  input?: Partial<TranscriptInput>;
  items?: readonly ChatItem[];
  log?: Partial<TranscriptProps>;
}

export function DrawnChat({ input, items, log, ...presses }: DrawnProps) {
  const all = items ?? transcriptOf({ messages: [QUESTION], stored: [], author: AUTHOR, bots: BOTS, ...input });
  const rows = rowsOf(all, NOW).map((row) => ({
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
        <Item item={row.item} presses={presses} />
      ),
  }));
  return <Transcript label={`Messages with ${AUTHOR.name}`} rows={rows} announce={announceOf(all, AUTHOR.name)} {...log} />;
}
