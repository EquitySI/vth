import { useState, type ReactNode } from "react";
import type { ChatBotChoice } from "../../design/contract/chat";
import {
  AgentMessage,
  Button,
  DaySeparator,
  ErrorRow,
  NoticeLine,
  OutputMessage,
  ReasoningRow,
  RichText,
  Stack,
  ToolCall,
  ToolFold,
  Transcript,
  UserBubble,
  WINDOW_SIZE,
  windowOf,
  type ReplyPicture,
  type TranscriptRowData,
} from "../../design/primitives";
import { UnknownSenderMessage, WithFiles } from "./AgentCards";
import { clockText, durationText } from "./format";
import type { ChatItem } from "./items";
import { announceOf, followOf, rowsOf, type Row } from "./rows";

// The transcript of a chat (UX11-22), for the Chat page and the Agent Dock: every kind of row of a conversation in
// one log. The person's question in a bubble with its files (the open page is sent in the background and never printed); the reasoning, closed; tool calls, two
// or more in a row folded in one; a message to another agent as a card; a notice; the answer as Markdown with Copy
// and its line; a failure with Retry and Switch harness.

export interface ChatTranscriptProps {
  items: readonly ChatItem[];
  /** Who answers: the agent's name. */
  author: string;
  now: Date;
  /** Go to a page a link, a chip or "Open <agent>'s chat" names. */
  onNavigate?: ((address: string) => void) | undefined;
  onRetry?: (() => void) | undefined;
  onSwitchHarness?: (() => void) | undefined;
  /** "Use as the agent's default" on the row of a harness that was switched. */
  onDefaultHarness?: ((harness: string, model: string) => void) | undefined;
  /** An answer is streaming. */
  busy?: boolean | undefined;
  head?: ReactNode;
  tail?: ReactNode;
  empty?: ReactNode;
  label?: string | undefined;
  openAway?: boolean | undefined;
  /** The agents, for their pictures on the two ends of a message between them. */
  bots?: readonly ChatBotChoice[] | undefined;
  /** The pictures the answers name; left out, each one says "Picture not available". */
  pictures?: readonly ReplyPicture[] | undefined;
}

function Call({ item }: { item: Extract<ChatItem, { kind: "tool" }> }) {
  return <ToolCall kind={item.tool} title={item.title} status={item.status} duration={item.ms === null ? undefined : durationText(item.ms)} input={item.input} output={item.output} error={item.error} />;
}

function Item({ item, props }: { item: ChatItem; props: ChatTranscriptProps }) {
  const { author, onNavigate } = props;
  switch (item.kind) {
    case "user":
      return (
        <UserBubble label={`You, ${clockText(item.at)}`} queued={item.queued} files={item.files}>
          {item.text}
        </UserBubble>
      );
    case "assistant": {
      const done = !item.streaming && !item.muted;
      return (
        <OutputMessage label={item.streaming ? `${author}, now` : item.muted ? `${author}, stopped` : author} streaming={item.streaming} copy={done ? item.text : undefined} meta={done ? item.line : undefined}>
          <RichText text={item.text} onOpen={onNavigate} muted={item.muted} pictures={props.pictures} />
        </OutputMessage>
      );
    }
    case "reasoning":
      return <ReasoningRow streaming={item.state === "streaming"} seconds={item.seconds} text={item.text} />;
    case "tool":
      return <Call item={item} />;
    case "agent": {
      const from = props.bots?.find((bot) => bot.id === item.from.id);
      const to = props.bots?.find((bot) => bot.id === item.to.id);
      const shown = {
        from: item.from.name,
        to: item.to.name,
        fromArt: from?.avatar,
        toArt: to?.avatar,
        fromSrc: from?.picture ?? undefined,
        toSrc: to?.picture ?? undefined,
        incoming: item.direction === "incoming",
        text: item.text,
        status: item.state,
      };
      const card =
        item.chat_url === null ? (
          <UnknownSenderMessage {...shown} />
        ) : (
          <AgentMessage {...shown} address={item.chat_url} other={item.direction === "incoming" ? item.from.name : item.to.name} onOpen={onNavigate} />
        );
      return item.files ? <WithFiles files={item.files}>{card}</WithFiles> : card;
    }
    case "notice": {
      const pick = item.makeDefault;
      const choose = props.onDefaultHarness;
      return (
        <NoticeLine command={item.command} action={pick && choose ? { label: "Use as the agent's default", onPress: () => choose(pick.harness, pick.model) } : undefined}>
          {item.text}
        </NoticeLine>
      );
    }
    case "error":
      return <ErrorRow reason={item.reason} onRetry={item.retryable ? props.onRetry : undefined} onSwitch={item.switchable ? props.onSwitchHarness : undefined} />;
  }
}

function nodeOf(row: Row, props: ChatTranscriptProps): TranscriptRowData {
  if (row.kind === "tools") {
    return {
      id: row.id,
      day: row.day,
      node: (
        <ToolFold count={row.calls.length} failed={row.failed} defaultOpen={row.running}>
          {row.calls.map((call) => (
            <Call key={call.id} item={call} />
          ))}
        </ToolFold>
      ),
    };
  }
  return { id: row.id, day: row.day, node: <Item item={row.item} props={props} /> };
}

/** The rows of a transcript as the log draws them. */
export function transcriptRows(props: ChatTranscriptProps): TranscriptRowData[] {
  return rowsOf(props.items, props.now).map((row) => nodeOf(row, props));
}

/** The Chat page's log: it scrolls itself, draws the newest 60 rows with "Show 60 earlier", and offers "Jump to latest". */
export function ChatTranscript(props: ChatTranscriptProps) {
  const { items, author } = props;
  return (
    <Transcript
      label={props.label ?? `Messages with ${author}`}
      rows={transcriptRows(props)}
      follow={followOf(items)}
      busy={props.busy}
      announce={announceOf(items, author)}
      head={props.head}
      tail={props.tail}
      empty={props.empty}
      openAway={props.openAway}
    />
  );
}

/** The same rows inside a log that scrolls them already (the Agent Dock's): the newest 60, "Show 60 earlier" for the rest. */
export function TranscriptRows(props: ChatTranscriptProps & { windowSize?: number | undefined }) {
  const [extra, setExtra] = useState(0);
  const rows = transcriptRows(props);
  const shown = windowOf(rows.length, extra, props.windowSize ?? WINDOW_SIZE);
  return (
    <>
      {shown.hidden > 0 ? (
        <Stack direction="row" justify="center">
          <Button size="sm" variant="ghost" label={`Show ${shown.step} earlier`} onPress={() => setExtra(extra + shown.step)} />
        </Stack>
      ) : null}
      {rows.length === 0 ? props.empty : null}
      {rows.slice(shown.from).map((row) => (
        <Stack key={row.id} gap={3}>
          {row.day ? <DaySeparator label={row.day} /> : null}
          {row.node}
        </Stack>
      ))}
    </>
  );
}
