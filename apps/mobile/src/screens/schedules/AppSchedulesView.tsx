import type { ScreenState } from "../../design/contract/common";
import { own } from "../../design/i18n";
import { Button, ChoiceSheet, Dialog, Dot, FloatingBar, GroupList, Inline, Notice, PaneHint, Parts, RowSwitch, Screen, Section, Skeleton, Stack, Text, type GroupRow } from "../../design/primitives";
import { useNow } from "../shared/clock";
import type { Flips } from "../shared/flips";
import { formatAgo } from "../shared/format";
import { NO_FILTERS, PAGE, SHOWS, byAgent, canSwitch, countLine, isCommand, isOn, keyOf, lastWord, shownSchedules, stateOf, type RunChange, type ScheduleFilters, type ScheduleShow } from "./appSchedules";
import type { ScheduleRow, SchedulesData } from "./client";
import { RUN_LABEL } from "./format";

// Schedules of the phone and the tablet (Spec 16 section 18.23): one group an agent, a switch on each row, and one floating
// bar to filter, to search and to add. A tap on a row opens the schedule; on its side a tablet has it beside the list.

export interface SchedulesFailure {
  title: string;
  text: string;
  /** Nobody knows whether it was done. */
  open: boolean;
}

export interface SchedulesUi {
  filters: ScheduleFilters;
  query: string;
  /** How many times "Show more" was pressed. */
  pages: number;
  /** What is over the list: the filter's sheet, or the question of Resume all. */
  over: "filter" | "resume-all" | null;
  /** Resume all waits for its answer. */
  resuming: boolean;
  failure: SchedulesFailure | null;
}

export const initialSchedulesUi: SchedulesUi = { filters: NO_FILTERS, query: "", pages: 0, over: null, resuming: false, failure: null };

export interface AppSchedulesViewProps {
  state: ScreenState<SchedulesData>;
  ui: SchedulesUi;
  /** The switches that are on their way, each with its new side. */
  flips: Flips;
  /** The run that started or ended while the list was open. */
  change: RunChange | null;
  /** The key of the schedule that is open beside the list. */
  current?: string | undefined;
  onUi: (part: Partial<SchedulesUi>) => void;
  onRetry: () => void;
  onOpen: (item: ScheduleRow) => void;
  onToggle: (item: ScheduleRow, on: boolean) => unknown;
  onAdd: () => void;
  onResumeAll: () => unknown;
}

function rowOf(item: ScheduleRow, now: Date, { current, flips, onOpen, onToggle }: AppSchedulesViewProps): GroupRow {
  const key = keyOf(item);
  const state = stateOf(item, now);
  const last = lastWord(item);
  return {
    id: key,
    title: own(item.name),
    second: <Parts items={[item.trigger_text, isCommand(item) ? "Command" : null]} />,
    meta: (
      <Inline>
        <Dot tone={state.tone} label={state.word} />
        {last ? <Dot tone="danger" label={last} /> : null}
      </Inline>
    ),
    current: current === key,
    onPress: () => onOpen(item),
    openLabel: "Open the schedule",
    muted: !isOn(item),
    ...(canSwitch(item) ? { action: <RowSwitch label={`${own(item.name)} is on`} checked={flips[key] ?? isOn(item)} onChange={(on) => onToggle(item, on)} /> } : {}),
  };
}

function Scheduler({ data, onUi }: { data: SchedulesData } & Pick<AppSchedulesViewProps, "onUi">) {
  if (!data.scheduler.enabled) {
    return (
      <Notice tone="warning" title="All schedules are paused." action={{ label: "Resume all", onPress: () => onUi({ over: "resume-all" }) }}>
        Nothing fires until you resume.
      </Notice>
    );
  }
  return data.scheduler.running ? null : (
    <Notice tone="warning" title="No scheduler is running, so schedules do not fire.">
      Start it on the PC. What was missed follows each schedule's own rule.
    </Notice>
  );
}

function Rows({ data, props }: { data: SchedulesData; props: AppSchedulesViewProps }) {
  const now = useNow();
  const { ui, onUi } = props;
  const found = shownSchedules(data.items, ui.filters, ui.query);
  const shown = found.slice(0, PAGE * (ui.pages + 1));
  if (found.length === 0) {
    return (
      <PaneHint icon="search" title="No schedule matches" action={{ label: "Show all schedules", variant: "secondary", onPress: () => onUi({ filters: NO_FILTERS, query: "", pages: 0 }) }}>
        Change the search or the filters to see every schedule.
      </PaneHint>
    );
  }
  return (
    <Stack gap={4}>
      {byAgent(shown).map((group) => (
        <Section key={group.id} label={own(group.name)} count={group.items.length}>
          <GroupList label={`Schedules of ${own(group.name)}`} rows={group.items.map((item) => rowOf(item, now, props))} />
        </Section>
      ))}
      {found.length > shown.length ? (
        <Stack gap={2} align="center">
          <Text size="sm" tone="muted" announce>{`Showing ${shown.length} of ${found.length}`}</Text>
          <Button variant="secondary" label={`Show ${Math.min(PAGE, found.length - shown.length)} more`} onPress={() => onUi({ pages: ui.pages + 1 })} />
        </Stack>
      ) : null}
    </Stack>
  );
}

function Content({ props }: { props: AppSchedulesViewProps }) {
  const now = useNow();
  const { state, ui, change, onUi, onRetry, onAdd } = props;
  const { data } = state;
  if (data === null) {
    return state.status === "error" ? (
      <Notice tone="danger" title="The schedules did not load" action={{ label: "Try again", onPress: onRetry }}>
        {state.error?.message ?? "The computer did not answer."}
      </Notice>
    ) : (
      <Skeleton label="Loading the schedules" shape="grouped" rows={6} slow={state.slow} />
    );
  }
  return (
    <Stack gap={4}>
      {state.stale && state.error ? (
        <Notice tone="warning" title="The schedules could not be refreshed" action={{ label: "Try again", onPress: onRetry }}>
          {`${state.error.message} Showing the list from ${formatAgo(state.fetched_at, now)}.`}
        </Notice>
      ) : null}
      <Scheduler data={data} onUi={onUi} />
      {ui.failure ? (
        <Notice tone={ui.failure.open ? "warning" : "danger"} title={ui.failure.title} action={{ label: "Dismiss", onPress: () => onUi({ failure: null }) }}>
          {ui.failure.text}
        </Notice>
      ) : null}
      {change ? <Notice tone="info" title={change.status === "running" ? `${own(change.name)} started a run` : `${own(change.name)} finished: ${RUN_LABEL[change.status]}`} /> : null}
      {data.items.length === 0 ? (
        <PaneHint icon="calendar" title="No schedules yet" action={{ label: "New schedule", onPress: onAdd }}>
          Give an agent a task and a time, and it runs without you.
        </PaneHint>
      ) : (
        <>
          <Text size="sm" tone="muted">{countLine(data.items)}</Text>
          <Rows data={data} props={props} />
        </>
      )}
    </Stack>
  );
}

export function AppSchedulesView(props: AppSchedulesViewProps) {
  const { state, ui, onUi } = props;
  const { data } = state;
  const { filters } = ui;
  const filtered = filters.agent !== "all" || filters.show !== "all";
  const close = () => onUi({ over: null });
  return (
    <>
      <Screen
        title="Schedules"
        large
        host
        dock={
          data && data.items.length > 0 ? (
            <FloatingBar
              filter={{ label: "Filter schedules", on: filtered, onPress: () => onUi({ over: "filter" }) }}
              search={{ label: "Search schedules", value: ui.query, onChange: (query) => onUi({ query, pages: 0 }) }}
              add={{ label: "New schedule", onPress: props.onAdd }}
            />
          ) : undefined
        }
      >
        <Content props={props} />
      </Screen>
      {ui.over === "filter" && data ? (
        <ChoiceSheet
          title="Filter schedules"
          onClose={close}
          clear={filtered ? () => onUi({ filters: NO_FILTERS, pages: 0 }) : undefined}
          fields={[
            {
              id: "agent",
              label: "Agent",
              value: filters.agent,
              options: [{ value: "all", label: "All agents" }, ...byAgent(data.items).map((group) => ({ value: group.id, label: own(group.name) }))],
              onChange: (agent) => onUi({ filters: { ...filters, agent }, pages: 0 }),
            },
            { id: "show", label: "Show", value: filters.show, options: [...SHOWS], onChange: (show) => onUi({ filters: { ...filters, show: show as ScheduleShow }, pages: 0 }) },
          ]}
        />
      ) : null}
      {ui.over === "resume-all" ? (
        <Dialog
          title="Resume all schedules?"
          icon="play"
          onClose={close}
          dismissible={!ui.resuming}
          actions={
            <>
              <Button variant="ghost" label="Cancel" disabled={ui.resuming} onPress={close} />
              <Button icon="play" label="Resume all" busy={ui.resuming} onPress={props.onResumeAll} />
            </>
          }
        >
          <Text>Fire times missed while paused follow each schedule's missed-run rule.</Text>
        </Dialog>
      ) : null}
    </>
  );
}
