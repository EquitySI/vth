import type { ScreenState } from "../../design/contract/common";
import type { ChatView as ChatData } from "../../design/contract/chat";
import { EmptyState, FloatingBar, GroupCard, GroupList, Icon, Monogram, Notice, Screen, Section, Skeleton, Text } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { plural } from "../shared/format";
import type { ChatUi } from "./chat";
import { shortAgo } from "./format";
import { sessionPicker } from "./pickers";

// The Chat view's list on the phone and tablet: the chats grouped by bot, the same order and the same search through
// the messages as the PC's dropdown, with the add button for a new one.

export interface ChatSessionsProps {
  state: ScreenState<ChatData>;
  ui: ChatUi;
  /** The open chat, when the list sits beside it. */
  current?: string | undefined;
  onRetry: () => void;
  onSearch: (query: string) => void;
  onNew: () => void;
  onOpen: (id: string) => void;
}

export function ChatSessions({ state, ui, current, onRetry, onSearch, onNew, onOpen }: ChatSessionsProps) {
  const now = useNow();
  const data = state.data;
  const screen = { title: "Chat", large: true, host: true, views: true } as const;
  if (state.status === "loading") {
    return (
      <Screen {...screen}>
        <GroupCard>
          <Skeleton label="Loading the chats" shape="grouped" rows={6} slow={state.slow} />
        </GroupCard>
      </Screen>
    );
  }
  if (data === null) {
    return (
      <Screen {...screen}>
        <Notice tone="danger" title="The chats did not load" action={{ label: "Try again", onPress: onRetry }}>
          {state.error?.message ?? "The PC did not answer."}
        </Notice>
      </Screen>
    );
  }
  const found = sessionPicker(ui, data.sessions, data.bots, now);
  const byId = new Map(data.sessions.map((session) => [session.id, session]));
  const groups = [...new Set(found.options.map((option) => option.group ?? ""))];
  return (
    <Screen
      {...screen}
      dock={<FloatingBar search={{ label: "Search chats", value: ui.query, onChange: onSearch }} add={{ label: "New chat", onPress: onNew }} />}
    >
      {state.stale && state.error ? (
        <Notice tone="warning" title="The chats could not be refreshed" action={{ label: "Try again", onPress: onRetry }}>
          {state.error.message}
        </Notice>
      ) : null}
      {state.status === "empty" ? (
        <EmptyState icon="message" title="No conversations yet" headingLevel={2}>
          Ask anything. A chat can be with a bot or with the harness alone.
        </EmptyState>
      ) : null}
      {found.note ? (
        <Text size="sm" tone="muted" announce>
          {found.note}
        </Text>
      ) : null}
      {found.empty ? <Text tone="muted">{found.empty}</Text> : null}
      {groups.map((group) => {
        const options = found.options.filter((option) => (option.group ?? "") === group);
        return (
          <Section key={group} label={group} count={options.length}>
            <GroupList
              label={group}
              rows={options.map((option) => {
                const session = byId.get(option.value);
                const bot = data.bots.find((entry) => entry.id === session?.bot_id);
                return {
                  id: option.value,
                  lead: bot ? <Monogram name={bot.name} /> : <Icon name="message" size={22} />,
                  title: option.label,
                  second: option.detail ?? (session ? plural(session.message_count, "message") : undefined),
                  meta: session && ((session.home && session.title !== "Home") || session.schedule_id) ? (session.home ? "Home" : "Scheduled") : undefined,
                  time: session ? shortAgo(session.updated_at, now) : option.hint,
                  current: option.value === current,
                  onPress: () => onOpen(option.value),
                  openLabel: "Open this chat",
                };
              })}
            />
          </Section>
        );
      })}
    </Screen>
  );
}
