import type { ReactNode } from "react";
import type { ChatContext } from "../../design/contract/chat";
import { ContextChip, DaySeparator, Disclosure, ReplyMessage, RichText, Stack, Text, UserMessage } from "../../design/primitives";
import { formatCount, plural } from "../shared/format";
import { NBSP, clockText, dayLabel, receiptText, sameDay, type TurnReceipt } from "./format";

// The messages of a conversation, for the Chat page and the Bot Dock: the person's in a bubble with the page that
// went with it, the bot's as plain text with its time (and, for a turn this window streamed, how long it took and
// what it used), and a separator where the day changes.

export interface TranscriptMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  created_at: string;
  context: ChatContext | null;
}

export interface TranscriptProps {
  messages: readonly TranscriptMessage[];
  /** Who answers. */
  author: string;
  now: Date;
  /** Go to a page a chip or a reply names. */
  onNavigate?: ((address: string) => void) | undefined;
  /** The turns this window streamed, by the reply's id. */
  receipts?: Readonly<Record<string, TurnReceipt>> | undefined;
  /** The message whose sent context is drawn open. */
  openSent?: string | undefined;
  /** What the PC adds under a message (the Eval Delta card under a reply); the screen itself draws nothing here. */
  after?: ((message: TranscriptMessage) => ReactNode) | undefined;
}

/** "420 bytes to claude · nothing redacted": what left the computer with the message. */
export function sentLine(context: ChatContext): string {
  const redacted = context.redacted === 0 ? "nothing redacted" : `${plural(context.redacted, "value")} redacted`;
  const cut = context.truncated ? " · cut short to fit" : "";
  return `${formatCount(context.bytes)}${NBSP}bytes to ${context.sent_to ?? "the bot"} · ${redacted}${cut}`;
}

function Sent({ context, onNavigate, open }: { context: ChatContext; onNavigate: TranscriptProps["onNavigate"]; open: boolean }) {
  return (
    <Stack direction="row" gap={3} align="start" justify="end" wrap>
      {context.bytes > 0 ? (
        <Disclosure summary="What was sent" defaultOpen={open}>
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

function Message({ message, props }: { message: TranscriptMessage; props: TranscriptProps }) {
  const time = clockText(message.created_at);
  if (message.role === "user") {
    return (
      <UserMessage
        label={`You, ${time}`}
        above={message.context ? <Sent context={message.context} onNavigate={props.onNavigate} open={props.openSent === message.id} /> : null}
      >
        {message.content}
      </UserMessage>
    );
  }
  const receipt = props.receipts?.[message.id];
  return (
    <ReplyMessage label={`${props.author}, ${time}`} time={receipt ? `${time} · ${receiptText(receipt)}` : time} copy={message.content}>
      <RichText text={message.content} onOpen={props.onNavigate} />
    </ReplyMessage>
  );
}

export function Transcript(props: TranscriptProps) {
  const { messages, now } = props;
  return (
    <>
      {messages.map((message, at) => {
        const before = messages[at - 1];
        const newDay = !before || !sameDay(before.created_at, message.created_at);
        return (
          <Stack key={message.id} gap={3}>
            {newDay ? <DaySeparator label={dayLabel(message.created_at, now)} /> : null}
            <Message message={message} props={props} />
            {props.after?.(message) ?? null}
          </Stack>
        );
      })}
    </>
  );
}
