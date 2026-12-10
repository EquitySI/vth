import type { BotSchedules } from "../../api/bots";
import type { ScheduleInfo } from "../../api/types";
import type { ScreenState } from "../../design/contract/common";
import { Dot, EmptyState, GroupCard, GroupList, Notice, Parts, RowSwitch, Screen, Skeleton, Text, type DotTone, type GroupRow } from "../../design/primitives";
import { RUN_LABEL, STATUS_LABEL, STATUS_TONE, nextText, zoneOf } from "./format";

// S-23 on the phone and tablet, one bot's schedules: when each runs, whether it is on, what it did lately. A switch on
// each row pauses and resumes it, with no question, and shows its ring until the PC has answered. Adding, editing
// and deleting a schedule are the PC's.

const TONE: Record<string, DotTone> = { success: "success", warning: "warning", muted: "muted", default: "muted" };

export interface SchedulesViewProps {
  state: ScreenState<BotSchedules>;
  /** What a pause or resume answered with when it refused, as the PC said it. */
  refusal: string | null;
  onBack?: (() => void) | undefined;
  onRetry: () => void;
  onOpen: (item: ScheduleInfo) => void;
  /** Resolves when the PC has answered: the switch shows its ring until then. */
  onToggle: (item: ScheduleInfo, on: boolean) => Promise<unknown>;
  onDismiss: () => void;
}

function rowOf(item: ScheduleInfo, props: SchedulesViewProps): GroupRow {
  const zone = zoneOf(item.trigger);
  return {
    id: item.id,
    title: item.name,
    muted: item.status === "paused" || item.status === "done",
    wrap: true,
    second: <Parts items={[<Dot key="state" tone={TONE[STATUS_TONE[item.status]] ?? "muted"} label={STATUS_LABEL[item.status]} />, `${item.trigger_text}${zone ? ` (${zone})` : ""}`]} />,
    meta: (
      <Parts
        items={[
          item.last_run ? `Last: ${RUN_LABEL[item.last_run.status]}` : null,
          <Parts key="next" separator=" " items={["Next:", nextText(item)]} />,
        ]}
      />
    ),
    onPress: () => props.onOpen(item),
    openLabel: `Open ${item.name}`,
    action: <RowSwitch label={`${item.name} is on`} checked={item.enabled && item.status !== "done"} disabled={item.status === "done"} onChange={(on) => props.onToggle(item, on)} />,
  };
}

export function SchedulesView(props: SchedulesViewProps) {
  const { state } = props;
  const data = state.data;
  const back = props.onBack ? { label: data?.bot.name ?? "Bot", onPress: props.onBack } : undefined;
  if (state.status === "loading") {
    return (
      <Screen title="Schedules" large back={back}>
        <GroupCard>
          <Skeleton label="Loading the schedules" shape="grouped" rows={4} slow={state.slow} />
        </GroupCard>
      </Screen>
    );
  }
  if (data === null) {
    return (
      <Screen title="Schedules" large back={back}>
        <Notice tone="danger" title="The schedules did not load" action={{ label: "Try again", onPress: props.onRetry }}>
          {state.error?.message ?? "The PC did not answer."}
        </Notice>
      </Screen>
    );
  }
  return (
    <Screen title="Schedules" subtitle={data.bot.name} large back={back}>
      {!data.scheduler.enabled ? (
        <Notice tone="warning" title="All schedules are paused on the PC.">
          Resume them on the PC. Nothing fires until then.
        </Notice>
      ) : !data.scheduler.running ? (
        <Notice tone="warning" title="No scheduler is running on the PC, so schedules do not fire.">
          Start it on the PC.
        </Notice>
      ) : null}
      {props.refusal ? (
        <Notice tone="danger" title="The change was refused" action={{ label: "Dismiss", onPress: props.onDismiss }}>
          {props.refusal}
        </Notice>
      ) : null}
      {state.stale && state.error ? (
        <Notice tone="warning" title="The schedules could not be refreshed" action={{ label: "Try again", onPress: props.onRetry }}>
          {state.error.message}
        </Notice>
      ) : null}
      {data.items.length === 0 ? (
        <EmptyState icon="calendar" title="No schedule" headingLevel={2}>
          {`${data.bot.name} has no schedule. Add one on the PC.`}
        </EmptyState>
      ) : (
        <GroupList label="Schedules" rows={data.items.map((item) => rowOf(item, props))} />
      )}
      <Text size="sm" tone="muted">
        Add, edit and delete schedules on the PC.
      </Text>
    </Screen>
  );
}
