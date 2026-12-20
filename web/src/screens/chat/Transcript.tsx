import { useState, type ReactNode } from "react";
import type { ChatContext } from "../../design/contract/chat";
import {
  AgentMessage,
  Button,
  ContextChip,
  DaySeparator,
  Disclosure,
  ErrorRow,
  NoticeLine,
  OutputMessage,
  ReasoningRow,
  RichText,
  Stack,
  Text,
  ToolCall,
  ToolFold,
  Transcript,
  UserBubble,
  UserMessage,
  WINDOW_SIZE,
  windowOf,
  type TranscriptRowData,
} from "../../design/primitives";
import { formatCount, plural } from "../shared/format";
import { NBSP, clockText } from "./format";
import type { ChatItem } from "./items";
import { announceOf, followOf, rowsOf, type Row } from "./rows";

// The transcript of a chat (UX11-22), for the Chat page and the Agent Dock: every kind of row of a conversation in
// one log. The person's question in a bubble with the page that went with it; the reasoning, closed; tool calls, two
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
  /** An answer is streaming. */
  busy?: boolean | undefined;
  head?: ReactNode;
  tail?: ReactNode;
  empty?: ReactNode;
  label?: string | undefined;
  openAway?: boolean | undefined;
  /** The question whose sent context is drawn open. */
  openSent?: string | undefined;
  /** What the PC adds under an answer (the Eval Delta card); the screen itself draws nothing here. */
  after?: ((message: { id: string; role: "user" | "assistant" }) => ReactNode) | undefined;
}

/** "420 bytes to claude · nothing redacted": what left the computer with the message. */
export function sentLine(context: ChatContext): string {
  const redacted = context.redacted === 0 ? "nothing redacted" : `${plural(context.redacted, "value")} redacted`;
  const cut = context.truncated ? " · cut short to fit" : "";
  return `${formatCount(context.bytes)}${NBSP}bytes to ${context.sent_to ?? "the agent"} · ${redacted}${cut}`;
}

function Sent({ context, onNavigate, open }: { context: ChatContext; onNavigate: ChatTranscriptProps["onNavigate"]; open: boolean }) {
  return (
    <Stack direction="row" gap={3} align="start" justify="end" wrap>
      {context.bytes > 0 ? (
        <Disclosure label="What was sent" defaultOpen={open}>
          <Text size="sm" tone="muted">
            {sentLine(context)}
          </Text>
          {context.summary.map((line) => (
            <Text key={line} size="sm" tone="muted">
              {line}
            </Text>
          ))}
        </Disclosure>
      ) : null}
      <ContextChip address={context.url} prefix="Sent with this message:" onOpen={onNavigate} />
    </Stack>
  );
}

function Call({ item }: { item: Extract<ChatItem, { kind: "tool" }> }) {
  return <ToolCall kind={item.tool} title={item.title} status={item.status} input={item.input} output={item.output} error={item.error} />;
}

function Item({ item, props }: { item: ChatItem; props: ChatTranscriptProps }) {
  const { author, onNavigate } = props;
  switch (item.kind) {
    case "user": {
      const bubble = (
        <UserBubble label={`You, ${clockText(item.at)}`} queued={item.queued}>
          {item.text}
        </UserBubble>
      );
      if (!item.context) return bubble;
      const sent = <Sent context={item.context} onNavigate={onNavigate} open={props.openSent === item.id} />;
      // What went with the message belongs to it; a queued one keeps its Queued chip and shows it just above.
      return item.queued ? (
        <Stack gap={2}>
          {sent}
          {bubble}
        </Stack>
      ) : (
        <UserMessage label={`You, ${clockText(item.at)}`} above={sent}>
          {item.text}
        </UserMessage>
      );
    }
    case "assistant": {
      const done = !item.streaming && !item.muted;
      const output = (
        <OutputMessage label={item.streaming ? `${author}, now` : item.muted ? `${author}, stopped` : author} streaming={item.streaming} copy={done ? item.text : undefined} meta={done ? item.line : undefined}>
          <RichText text={item.text} onOpen={onNavigate} muted={item.muted} />
        </OutputMessage>
      );
      const below = done ? (props.after?.({ id: item.id, role: "assistant" }) ?? null) : null;
      return below ? (
        <Stack gap={3}>
          {output}
          {below}
        </Stack>
      ) : (
        output
      );
    }
    case "reasoning":
      return <ReasoningRow streaming={item.state === "streaming"} seconds={item.seconds} text={item.text} />;
    case "tool":
      return <Call item={item} />;
    case "agent":
      return (
        <AgentMessage
          from={item.from.name}
          to={item.to.name}
          incoming={item.direction === "incoming"}
          text={item.text}
          status={item.state}
          address={item.chat_url}
          other={item.direction === "incoming" ? item.from.name : item.to.name}
          onOpen={onNavigate}
        />
      );
    case "notice":
      return <NoticeLine command={item.command}>{item.text}</NoticeLine>;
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
