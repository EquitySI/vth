import { useState } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { ChatSession } from "../../design/contract/chat";
import { own } from "../../design/i18n";
import { Avatar, Badge, Button, ChatLayout, Menu, Notice, SessionSwitch, Skeleton } from "../../design/primitives";
import { ChatDialogs, type ChatDialogHandlers } from "./ChatDialogs";
import { Footer, Messages, isRunning, type ConversationProps } from "./Conversation";
import type { ChatDialog } from "./chat";
import type { OpenChat } from "./client";
import { botName } from "./format";

// One open chat (S-24, Spec 16 section 18.24): who answers with the chat's title under it, the conversation, and the message box.
// The title opens the sheet that switches the chat.

export interface ChatViewHandlers {
  onReload: () => void;
  /** Opens the sheet with the other chats; left out until they are known. */
  onSwitchChat?: (() => void) | undefined;
  onNew: () => void;
  onRename: () => void;
  onDelete: () => void;
  onRenew: () => void;
  onCopy: () => void;
  onOpenSchedule: (session: ChatSession) => void;
}

export interface ChatViewProps extends Omit<ConversationProps, "data"> {
  state: ScreenState<OpenChat>;
  /** What the list knows of the chat before it is read. */
  known: { title: string; agent: string } | null;
  handlers: ChatViewHandlers;
  dialog: ChatDialog | null;
  dialogHandlers: ChatDialogHandlers;
  /** The way back to the list of chats; left out where the list is beside it. */
  onBack?: (() => void) | undefined;
}

export function ChatView({ state, known, handlers, dialog, dialogHandlers, onBack, ...conversation }: ChatViewProps) {
  const [switching, setSwitching] = useState(0);
  const { data } = state;
  const { live, entry } = conversation;
  const back = onBack ? { label: "Chats", onPress: onBack } : undefined;
  const switcher = (title: string) => (handlers.onSwitchChat ? <SessionSwitch title={title} label="Switch chat" onPress={handlers.onSwitchChat} /> : undefined);

  if (data === null) {
    return (
      <ChatLayout title={known?.agent ? own(known.agent) : "Chat"} back={back} subtitle={known ? switcher(known.title) : undefined}>
        {state.status === "loading" ? (
          <Skeleton label="Loading the messages" slow={state.slow} shape="chat" />
        ) : (
          <Notice tone="danger" title="The chat did not open" action={{ label: "Try again", onPress: handlers.onReload }}>
            {state.error?.message ?? "The PC did not answer."}
          </Notice>
        )}
      </ChatLayout>
    );
  }

  const { session, bots } = data;
  const name = botName(bots, session.bot_id);
  const agent = bots.find((bot) => bot.id === session.bot_id);
  const off = agent?.enabled === false;
  const running = isRunning(live);
  const badges =
    session.schedule_id !== null || off ? (
      <>
        {session.schedule_id !== null ? (
          <>
            <Badge label="Scheduled" quiet />
            {session.bot_id === null ? null : <Button size="sm" variant="link" label="Open schedule" context={session.schedule_id} onPress={() => handlers.onOpenSchedule(session)} />}
          </>
        ) : null}
        {off ? <Badge label="Agent off" tone="muted" quiet /> : null}
      </>
    ) : undefined;
  const picks: Record<string, () => void> = { renew: handlers.onRenew, rename: handlers.onRename, copy: handlers.onCopy, delete: handlers.onDelete };
  const actions = (
    <>
      <Button variant="ghost" icon="plus" label="New chat" iconOnly onPress={handlers.onNew} />
      <Menu
        label="Chat actions"
        icon="more"
        iconOnly
        look="ghost"
        align="end"
        groups={[
          {
            id: "chat",
            items: session.home
              ? [{ id: "renew", label: "Renew Home", icon: "refresh", disabled: running, detail: "Starts Home again. It is never renamed or deleted." }]
              : [
                  { id: "rename", label: "Rename chat", icon: "edit" },
                  { id: "copy", label: "Copy address", icon: "copy" },
                  { id: "delete", label: "Delete chat", icon: "trash", danger: true, disabled: running },
                ],
          },
        ]}
        onPick={(id) => picks[id]?.()}
      />
    </>
  );
  return (
    <>
      <ChatLayout
        back={back}
        lead={<Avatar name={name} size={40} art={agent?.avatar} status={running || entry?.state === "working" ? "replying" : off ? "off" : undefined} />}
        title={agent ? own(name) : name}
        subtitle={switcher(session.title)}
        badges={badges}
        actions={actions}
        bare
        banner={
          state.stale && state.error ? (
            <Notice tone="warning" title="The chat could not be refreshed" action={{ label: "Try again", onPress: handlers.onReload }}>
              {state.error.message}
            </Notice>
          ) : undefined
        }
        footer={<Footer {...conversation} data={data} switching={switching} />}
      >
        <Messages {...conversation} data={data} onSwitch={() => setSwitching(switching + 1)} />
      </ChatLayout>
      <ChatDialogs dialog={dialog} handlers={dialogHandlers} />
    </>
  );
}
