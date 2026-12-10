import type { ScreenState } from "../../design/contract/common";
import type { ChatSession, ChatView as ChatData } from "../../design/contract/chat";
import { Badge, Button, ChatLayout, EmptyState, Menu, Notice, Select, Skeleton, Text, useDevice } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { ChatDialogs, type ChatDialogHandlers } from "./ChatDialogs";
import { Footer, Messages, type ConversationHandlers, type ConversationProps } from "./Conversation";
import { runningElsewhere, turnOf, type ChatUi } from "./chat";
import { botName, isRunning } from "./format";
import { sessionPicker } from "./pickers";

// S-24: Chat (Spec 16 section 18.24). One conversation in a centred column with the composer under it. On the PC the
// chats are a dropdown in the header, grouped by bot, whose search looks through the messages. The phone and tablet
// have them as a list (ChatSessions) with its add button, so their header only names the open chat.

export interface ChatHandlers extends ConversationHandlers {
  onRetry: () => void;
  onSearch: (query: string) => void;
  onNew: () => void;
  onRename: () => void;
  onDelete: () => void;
  onOpenSchedule: (session: ChatSession) => void;
}

/** What is drawn open from the start: the session dropdown, the Attach menu, what a message sent. */
export interface ChatOpen {
  sessions?: boolean | undefined;
  add?: boolean | undefined;
  sent?: string | undefined;
}

export interface ChatViewProps {
  state: ScreenState<ChatData>;
  ui: ChatUi;
  /** The chat in the address; null shows the newest. */
  selected: string | null;
  /** The page in the address, attached to the next message. */
  context: string | null;
  handlers: ChatHandlers;
  dialog: ChatDialogHandlers;
  open?: ChatOpen | undefined;
  engines?: Readonly<Record<string, string>> | undefined;
  /** A phone's way back to the list of chats. */
  onBack?: (() => void) | undefined;
  /** What the PC adds under a message of the open chat. */
  after?: ConversationProps["after"];
}

export function ChatView({ state, ui, selected, context, handlers, dialog, open, engines, onBack, after }: ChatViewProps) {
  const { platform } = useDevice();
  const now = useNow();
  const data = state.data;
  const dialogs = <ChatDialogs dialog={ui.dialog} bots={data?.bots ?? []} engines={engines} handlers={dialog} />;
  const back = onBack ? { label: "Chats", onPress: onBack } : undefined;

  if (state.status === "loading") {
    return (
      <ChatLayout title="Chat" back={back}>
        <Skeleton label="Loading the chats" rows={6} slow={state.slow} />
      </ChatLayout>
    );
  }
  if (data === null) {
    return (
      <ChatLayout title="Chat" back={back}>
        <Notice tone="danger" title="The chats did not load" action={{ label: "Try again", onPress: handlers.onRetry }}>
          {state.error?.message ?? "The PC did not answer."}
        </Notice>
      </ChatLayout>
    );
  }
  if (state.status === "empty") {
    return (
      <>
        <ChatLayout title="Chat" back={back}>
          <EmptyState icon="message" title="No conversations yet" headingLevel={2} action={{ label: "New chat", onPress: handlers.onNew }}>
            Ask anything. A chat can be with a bot or with the harness alone.
          </EmptyState>
        </ChatLayout>
        {dialogs}
      </>
    );
  }

  const opening = selected !== null && data.active?.session.id !== selected;
  const shownId = opening ? selected : (data.active?.session.id ?? null);
  const shown = data.sessions.find((session) => session.id === shownId) ?? null;
  const refreshFailed = state.stale && state.error !== null;
  const found = sessionPicker(ui, data.sessions, data.bots, now);
  const picker = (
    <Select
      bare
      label="Chat"
      value={shownId ?? ""}
      options={found.options}
      placeholder={shown?.title ?? "Pick a chat"}
      onChange={handlers.onOpen}
      search={{ query: ui.query, onQuery: handlers.onSearch, note: found.note, empty: found.empty }}
      defaultOpen={open?.sessions}
    />
  );

  const active = opening ? null : data.active;
  const turn = active ? turnOf(data, ui.local) : null;
  const running = turn !== null && isRunning(turn);
  const conversation: ConversationProps | null =
    active && turn
      ? { ...handlers, data, active, ui, turn, elsewhere: runningElsewhere(data, ui.local), context, open, after }
      : null;
  const bot = data.bots.find((entry) => entry.id === shown?.bot_id);
  const badges = shown ? (
    <>
      {shown.home ? <Badge label="Home" quiet /> : null}
      {shown.schedule_id ? (
        <>
          <Badge label="Scheduled" quiet />
          <Button size="sm" variant="link" label="Open schedule" context={shown.schedule_id} onPress={() => handlers.onOpenSchedule(shown)} />
        </>
      ) : null}
      {bot && !bot.enabled ? <Badge label="Bot off" tone="muted" quiet /> : null}
    </>
  ) : null;
  const hasBadges = shown !== null && (shown.home || shown.schedule_id !== null || bot?.enabled === false);
  const app = platform === "app";
  const actions = (
    <>
      {app ? null : <Button size="sm" variant="secondary" icon="plus" label="New chat" popup="dialog" onPress={handlers.onNew} />}
      <Menu
        label="Chat actions"
        icon="more"
        iconOnly
        look="ghost"
        align="end"
        disabled={!active}
        groups={[
          {
            id: "chat",
            items: [
              { id: "rename", label: "Rename chat", icon: "edit" },
              {
                id: "delete",
                label: "Delete chat",
                icon: "trash",
                danger: true,
                disabled: active?.session.home === true || running,
                detail: active?.session.home ? "Home is always kept. Renew it from the bot's settings." : undefined,
              },
            ],
          },
        ]}
        onPick={(id) => (id === "rename" ? handlers.onRename() : handlers.onDelete())}
      />
    </>
  );
  return (
    <>
      <ChatLayout
        back={back}
        title={shown ? botName(data.bots, shown.bot_id) : "Chat"}
        picker={app ? undefined : picker}
        subtitle={app ? shown?.title : undefined}
        badges={hasBadges ? badges : undefined}
        actions={actions}
        banner={
          refreshFailed && !opening ? (
            <Notice tone="warning" title="The chats could not be refreshed" action={{ label: "Try again", onPress: handlers.onRetry }}>
              {state.error?.message}
            </Notice>
          ) : undefined
        }
        log={conversation !== null}
        footer={conversation ? <Footer {...conversation} /> : undefined}
        follow={active && turn ? `${active.session.id}:${active.messages.length}:${turn.state}:${turn.text.length}` : undefined}
      >
        {conversation ? (
          <Messages {...conversation} />
        ) : opening && !refreshFailed ? (
          <Skeleton label="Loading the messages" slow={state.slow} shape="chat" />
        ) : opening ? (
          <Notice tone="danger" title="The chat did not open" action={{ label: "Try again", onPress: handlers.onRetry }}>
            {state.error?.message}
          </Notice>
        ) : (
          <Text tone="muted" align="center">
            {app ? "Pick a chat from the list, or start a new one." : "Pick a chat above, or start a new one."}
          </Text>
        )}
      </ChatLayout>
      {dialogs}
    </>
  );
}
