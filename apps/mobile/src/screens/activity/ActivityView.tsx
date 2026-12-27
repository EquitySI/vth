import type { ReactNode } from "react";
import type { ActivityItem, ActivityList } from "../../design/contract/activity";
import type { ScreenState } from "../../design/contract/common";
import { Badge, Button, Dot, GroupList, Inline, Notice, PaneHint, Parts, Screen, Section, Segmented, SideScroll, Skeleton, Stack, Text, type GroupRow } from "../../design/primitives";
import { usePlaceName } from "../app-shell/places";
import { BesideList } from "../shared/BesideList";
import { useNow } from "../shared/clock";
import { formatAgo } from "../shared/format";
import { ACTIVITY_PAGE, FILTERS, countLine, groupsOf, shownItems, whoOf, wordsOf, type ActivityFilter } from "./activity";

// Activity on the phone and the tablet: the computer's alerts and what the agents did or ask, in one list. What waits for the
// person is first. A tap opens one, over the list or beside it on a tablet on its side, and marks it read.

export interface ActivityViewProps {
  state: ScreenState<ActivityList>;
  filter: ActivityFilter;
  /** The open item: its row is marked. */
  open: string | null;
  detail?: ReactNode | undefined;
  /** The address asks for one that is not in the list. */
  gone?: boolean | undefined;
  /** What arrived while the list was open: marked New. */
  fresh: ReadonlySet<string>;
  /** How many times "Show more" was pressed. */
  pages: number;
  /** Mark all read waits for its answer. */
  marking?: boolean | undefined;
  /** Why something was not marked as read: the rows are unread again. */
  refusal: { title: string; text: string } | null;
  onRetry: () => void;
  onFilter: (filter: ActivityFilter) => void;
  onOpen: (item: ActivityItem) => void;
  onReadAll: () => unknown;
  onMore: () => void;
  onDismiss: () => void;
}

const NOTHING: Record<ActivityFilter, { title: string; text: string }> = {
  all: { title: "Nothing has happened yet", text: "Alerts, and what your agents finish or ask, show here." },
  unread: { title: "Everything is read", text: "What happens next shows here first." },
  needs: { title: "Nothing waits for you", text: "Questions and approvals of your agents show here until you answer." },
};

/** An older vth tells its alerts only. */
const ALERTS_ONLY = "What agents did is in their chats.";

function rowOf(item: ActivityItem, now: Date, props: ActivityViewProps): GroupRow {
  const words = wordsOf(item);
  return {
    id: item.id,
    // Read or not is the ring or the dot before the row; what it is, is said under it.
    lead: item.read ? <Dot tone="muted" label="Read" bare /> : <Dot tone="info" label="Unread" bare />,
    slim: true,
    title: words.title,
    second: words.line ?? undefined,
    wrap: true,
    meta: (
      <Inline>
        <Dot tone={words.tone} label={<Parts items={[words.word, whoOf(item), item.count > 1 ? `x${item.count}` : null, formatAgo(item.at, now)]} />} />
        {props.fresh.has(item.id) ? <Badge label="New" tone="info" quiet /> : null}
      </Inline>
    ),
    current: props.open === item.id,
    muted: item.read && props.open !== item.id,
    onPress: () => props.onOpen(item),
    openLabel: "Open",
  };
}

function Content({ props }: { props: ActivityViewProps }) {
  const now = useNow();
  const { state, filter } = props;
  const list = state.data;
  if (!list) {
    return state.status === "error" ? (
      <Notice tone="danger" title="The activity did not load" action={{ label: "Try again", onPress: props.onRetry }}>
        {state.error?.message ?? "The PC did not answer."}
      </Notice>
    ) : (
      <Skeleton label="Loading the activity" shape="grouped" rows={6} slow={state.slow} />
    );
  }
  const found = shownItems(list, filter, props.open);
  const shown = found.slice(0, ACTIVITY_PAGE * (props.pages + 1));
  return (
    <Stack gap={4}>
      {state.stale && state.error ? (
        <Notice tone="warning" title="Could not refresh. This is the last list." action={{ label: "Try again", onPress: props.onRetry }}>
          {state.error.message}
        </Notice>
      ) : null}
      {props.gone ? (
        <Notice tone="info" title="It is not in the list any more">
          Something newer took its place, or it was cleaned up.
        </Notice>
      ) : null}
      {props.refusal ? (
        <Notice tone="danger" title={props.refusal.title} action={{ label: "Dismiss", onPress: props.onDismiss }}>
          {props.refusal.text}
        </Notice>
      ) : null}
      {list.alertsOnly ? <Text size="sm" tone="muted">{ALERTS_ONLY}</Text> : null}
      {found.length === 0 ? (
        <PaneHint icon={filter === "needs" ? "check" : "bell"} title={NOTHING[filter].title}>
          {NOTHING[filter].text}
        </PaneHint>
      ) : (
        groupsOf(shown, now, props.open).map((group) => (
          <Section key={group.id} label={group.label} count={group.items.length}>
            <GroupList label={group.label} rows={group.items.map((item) => rowOf(item, now, props))} />
          </Section>
        ))
      )}
      {found.length > shown.length ? (
        <Stack gap={2} align="center">
          <Text size="sm" tone="muted" announce>{`Showing ${shown.length} of ${found.length}`}</Text>
          <Button variant="secondary" label={`Show ${Math.min(ACTIVITY_PAGE, found.length - shown.length)} more`} onPress={props.onMore} />
        </Stack>
      ) : list.total > list.items.length && filter === "all" ? (
        <Text size="sm" tone="muted">{`These are the newest ${list.items.length} of ${list.total}. The PC keeps the rest.`}</Text>
      ) : null}
    </Stack>
  );
}

export function ActivityView(props: ActivityViewProps) {
  const title = usePlaceName()("activity");
  const list = props.state.data;
  return (
    <BesideList
      list={
        <Screen
          title={title}
          large
          host
          aside={list && list.unread > 0 && list.items.length > 0 ? <Button variant="ghost" icon="check" label="Mark all read" busy={props.marking} onPress={props.onReadAll} /> : undefined}
        >
          <Stack gap={4}>
            {list && list.items.length > 0 ? (
              <Stack gap={2} align="start">
                <SideScroll>
                  <Segmented label="Show" value={props.filter} options={FILTERS} onChange={(value) => props.onFilter(value as ActivityFilter)} />
                </SideScroll>
                <Text size="sm" tone="muted" announce>{countLine(list, props.open)}</Text>
              </Stack>
            ) : null}
            <Content props={props} />
          </Stack>
        </Screen>
      }
      detail={props.detail}
      hint={{ icon: "bell", title: "Nothing is open", text: "Tap a row to read it here." }}
    />
  );
}
