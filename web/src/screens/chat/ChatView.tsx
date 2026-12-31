import { useState, type ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { ChatSession, ChatView as ChatData } from "../../design/contract/chat";
import { Avatar, Badge, Button, EmptyState, Menu, Notice, Select, SessionSwitch, SessionTabs, Skeleton, Text, useDevice, type MenuGroup } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { AppChatSwitch, type SwitchStep } from "./AppChatSwitch";
import { ChatDialogs, type ChatDialogHandlers } from "./ChatDialogs";
import { ChatFrame } from "./ChatFrame";
import { Footer, Messages, type ConversationHandlers, type ConversationProps } from "./Conversation";
import { runningElsewhere, turnOf, type ChatUi } from "./chat";
import { chatAddress } from "./context";
import { botName, harnessText, isRunning } from "./format";
import { engineOf, sessionPicker } from "./pickers";
import type { ScopedView } from "./client";
import { NoHarness } from "./NoHarness";
import { harnessNameIn } from "./providers";
import { tabsOf } from "./tabs";

// S-24: Chat (Spec 16 section 18.24, UX11-22). One conversation in a centred column with the composer under it. The
// header has the agent's avatar and name, the harness and model that answer, and the actions (Renew Home on Home). On
// the PC the agent's sessions are tabs under it: Home first and pinned, the newest after, New session (Renew Home, or a
// session with a harness) and All chats, a dropdown grouped by agent whose search looks through the messages. Below
// 1024 px there are no tabs: the header names the open session, and pressing it opens the sheet that switches it.

export interface ChatHandlers extends ConversationHandlers {
  onRetry: () => void;
  onSearch: (query: string) => void;
  onNew: () => void;
  onRename: () => void;
  onDelete: () => void;
  onOpenSchedule: (session: ChatSession) => void;
  /** Renew the agent's Home: it asks first. Left out, Renew Home is not offered. */
  onRenew?: ((home: ChatSession) => void) | undefined;
  /** A new session of the open agent (or a plain chat) with this harness. Left out, New session lists no harness. */
  onNewSession?: ((harness: string) => Promise<unknown>) | undefined;
  /** Copy the chat's address. */
  onCopy?: ((address: string) => void) | undefined;
}

/** What is drawn open from the start: All chats, the Attach menu; the transcript away from its end. */
export interface ChatOpen {
  sessions?: boolean | undefined;
  add?: boolean | undefined;
  away?: boolean | undefined;
}

export interface ChatViewProps {
  state: ScreenState<ChatData>;
  ui: ChatUi;
  /** The chat in the address; null shows the newest. */
  selected: string | null;
  /** The page in the address: what the Page context switch of the composer is about. */
  context: string | null;
  handlers: ChatHandlers;
  dialog: ChatDialogHandlers;
  open?: ChatOpen | undefined;
  /** The Sessions tab of an agent's page. */
  embedded?: boolean | undefined;
  /** A line above the message box that is no part of the transcript (`SessionNotice`). */
  notice?: ReactNode | undefined;
}

/** The New session menu: Renew Home (an agent's chat only), then a session with each harness, one that cannot answer off. */
export function newSessionGroups(data: Pick<ChatData, "harnesses">, home: ChatSession | null, renew: boolean): MenuGroup[] {
  return [
    ...(home && renew ? [{ id: "home", items: [{ id: "renew", label: "Renew Home session", icon: "refresh" as const, hint: "starts fresh" }] }] : []),
    {
      id: "with",
      label: "New session with",
      items: data.harnesses.map((harness) => ({
        id: `harness:${harness.name}`,
        label: harness.display_name,
        disabled: !harness.ready,
        detail: harness.ready ? undefined : (harness.reason ?? "Not ready"),
      })),
    },
  ];
}

export function ChatView({ state, ui, selected, context, handlers, dialog, open, embedded, notice }: ChatViewProps) {
  const [sheet, setSheet] = useState<SwitchStep | null>(null);
  const { platform } = useDevice();
  const now = useNow();
  const data = state.data;
  const dialogs = <ChatDialogs dialog={ui.dialog} bots={data?.bots ?? []} handlers={dialog} onNavigate={handlers.onNavigate} />;

  if (state.status === "loading") {
    return (
      <ChatFrame title="Chat" embedded={embedded}>
        <Skeleton label="Loading the chats" rows={6} slow={state.slow} />
      </ChatFrame>
    );
  }
  if (data === null) {
    return (
      <ChatFrame title="Chat" embedded={embedded}>
        <Notice tone="danger" title="The chats did not load" action={{ label: "Try again", onPress: handlers.onRetry }}>
          {state.error?.message ?? "The PC did not answer."}
        </Notice>
      </ChatFrame>
    );
  }
  if (state.status === "empty") {
    const none = (data as ScopedView).no_harness === true;
    return (
      <>
        <ChatFrame title="Chat" embedded={embedded}>
          <EmptyState icon="message" title="No conversations yet" headingLevel={2} action={{ label: "New chat", onPress: handlers.onNew, ...(none ? { variant: "secondary" as const } : {}) }}>
            {none ? "A chat needs a harness plugin: it starts an AI program on this PC and passes your messages to it." : "Ask anything. A chat can be with an agent or with the harness alone."}
          </EmptyState>
          {none ? <NoHarness onNavigate={handlers.onNavigate} /> : null}
        </ChatFrame>
        {dialogs}
      </>
    );
  }

  const opening = selected !== null && data.active?.session.id !== selected;
  const shownId = opening ? selected : (data.active?.session.id ?? null);
  const shown = data.sessions.find((session) => session.id === shownId) ?? null;
  const refreshFailed = state.stale && state.error !== null;
  const found = sessionPicker(ui, data.sessions, data.bots, now);
  const app = platform === "app";
  const picker = (
    <Select
      bare
      label="All chats"
      value=""
      options={found.options}
      placeholder="All chats"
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
      ? { ...handlers, data, active, ui, turn, elsewhere: runningElsewhere(data, ui.local), context, open }
      : null;
  const bot = data.bots.find((entry) => entry.id === shown?.bot_id);
  const name = shown ? botName(data.bots, shown.bot_id) : "Chat";
  const label = shown ? harnessText(engineOf(shown, ui.engines), harnessNameIn(data.harnesses)) : null;
  const badges = shown ? (
    <>
      {shown.schedule_id ? (
        <>
          <Badge label="Scheduled" quiet />
          <Button size="sm" variant="link" label="Open schedule" context={shown.schedule_id} onPress={() => handlers.onOpenSchedule(shown)} />
        </>
      ) : null}
      {bot && !bot.enabled ? <Badge label="Agent off" tone="muted" quiet /> : null}
      {label && !app ? <Badge label={label} quiet /> : null}
    </>
  ) : null;
  const home = active?.session.home === true;
  // The agent's Home, wherever the open tab is: New session renews it.
  const agentHome = shown?.bot_id ? (data.sessions.find((session) => session.bot_id === shown.bot_id && session.home) ?? null) : null;
  const renew = handlers.onRenew;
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
            items: home
              ? renew
                ? [{ id: "renew", label: "Renew Home", icon: "refresh", detail: "Starts Home again. It is never renamed or deleted.", disabled: running }]
                : [{ id: "rename", label: "Rename chat", icon: "edit" }]
              : [
                  { id: "rename", label: "Rename chat", icon: "edit" },
                  ...(handlers.onCopy ? [{ id: "copy", label: "Copy address", icon: "copy" as const }] : []),
                  { id: "delete", label: "Delete chat", icon: "trash", danger: true, disabled: running },
                ],
          },
          ...(app ? [{ id: "other", items: [{ id: "new", label: "New chat with another agent...", icon: "plus" as const }] }] : []),
        ]}
        onPick={(id) => {
          if (id === "renew" && active) {
            renew?.(active.session);
          } else if (id === "rename") {
            handlers.onRename();
          } else if (id === "new") {
            handlers.onNew();
          } else if (id === "copy") {
            handlers.onCopy?.(chatAddress(active?.session.id ?? null, null));
          } else {
            handlers.onDelete();
          }
        }}
      />
    </>
  );
  const create = (
    <Menu
      label="New session"
      icon="plus"
      look="ghost"
      align="end"
      disabled={running}
      groups={newSessionGroups(data, agentHome, renew !== undefined)}
      onPick={(id) => {
        if (id === "renew" && agentHome) {
          renew?.(agentHome);
        } else if (id.startsWith("harness:")) {
          void handlers.onNewSession?.(id.slice("harness:".length));
        }
      }}
    />
  );
  const tabs = !app && shown ? tabsOf(data.sessions, shown) : [];
  const sessionTabs =
    tabs.length > 0 ? (
      <SessionTabs
        label={shown?.bot_id ? `Chats with ${name}` : "Plain chats"}
        tabs={tabs.map((tab) => ({ ...tab, busy: ui.local?.session === tab.id && ui.local !== null && isRunning(ui.local.turn) }))}
        active={shownId}
        onSelect={handlers.onOpen}
        create={create}
        more={picker}
      />
    ) : undefined;
  return (
    <>
      <ChatFrame
        embedded={embedded}
        title={name}
        lead={shown ? <Avatar name={name} size={28} art={bot?.avatar} src={bot?.picture ?? undefined} status={running ? "replying" : bot && !bot.enabled ? "off" : undefined} /> : undefined}
        subtitle={app && shown ? <SessionSwitch title={shown.title} label="Switch session" onPress={() => setSheet("list")} /> : undefined}
        badges={badges}
        actions={actions}
        tabs={sessionTabs ?? (app || shown ? undefined : picker)}
        banner={
          refreshFailed && !opening ? (
            <Notice tone="warning" title="The chats could not be refreshed" action={{ label: "Try again", onPress: handlers.onRetry }}>
              {state.error?.message}
            </Notice>
          ) : undefined
        }
        bare={conversation !== null}
        footer={
          conversation ? (
            <>
              {notice}
              <Footer {...conversation} />
            </>
          ) : undefined
        }
      >
        {conversation ? (
          <Messages key={conversation.active.session.id} {...conversation} />
        ) : opening && !refreshFailed ? (
          <Skeleton label="Loading the messages" slow={state.slow} shape="chat" />
        ) : opening ? (
          <Notice tone="danger" title="The chat did not open" action={{ label: "Try again", onPress: handlers.onRetry }}>
            {state.error?.message}
          </Notice>
        ) : (
          <Text tone="muted" align="center">
            Pick a chat from All chats, or start a new one.
          </Text>
        )}
      </ChatFrame>
      {dialogs}
      {app && sheet && shown ? (
        <AppChatSwitch
          data={data}
          shown={shown}
          ui={ui}
          running={running}
          step={sheet}
          onStep={setSheet}
          onClose={() => setSheet(null)}
          onSearch={handlers.onSearch}
          onOpen={handlers.onOpen}
          onNewSession={(harness) => handlers.onNewSession?.(harness) ?? Promise.resolve()}
          onRenew={agentHome && renew ? () => renew(agentHome) : undefined}
        />
      ) : null}
    </>
  );
}
