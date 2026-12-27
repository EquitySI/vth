import { Fragment, type ReactNode } from "react";
import type { Alert } from "../../design/contract/alerts";
import type { FeedCardId } from "../../design/contract/appPrefs";
import { type ChatEntry, type ChatList, type ChatWork } from "../../design/contract/chatList";
import type { ScreenState } from "../../design/contract/common";
import type { Computer } from "../../design/contract/computers";
import type { LiveAccount } from "../../design/contract/overview";
import { own } from "../../design/i18n";
import { alertLine } from "../../features/alerts/words";
import { Button, Columns, Dot, FloatingBar, GroupCard, GroupList, Inline, NeedsBell, Notice, PaneHint, Parts, RowMark, Screen, Section, Skeleton, Stack, Text, WorkMark, useDevice, type GroupRow } from "../../design/primitives";
import { SEVERITY_ICON, SEVERITY_TONE, SEVERITY_WORD } from "../activity/facts";
import { COMPUTER_STATE, ROUTE_WORDS, workWords } from "../app-shell/computers";
import { usePlaceName } from "../app-shell/places";
import { shortAgo, titleText } from "../chat/format";
import { chatRow } from "../chats/chatRow";
import { WORK_WORD, lineOf, whoOf } from "../chats/chats";
import { ModeBadge, STATUS_WORD } from "../trading-shared/badges";
import { useAppPrefs } from "../shared/appPrefs";
import { useNow } from "../shared/clock";
import { NOT_PAIRED } from "../shared/refresh";
import { HaltedNotice, type HaltControls } from "../trading-shared/useHalt";
import { ACCOUNT_STATUS } from "../trading-shared/words";
import { StartSheet } from "./StartSheet";
import { agentLineRow } from "./agentLineRow";
import { agentLines } from "./agents";
import { CARD_ROWS, allFailed, isFirstDay, liveFirst, shownCards, splitCards, type FeedData, type StartUi } from "./feed";

// The Feed, where the phone and the tablet start (Spec 16 section 18.3): what waits for the person, new alerts, the live accounts
// with Halt, the agents, the chats at work and the computers. Each is a card of at most three rows with its count and See
// all, in the order the person chose in Settings. One card that cannot be read says so and the others stay. A landscape
// tablet has two columns. The only trading action is Halt, with the same question as on Live.

export interface FeedHandlers {
  /** An address of the app: See all, Settings, an alert. */
  onGo: (address: string) => void;
  onChat: (chat: ChatEntry) => void;
  onAgent: (id: string) => void;
  onComputer: (computer: Computer) => void;
  onRetry: (part: keyof FeedData | "all") => void;
  onStart: (ui: StartUi | null) => void;
  onNewChat: (draft?: string) => void;
  onPair: () => void;
}

export interface FeedViewProps {
  data: FeedData;
  /** The computer the app is on. */
  current: string | null;
  halt: HaltControls;
  /** The start sheet, when open. */
  start: StartUi | null;
  handlers: FeedHandlers;
}

/** One part of the Feed as a card: its rows, or how it is loading, failed or quiet. */
function Card<T>({ label, state, count, all, rows, quiet, loading, failed, onAll, onRetry }: {
  label: string;
  state: ScreenState<T>;
  count: (data: T) => number;
  /** Finishes the name of See all for a screen reader. */
  all: string;
  rows: (data: T) => GroupRow[];
  /** What it says when there is nothing. */
  quiet: string;
  loading: string;
  failed: string;
  onAll: () => void;
  onRetry: () => void;
}) {
  const { data } = state;
  const drawn = data ? rows(data) : [];
  return (
    <Section label={label} count={data ? count(data) : undefined} link={{ label: "See all", context: all, onPress: onAll }}>
      {state.status === "loading" ? (
        <Skeleton label={loading} shape="grouped" rows={2} slow={state.slow} />
      ) : !data ? (
        <Notice tone="danger" title={failed} action={{ label: "Try again", onPress: onRetry }}>
          {state.error?.message ?? "The computer did not answer."}
        </Notice>
      ) : drawn.length === 0 ? (
        <GroupCard>
          <Text tone="muted">{quiet}</Text>
        </GroupCard>
      ) : (
        <GroupList label={label} rows={drawn} />
      )}
    </Section>
  );
}

function needRow(chat: ChatEntry, now: Date, onOpen: (chat: ChatEntry) => void): GroupRow {
  return {
    id: chat.id,
    lead: <WorkMark state="waiting" label={WORK_WORD.waiting} />,
    title: lineOf(chat) ?? WORK_WORD.waiting,
    second: <Parts items={[titleText(chat.title), whoOf(chat)]} />,
    time: shortAgo(chat.updated_at, now),
    mark: <NeedsBell />,
    onPress: () => onOpen(chat),
  };
}

function alertRow(alert: Alert, now: Date, onOpen: (alert: Alert) => void): GroupRow {
  const tone = SEVERITY_TONE[alert.severity];
  return {
    id: alert.id,
    lead: <RowMark icon={SEVERITY_ICON[alert.severity]} tone={tone === "danger" || tone === "warning" ? tone : "info"} label={SEVERITY_WORD[alert.severity]} />,
    title: alert.subject,
    second: alertLine({ ...alert, title: alert.subject }) ?? SEVERITY_WORD[alert.severity],
    time: shortAgo(alert.time, now),
    mark: null,
    onPress: () => onOpen(alert),
  };
}

function accountRow(account: LiveAccount, onHaltAsk: (key: string) => void): GroupRow {
  return {
    id: account.key,
    title: account.key,
    mono: true,
    second: (
      <Inline>
        <Dot tone={ACCOUNT_STATUS[account.status].tone} label={STATUS_WORD[account.status]} />
        <ModeBadge environment={account.environment} />
      </Inline>
    ),
    // A halt only stops orders, so it is offered on every account that is not halted.
    action: account.status === "halted" ? undefined : <Button variant="danger" size="sm" icon="halt" label="Halt" context={account.key} popup="dialog" onPress={() => onHaltAsk(account.key)} />,
  };
}

function computerRow(computer: Computer, current: string | null, onOpen: (computer: Computer) => void): GroupRow {
  const { word, tone } = COMPUTER_STATE[computer.state];
  return {
    id: computer.id,
    // The line under the name has the word.
    lead: <Dot tone={tone} label="" bare />,
    slim: true,
    title: own(computer.name),
    second: <Parts items={[word, workWords(computer), computer.route ? ROUTE_WORDS[computer.route] : null]} />,
    checked: computer.id === current,
    openLabel: computer.state === "revoked" ? "Pair it again" : undefined,
    onPress: () => onOpen(computer),
  };
}

const inState = (list: ChatList, state: ChatWork): ChatEntry[] => list.items.filter((chat) => chat.state === state);

export function FeedView({ data, current, halt, start, handlers }: FeedViewProps) {
  const now = useNow();
  const { widthClass } = useDevice();
  const placeName = usePlaceName();
  const { prefs } = useAppPrefs();
  const { chats, agents, alerts, live, computers } = data;
  const first = isFirstDay(data);
  const shown = shownCards(prefs.feedCards, data);
  // On a first day the cards with nothing to say give way to what to do first.
  const cards = first ? shown.filter((id) => id === "agents" || id === "computers") : shown;
  const go = handlers.onGo;
  // This device has no key for the computer: the banner says it, with the way to pair again, and only the computers are left.
  const noKey = allFailed(data) && chats.error?.code === NOT_PAIRED;

  const card: Record<FeedCardId, () => ReactNode> = {
    waiting: () => (
      <Card
        label="Waiting for you"
        state={chats}
        count={(list) => inState(list, "waiting").length}
        all="that waits for you"
        rows={(list) => inState(list, "waiting").slice(0, CARD_ROWS).map((chat) => needRow(chat, now, handlers.onChat))}
        quiet="Nothing waits for you."
        loading="Loading what waits for you"
        failed="What waits for you did not load"
        onAll={() => go("/chat?show=waiting")}
        onRetry={() => handlers.onRetry("chats")}
      />
    ),
    alerts: () => (
      <Card
        label="Alerts"
        state={alerts}
        count={(list) => list.unread}
        all="alerts"
        rows={(list) => list.items.slice(0, CARD_ROWS).map((alert) => alertRow(alert, now, (one) => go(`/activity?alert=${encodeURIComponent(one.id)}`)))}
        quiet="No new alerts."
        loading="Loading the alerts"
        failed="The alerts did not load"
        onAll={() => go("/activity")}
        onRetry={() => handlers.onRetry("alerts")}
      />
    ),
    live: () => (
      <Stack gap={3}>
        <HaltedNotice halt={halt} />
        <Card
          label="Live accounts"
          state={live}
          count={(rows) => rows.length}
          all="live accounts"
          rows={(rows) => liveFirst(rows).slice(0, CARD_ROWS).map((account) => accountRow(account, halt.ask))}
          quiet="No account is connected."
          loading="Loading the accounts"
          failed="The accounts did not load"
          onAll={() => go("/live")}
          onRetry={() => handlers.onRetry("live")}
        />
      </Stack>
    ),
    agents: () => (
      <Card
        label="Agents"
        state={agents}
        count={(view) => view.items.length}
        all="agents"
        rows={(view) => agentLines(view, chats.data?.items ?? []).slice(0, CARD_ROWS).map((line) => agentLineRow(line, now, handlers.onAgent))}
        quiet="No agent yet."
        loading="Loading the agents"
        failed="The agents did not load"
        onAll={() => go("/agents")}
        onRetry={() => handlers.onRetry("agents")}
      />
    ),
    chats: () => (
      <Card
        label="Active chats"
        state={chats}
        count={(list) => inState(list, "working").length}
        all="chats"
        rows={(list) => inState(list, "working").slice(0, CARD_ROWS).map((chat) => chatRow(chat, now, { computer: false, onOpen: handlers.onChat }))}
        quiet="No chat is working now."
        loading="Loading the chats"
        failed="The chats did not load"
        onAll={() => go("/chat")}
        onRetry={() => handlers.onRetry("chats")}
      />
    ),
    computers: () => (
      <Card
        label="Computers"
        state={computers}
        count={(rows) => rows.length}
        all="computers"
        rows={(rows) => rows.slice(0, CARD_ROWS).map((computer) => computerRow(computer, current, handlers.onComputer))}
        quiet="No computer is paired."
        loading="Loading the paired computers"
        failed="The computers did not load"
        onAll={() => go("/computers")}
        onRetry={() => handlers.onRetry("computers")}
      />
    ),
  };
  const drawn = (ids: readonly FeedCardId[]) => (
    <Stack gap={3}>
      {ids.map((id) => (
        <Fragment key={id}>{card[id]()}</Fragment>
      ))}
    </Stack>
  );
  const [left, right] = splitCards(cards);

  const body = () => {
    if (noKey) {
      return cards.includes("computers") ? card.computers() : null;
    }
    if (allFailed(data)) {
      return (
        <Stack gap={4}>
          <Notice tone="danger" title="The Feed did not load" action={{ label: "Try again", onPress: () => handlers.onRetry("all") }}>
            {chats.error?.message ?? "The computer did not answer."}
          </Notice>
          {cards.includes("computers") ? card.computers() : null}
        </Stack>
      );
    }
    if (shown.length === 0) {
      return (
        <PaneHint icon="overview" title="Every card is hidden" action={{ label: "Choose cards", onPress: () => go("/settings/feed") }}>
          Settings has the cards of the Feed and their order.
        </PaneHint>
      );
    }
    return (
      <Stack gap={4}>
        {first ? (
          <>
            <PaneHint icon="sparkles" title="Nothing has happened yet" action={{ label: "New chat", onPress: () => handlers.onNewChat() }}>
              Ask your Chief of staff something. What needs you shows here.
            </PaneHint>
            <Button variant="secondary" fill icon="bot" label="Build your team" onPress={() => go("/agents")} />
          </>
        ) : null}
        {widthClass === "tabletWide" && cards.length > 1 ? <Columns ratio="1:1" main={drawn(left)} side={drawn(right)} /> : drawn(cards)}
      </Stack>
    );
  };

  return (
    <Screen
      title={placeName("feed")}
      large
      host
      aside={<Button variant="secondary" icon="settings" iconOnly label="Settings" onPress={() => go("/settings")} />}
      dock={
        noKey ? undefined : (
          <FloatingBar
            open={{ label: "Search or start new", onPress: () => handlers.onStart({ query: "", typing: true }) }}
            add={{ label: "Start new", onPress: () => handlers.onStart({ query: "", typing: false }) }}
          />
        )
      }
    >
      {body()}
      {halt.sheet(live.data?.find((account) => account.key === halt.model.key) ?? null)}
      {start ? (
        <StartSheet
          ui={start}
          chats={chats.data}
          agents={agents.data}
          loading={chats.status === "loading" || agents.status === "loading"}
          onQuery={(query) => handlers.onStart({ ...start, query })}
          onChat={handlers.onChat}
          onAgent={handlers.onAgent}
          onNewChat={handlers.onNewChat}
          onNewAgent={() => go("/agents?new=1")}
          onPair={handlers.onPair}
          onClose={() => handlers.onStart(null)}
        />
      ) : null}
    </Screen>
  );
}
