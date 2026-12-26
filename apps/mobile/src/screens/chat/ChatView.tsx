import type { ScreenState } from "../../design/contract/common";
import type { ChatSession, ChatView as ChatData } from "../../design/contract/chat";
import { Badge, Button, ChatLayout, Menu, Notice, Skeleton } from "../../design/primitives";
import { ChatDialogs, type ChatDialogHandlers } from "./ChatDialogs";
import { Footer, Messages, type ConversationHandlers, type ConversationProps } from "./Conversation";
import { turnOf, type ChatUi } from "./chat";
import { botName, isRunning } from "./format";

// One open chat: the conversation in a centred column with the composer under it. The list it was opened from is
// `screens/chats`, and a new one is NewChat.

export interface ChatHandlers extends ConversationHandlers {
  onRetry: () => void;
  onRename: () => void;
  onDelete: () => void;
  onOpenSchedule: (session: ChatSession) => void;
}

export interface ChatViewProps {
  state: ScreenState<ChatData>;
  ui: ChatUi;
  handlers: ChatHandlers;
  dialog: ChatDialogHandlers;
  /** The way back to the list of chats; left out where the list is beside it. */
  onBack?: (() => void) | undefined;
}

export function ChatView({ state, ui, handlers, dialog, onBack }: ChatViewProps) {
  const data = state.data;
  const dialogs = <ChatDialogs dialog={ui.dialog} handlers={dialog} />;
  const back = onBack ? { label: "Chats", onPress: onBack } : undefined;

  if (state.status === "loading") {
    return (
      <ChatLayout title="Chat" back={back}>
        <Skeleton label="Loading the messages" slow={state.slow} shape="chat" />
      </ChatLayout>
    );
  }
  const active = data?.active ?? null;
  if (data === null || active === null) {
    return (
      <ChatLayout title="Chat" back={back}>
        <Notice tone="danger" title="The chat did not open" action={{ label: "Try again", onPress: handlers.onRetry }}>
          {state.error?.message ?? "The PC did not answer."}
        </Notice>
      </ChatLayout>
    );
  }

  const shown = active.session;
  const refreshFailed = state.stale && state.error !== null;
  const turn = turnOf(data, ui.local);
  const running = isRunning(turn);
  const conversation: ConversationProps = { ...handlers, data, active, ui, turn, elsewhere: null, context: null };
  const bot = data.bots.find((entry) => entry.id === shown.bot_id);
  const badges = (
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
  );
  const hasBadges = shown.home || shown.schedule_id !== null || bot?.enabled === false;
  const actions = (
    <Menu
      label="Chat actions"
      icon="more"
      iconOnly
      look="ghost"
      align="end"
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
              disabled: active.session.home === true || running,
              detail: active.session.home ? "Home is always kept. Renew it from the bot's settings." : undefined,
            },
          ],
        },
      ]}
      onPick={(id) => (id === "rename" ? handlers.onRename() : handlers.onDelete())}
    />
  );
  return (
    <>
      <ChatLayout
        back={back}
        title={botName(data.bots, shown.bot_id)}
        subtitle={shown.title}
        badges={hasBadges ? badges : undefined}
        actions={actions}
        banner={
          refreshFailed ? (
            <Notice tone="warning" title="The chat could not be refreshed" action={{ label: "Try again", onPress: handlers.onRetry }}>
              {state.error?.message}
            </Notice>
          ) : undefined
        }
        log
        footer={<Footer {...conversation} />}
        follow={`${active.session.id}:${active.messages.length}:${turn.state}:${turn.text.length}`}
      >
        <Messages {...conversation} />
      </ChatLayout>
      {dialogs}
    </>
  );
}
