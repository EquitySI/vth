import type { BotListItem } from "../../design/contract/bots";
import type { ScreenState } from "../../design/contract/common";
import type { BotsView as BotsData } from "../../design/contract/bots";
import { Button, Dot, EmptyState, FloatingBar, GroupCard, GroupList, Monogram, Notice, Parts, Screen, Section, Skeleton, Text, type GroupRow } from "../../design/primitives";
import { shortAgo } from "../chat/format";
import { useNow } from "../shared/clock";
import { formatCount } from "../shared/format";
import { PAGE, pageOf, type BotsUi } from "./bots";
import { botStatus, harnessText } from "./format";

// S-21 on the phone and tablet: the bots by department as grouped lists, a search bar and the add button, which starts
// a chat. Creating and editing a bot is the PC's.

export interface BotsViewProps {
  state: ScreenState<BotsData>;
  ui: BotsUi;
  /** The open bot, marked in the list of a tablet. */
  active?: string | undefined;
  onRetry: () => void;
  onQuery: (value: string) => void;
  onMore: () => void;
  onOpen: (id: string) => void;
  /** The add button: New chat. */
  onNewChat?: (() => void) | undefined;
}

export function botRow(bot: BotListItem, now: Date, active: string | undefined, onOpen: (id: string) => void): GroupRow {
  const status = botStatus(bot);
  return {
    id: bot.id,
    lead: <Monogram name={bot.name} />,
    title: bot.name,
    muted: !bot.enabled,
    second: bot.description.replace(/\.$/, ""),
    meta: (
      <Parts
        items={[
          <Dot key="state" tone={bot.enabled ? "success" : "muted"} label={status.label} />,
          bot.id === active ? "Open" : null,
          bot.is_head ? "Head" : null,
          bot.enabled ? harnessText(bot.harness) : "Cannot be chatted with",
        ]}
      />
    ),
    time: bot.latest_session ? shortAgo(bot.latest_session.updated_at, now) : undefined,
    current: bot.id === active,
    onPress: () => onOpen(bot.id),
    openLabel: `Open ${bot.name}`,
  };
}

export function BotsView(props: BotsViewProps) {
  const { state, ui, onRetry, onNewChat } = props;
  const now = useNow();
  const data = state.data;
  const screen = { title: "Bots", large: true, host: true, views: true } as const;
  if (state.status === "loading") {
    return (
      <Screen {...screen}>
        <GroupCard>
          <Skeleton label="Loading the bots" rows={6} slow={state.slow} shape="grouped" />
        </GroupCard>
      </Screen>
    );
  }
  if (data === null) {
    return (
      <Screen {...screen}>
        <Notice tone="danger" title="The bots did not load" action={{ label: "Try again", onPress: onRetry }}>
          {state.error?.message ?? "The PC did not answer."}
        </Notice>
      </Screen>
    );
  }
  const page = pageOf(data, ui.query, ui.limit);
  return (
    <Screen
      {...screen}
      dock={
        <FloatingBar
          search={{ label: "Find a bot", value: ui.query, onChange: props.onQuery }}
          add={onNewChat ? { label: "New chat", onPress: onNewChat } : undefined}
        />
      }
    >
      {state.stale && state.error ? (
        <Notice tone="warning" title="The bots could not be refreshed" action={{ label: "Try again", onPress: onRetry }}>
          {state.error.message}
        </Notice>
      ) : null}
      {state.status === "empty" ? (
        <EmptyState icon="bot" title="No bots yet" headingLevel={2}>
          Create bots on the PC. The chief of staff answers until then.
        </EmptyState>
      ) : null}
      {page.matched === 0 && state.status !== "empty" ? (
        <Text tone="muted">{`No bot matches "${ui.query.trim()}".`}</Text>
      ) : (
        page.groups.map((group) => (
          <Section key={group.id} label={group.title} count={group.items.length}>
            <GroupList label={`${group.title} bots`} rows={group.items.map((bot) => botRow(bot, now, props.active, props.onOpen))} />
          </Section>
        ))
      )}
      {page.matched > page.shown ? (
        <>
          <Text tone="muted" announce>{`Showing ${formatCount(page.shown)} of ${formatCount(page.matched)} bots`}</Text>
          <Button variant="secondary" label={`Show ${Math.min(PAGE, page.matched - page.shown)} more`} onPress={props.onMore} />
        </>
      ) : null}
      <Text size="sm" tone="muted">
        Create and edit bots on the PC.
      </Text>
    </Screen>
  );
}
