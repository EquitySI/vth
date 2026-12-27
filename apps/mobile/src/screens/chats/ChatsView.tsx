import type { ChatEntry, ChatList } from "../../design/contract/chatList";
import type { ScreenState } from "../../design/contract/common";
import { own } from "../../design/i18n";
import { Button, ChoiceSheet, FloatingBar, GroupList, Notice, PaneHint, Screen, Section, Skeleton, Stack, Text } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatAgo, formatCount } from "../shared/format";
import { chatRow } from "./chatRow";
import { CHATS_PAGE, CHAT_SHOWS, GROUP_LABEL, WORK_WORD, computersIn, isFiltered, pageOfChats, type ChatShow, type ChatsAction, type ChatsUi } from "./chats";

// The Chats list of the phone and the tablet (Spec 16 section 18.24): the chats of every agent in one list. What waits for the person
// comes first, then what works, then today's and the older ones. The search, the filters and New chat float at the bottom.
// On a tablet it is the list beside the open chat.

export interface ChatsViewProps {
  state: ScreenState<ChatList>;
  ui: ChatsUi;
  /** The paired computers; the ones the list itself knows of without it. */
  computers?: readonly { id: string; name: string }[] | undefined;
  /** The chat that is open beside the list. */
  current?: string | undefined;
  /** What happened while the list is open, read out once. */
  news?: string | undefined;
  onUi: (action: ChatsAction) => void;
  onRetry: () => void;
  onOpen: (chat: ChatEntry) => void;
  onNew: () => void;
}

const SHOW_WORD: Record<ChatShow, string> = { all: "All chats", ...WORK_WORD };
const EVERY = "all";

/** "office-server did not answer. Its chats are not in this list." */
function silentText(names: readonly string[]): string {
  return names.length === 1 ? `${names[0]} did not answer. Its chats are not in this list.` : `${names.join(", ")} did not answer. Their chats are not in this list.`;
}

export function ChatsView({ state, ui, computers, current, news, onUi, onRetry, onOpen, onNew }: ChatsViewProps) {
  const now = useNow();
  const { data } = state;
  const places = data ? (computers?.length ? computers : computersIn(data)) : [];
  const several = places.length > 1;
  const filtered = isFiltered(ui);
  const page = data ? pageOfChats(data, ui, now) : null;
  const silent = data?.silent.filter((computer) => ui.computer === null || computer.id === ui.computer) ?? [];
  const clear = () => onUi({ type: "clear" });

  const body = () => {
    if (state.status === "loading") {
      return <Skeleton label="Loading the chats" shape="grouped" rows={6} slow={state.slow} />;
    }
    if (!data || !page) {
      return (
        <Notice tone="danger" title="The chats did not load" action={{ label: "Try again", onPress: onRetry }}>
          {state.error?.message ?? "The computer did not answer."}
        </Notice>
      );
    }
    if (page.total === 0 && silent.length === 0) {
      return (
        <PaneHint icon="message" title="No chats yet" action={{ label: "New chat", onPress: onNew }}>
          Ask an agent something. Every chat with every agent is listed here.
        </PaneHint>
      );
    }
    return (
      <Stack gap={4}>
        {state.stale && state.error ? (
          <Notice tone="warning" title="The chats could not be refreshed" action={{ label: "Try again", onPress: onRetry }}>
            {`${state.error.message} Showing the list from ${formatAgo(state.fetched_at, now)}.`}
          </Notice>
        ) : null}
        {news ? <Text tone="muted" announce>{news}</Text> : null}
        {filtered && page.matched > 0 && page.matched < page.total ? (
          <Stack direction="row" align="center" justify="between" gap={3}>
            <Text tone="muted" announce>{`${formatCount(page.matched)} of ${formatCount(page.total)} chats`}</Text>
            <Button variant="ghost" icon="close" label="Clear filters" onPress={clear} />
          </Stack>
        ) : null}
        {page.matched === 0 ? (
          <PaneHint icon="search" title="No chat matches" action={{ label: "Clear filters", onPress: clear, variant: "secondary" }}>
            Change the search or the filters to see more chats.
          </PaneHint>
        ) : (
          page.groups.map((group) => (
            <Section key={group.id} label={GROUP_LABEL[group.id]} count={group.count}>
              <GroupList label={GROUP_LABEL[group.id]} rows={group.rows.map((chat) => chatRow(chat, now, { computer: several, current, onOpen }))} />
            </Section>
          ))
        )}
        {page.matched > page.drawn ? (
          <>
            <Text tone="muted" announce>{`Showing ${formatCount(page.drawn)} of ${formatCount(page.matched)} chats`}</Text>
            <Button variant="secondary" label={`Show ${Math.min(CHATS_PAGE, page.matched - page.drawn)} more`} onPress={() => onUi({ type: "more" })} />
          </>
        ) : null}
        {silent.length > 0 ? <Text tone="muted" size="sm">{silentText(silent.map((computer) => own(computer.name)))}</Text> : null}
      </Stack>
    );
  };

  // Each choice stands once there is data for it.
  const fields = [
    ...(several
      ? [
          {
            id: "computer",
            label: "Computer",
            value: ui.computer ?? EVERY,
            options: [{ value: EVERY, label: "All computers" }, ...places.map((computer) => ({ value: computer.id, label: own(computer.name) }))],
            onChange: (value: string) => onUi({ type: "computer", id: value === EVERY ? null : value }),
          },
        ]
      : []),
    ...(data?.states === false
      ? []
      : [
          {
            id: "show",
            label: "Show",
            value: ui.show,
            options: CHAT_SHOWS.map((value) => ({ value, label: SHOW_WORD[value] })),
            onChange: (value: string) => onUi({ type: "show", value: CHAT_SHOWS.find((show) => show === value) ?? "all" }),
          },
        ]),
  ];
  return (
    <Screen
      title="Chats"
      large
      host
      dock={
        <FloatingBar
          filter={fields.length > 0 ? { label: "Filter chats", on: filtered, onPress: () => onUi({ type: "sheet", open: true }) } : undefined}
          search={{ label: "Search chats", value: ui.query, onChange: (value) => onUi({ type: "query", value }) }}
          add={{ label: "New chat", onPress: onNew }}
        />
      }
    >
      {body()}
      {ui.sheet ? <ChoiceSheet title="Filter chats" fields={fields} clear={filtered ? clear : undefined} onClose={() => onUi({ type: "sheet", open: false })} /> : null}
    </Screen>
  );
}
