import { useState, type ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { RunStatus, ScheduleItem, SchedulesFilters, SchedulesView as SchedulesData } from "../../design/contract/schedules";
import {
  Badge,
  Button,
  ChoiceSheet,
  DenseTable,
  Dialog,
  Dot,
  EmptyState,
  FloatingBar,
  GroupList,
  Notice,
  Parts,
  RowSwitch,
  RunStrip,
  Screen,
  Select,
  Skeleton,
  Stack,
  Text,
  Toolbar,
  useDevice,
  type DenseColumn,
  type DotTone,
  type GroupRow,
} from "../../design/primitives";
import { formatCount } from "../shared/format";
import { RUN_LABEL, RUN_TONE, STATUS_LABEL, STATUS_TONE, nextText, utcText, zoneOf } from "./format";
import { ScheduleViews } from "./RunsView";
import { ScheduleForm, type ScheduleFormProps } from "./ScheduleForm";
import { PAGE, countsText, isFiltered, type SchedulesUi } from "./schedules";

// S-23: the schedules of every bot (Spec 16 section 18.23, Spec 32 section 12.5): when each runs, whether it is on,
// what it did lately. A schedule is a trigger for a chat: each run opens a new one. Anyone can look, pause, resume
// and run now; adding, editing and deleting are the PC's. A banner says when nothing fires.

export interface ScheduleChange {
  bot_name: string;
  name: string;
  status: RunStatus;
  at: string;
  /** The chat the run opened. */
  onOpenChat?: (() => void) | undefined;
}

export interface SchedulesViewProps {
  state: ScreenState<SchedulesData>;
  ui: SchedulesUi;
  /** Runs that started or ended while the page was open: said in words above the list and announced. */
  changes?: readonly ScheduleChange[] | undefined;
  /** The list pane of a tablet: no actions in the header. */
  compact?: boolean | undefined;
  /** The key (`<bot>:<id>`) of the open schedule: its row says Open. */
  active?: string | undefined;
  harnesses: readonly string[];
  onRetry: () => void;
  onFilter: (change: Partial<SchedulesFilters>) => void;
  onClearFilters: () => void;
  onMore: () => void;
  onOpen: (item: ScheduleItem) => void;
  onAskPauseAll: () => void;
  onAskResumeAll: () => void;
  onConfirm: () => void;
  onCancel: () => void;
  onDismiss: () => void;
  onNew: () => void;
  onView: (view: "list" | "runs") => void;
  onToggle: (item: ScheduleItem, on: boolean) => unknown;
  onRun: (item: ScheduleItem) => void;
  onEdit: (item: ScheduleItem) => void;
  form: Pick<ScheduleFormProps, "onField" | "onSave" | "onClose">;
}

const STATUS_FILTERS: { value: SchedulesFilters["status"]; label: string }[] = [
  { value: "all", label: "All states" },
  { value: "active", label: STATUS_LABEL.active },
  { value: "paused", label: STATUS_LABEL.paused },
  { value: "done", label: STATUS_LABEL.done },
  { value: "bot-disabled", label: STATUS_LABEL["bot-disabled"] },
  { value: "scheduler-paused", label: STATUS_LABEL["scheduler-paused"] },
];

const DOT: Record<ScheduleItem["status"], DotTone> = { active: "success", paused: "warning", done: "muted", "bot-disabled": "muted", "scheduler-paused": "warning" };

const keyOf = (item: ScheduleItem): string => `${item.bot_id}:${item.id}`;

const stripOf = (item: ScheduleItem) => item.recent_runs.map((run) => ({ id: run.run_id, state: run.status, label: `${RUN_LABEL[run.status]}, ${utcText(run.started_at)}` }));

/** "Every weekday at 09:00" and, under it, the zone that time is in. */
function When({ item }: { item: ScheduleItem }) {
  const zone = zoneOf(item.trigger);
  return (
    <Stack gap={0} align="start">
      <Text size="sm">{item.trigger_text}</Text>
      {zone ? <Text size="xs" tone="muted">{zone}</Text> : null}
    </Stack>
  );
}

function columns(props: SchedulesViewProps): DenseColumn<ScheduleItem>[] {
  return [
    {
      key: "on",
      header: "On",
      control: true,
      cell: (item) => <RowSwitch label={`${item.name} is on`} checked={item.enabled && item.status !== "done"} disabled={item.status === "done"} onChange={(on) => props.onToggle(item, on)} />,
    },
    {
      key: "name",
      header: "Name",
      primary: true,
      cell: (item) => (
        <Stack direction="row" gap={2} align="center" wrap>
          <Text weight="medium">{item.name}</Text>
          {item.status === "active" || item.status === "paused" ? null : <Badge label={STATUS_LABEL[item.status]} tone={STATUS_TONE[item.status]} />}
        </Stack>
      ),
    },
    { key: "bot", header: "Bot", drop: 2, cell: (item) => <Text size="sm">{item.bot_name}</Text> },
    { key: "when", header: "When", cell: (item) => <When item={item} /> },
    {
      key: "next",
      header: "Next run",
      drop: 1,
      cell: (item) => (
        <Text size="sm" variant="number" tone={item.next_run_at ? "default" : "muted"}>
          {item.status === "paused" ? "Paused" : nextText(item)}
        </Text>
      ),
    },
    {
      key: "last",
      header: "Last run",
      drop: 1,
      cell: (item) =>
        item.last_run ? (
          <Stack gap={0} align="start">
            <Badge label={RUN_LABEL[item.last_run.status]} tone={RUN_TONE[item.last_run.status]} dot={item.last_run.status === "running"} />
            <Text size="xs" variant="number" tone="muted">{utcText(item.last_run.started_at)}</Text>
          </Stack>
        ) : (
          <Text size="sm" tone="muted">Never run</Text>
        ),
    },
    { key: "recent", header: "Latest runs", drop: 2, cell: (item) => <RunStrip runs={stripOf(item)} /> },
    {
      key: "actions",
      header: "Actions",
      control: true,
      cell: (item) => (
        <Stack direction="row" gap={1}>
          <Button
            size="sm"
            variant="ghost"
            icon="zap"
            iconOnly
            label="Run now"
            context={item.name}
            busy={props.ui.running === keyOf(item)}
            disabled={props.ui.running !== null || item.status === "bot-disabled"}
            onPress={() => props.onRun(item)}
          />
          {props.compact ? null : <Button size="sm" variant="ghost" icon="edit" iconOnly label="Edit" context={item.name} onPress={() => props.onEdit(item)} />}
        </Stack>
      ),
    },
  ];
}

/** The app lists a schedule as a grouped row: its state, who runs it and when, and a switch that pauses and resumes
 * it, as the PC's row has. */
function rowOf(item: ScheduleItem, props: SchedulesViewProps): GroupRow {
  const key = keyOf(item);
  const zone = zoneOf(item.trigger);
  return {
    id: key,
    title: item.name,
    muted: item.status === "paused" || item.status === "done",
    wrap: true,
    second: <Parts items={[<Dot key="state" tone={DOT[item.status]} label={STATUS_LABEL[item.status]} />, item.bot_name, `${item.trigger_text}${zone ? ` (${zone})` : ""}`]} />,
    meta: (
      <Parts
        items={[
          key === props.active ? <Badge key="open" label="Open" tone="info" /> : null,
          item.last_run ? `Last: ${RUN_LABEL[item.last_run.status]}` : null,
          <Parts key="next" separator=" " items={["Next:", nextText(item)]} />,
        ]}
      />
    ),
    current: key === props.active,
    onPress: () => props.onOpen(item),
    openLabel: `Open ${item.name}`,
    action: <RowSwitch label={`${item.name} is on`} checked={item.enabled && item.status !== "done"} disabled={item.status === "done"} onChange={(on) => props.onToggle(item, on)} />,
  };
}

function Banner({ data, pc, onAskResumeAll }: { data: SchedulesData; pc: boolean; onAskResumeAll: () => void }) {
  if (!data.scheduler.enabled) {
    return (
      <Notice
        tone="warning"
        title={pc ? "All schedules are paused." : "All schedules are paused on the PC."}
        action={pc ? { label: "Resume all", onPress: onAskResumeAll } : undefined}
      >
        {pc ? "Nothing fires until you resume." : "Resume them on the PC. Nothing fires until then."}
      </Notice>
    );
  }
  if (!data.scheduler.running) {
    return (
      <Notice tone="warning" title={pc ? "No scheduler is running, so schedules do not fire." : "No scheduler is running on the PC, so schedules do not fire."}>
        {pc ? "Start vth serve or run vth bots schedules daemon on this computer." : "Start it on the PC."}
      </Notice>
    );
  }
  return null;
}

/** The app's filters, in a sheet. */
function FilterSheet({ data, ui, onFilter, onClear, onClose }: { data: SchedulesData; ui: SchedulesUi; onFilter: SchedulesViewProps["onFilter"]; onClear: () => void; onClose: () => void }) {
  const { filters } = ui;
  return (
    <ChoiceSheet
      title="Filter the schedules"
      onClose={onClose}
      clear={isFiltered(filters) ? onClear : undefined}
      fields={[
        {
          id: "bot",
          label: "Bot",
          value: filters.bot ?? "",
          options: [{ value: "", label: "All bots" }, ...data.bots.map((bot) => ({ value: bot.id, label: bot.name }))],
          onChange: (value) => onFilter({ bot: value === "" ? null : value }),
        },
        { id: "status", label: "State", value: filters.status, options: STATUS_FILTERS, onChange: (value) => onFilter({ status: value as SchedulesFilters["status"] }) },
      ]}
    />
  );
}

function Filters({ data, ui, onFilter }: { data: SchedulesData; ui: SchedulesUi; onFilter: SchedulesViewProps["onFilter"] }) {
  const { filters } = ui;
  return (
    <Toolbar
      label="Filter the schedules"
      start={
        <>
          <Select
            label="Bot"
            value={filters.bot ?? ""}
            onChange={(value) => onFilter({ bot: value === "" ? null : value })}
            options={[{ value: "", label: "All bots" }, ...data.bots.map((bot) => ({ value: bot.id, label: bot.name }))]}
          />
          <Select
            label="State"
            value={filters.status}
            onChange={(value) => onFilter({ status: value as SchedulesFilters["status"] })}
            options={STATUS_FILTERS}
          />
        </>
      }
    />
  );
}

export function SchedulesView(props: SchedulesViewProps) {
  const { state, ui, changes = [], compact = false, onRetry } = props;
  const { platform } = useDevice();
  const pc = platform === "pc";
  const [filtering, setFiltering] = useState(false);
  const data = state.data;
  const tabbed = (children: ReactNode) => (compact ? children : <ScheduleViews view="list" onView={props.onView}>{children}</ScheduleViews>);
  const aside = compact ? undefined : pc ? (
    <>
      {data ? (
        data.scheduler.enabled ? (
          <Button variant="secondary" icon="pause" label="Pause all" onPress={props.onAskPauseAll} />
        ) : (
          <Button variant="secondary" icon="play" label="Resume all" onPress={props.onAskResumeAll} />
        )
      ) : null}
      <Button icon="plus" variant="primary" label="New schedule" popup="dialog" onPress={props.onNew} />
    </>
  ) : undefined;
  if (state.status === "loading") {
    return (
      <Screen title="Schedules" large views aside={aside}>
        {tabbed(<Skeleton label="Loading the schedules" shape="table" rows={6} slow={state.slow} />)}
      </Screen>
    );
  }
  if (data === null) {
    return (
      <Screen title="Schedules" large views aside={aside}>
        {tabbed(
          <Notice tone="danger" title="The schedules did not load" action={{ label: "Try again", onPress: onRetry }}>
            {state.error?.message ?? "The PC did not answer."}
          </Notice>,
        )}
      </Screen>
    );
  }
  const shown = data.items.slice(0, ui.limit);
  const filtered = isFiltered(ui.filters);
  const list = (
    <Stack gap={4}>
      {data.items.length === 0 && !filtered ? (
        <EmptyState icon="calendar" title="No schedules yet">
          {pc ? "Create one with New schedule, or ask the chief of staff in chat." : "Create schedules on the PC, or ask the chief of staff in chat."}
        </EmptyState>
      ) : (
        <>
          {pc ? <Filters data={data} ui={ui} onFilter={props.onFilter} /> : null}
          {data.items.length === 0 ? (
            <EmptyState icon="filter" title="No schedule matches the filters" action={{ label: "Clear filters", onPress: props.onClearFilters, variant: "secondary" }}>
              <Text tone="muted">Change the bot or the state.</Text>
            </EmptyState>
          ) : (
            pc ? (
              <DenseTable label="Schedules" columns={columns(props)} rows={shown} rowKey={keyOf} onOpen={props.onOpen} openLabel={(item) => `Open ${item.name}`} />
            ) : (
              <GroupList label="Schedules" rows={shown.map((item) => rowOf(item, props))} />
            )
          )}
        </>
      )}
      {data.items.length > shown.length ? (
        <Stack direction="row" gap={3} align="center" wrap>
          <Text tone="muted" announce>{`Showing ${formatCount(shown.length)} of ${formatCount(data.items.length)} schedules`}</Text>
          <Button variant="secondary" label={`Show ${Math.min(PAGE, data.items.length - shown.length)} more`} onPress={props.onMore} />
        </Stack>
      ) : null}
    </Stack>
  );
  const dock =
    !pc && (data.items.length > 0 || filtered) ? (
      <FloatingBar filter={{ label: "Filter the schedules", on: filtered, onPress: () => setFiltering(true) }} />
    ) : undefined;
  return (
    <Screen title="Schedules" large views subtitle={countsText(data.items)} aside={aside} dock={dock}>
      {state.stale && state.error ? (
        <Notice tone="warning" title="The schedules could not be refreshed" action={{ label: "Try again", onPress: onRetry }}>
          {state.error.message}
        </Notice>
      ) : null}
      <Banner data={data} pc={pc} onAskResumeAll={props.onAskResumeAll} />
      {ui.refusal ? (
        <Notice tone="danger" title="The PC refused" action={{ label: "Dismiss", onPress: props.onDismiss }}>
          {ui.refusal.message}
        </Notice>
      ) : null}
      {changes.slice(-2).map((change) => (
        <Notice
          key={`${change.name}-${change.at}-${change.status}`}
          tone="info"
          title={change.status === "running" ? `${change.name} started a run` : `${change.name} finished: ${RUN_LABEL[change.status]}`}
          action={change.onOpenChat ? { label: "Open chat", onPress: change.onOpenChat } : undefined}
        >
          {change.status === "running" ? `${change.bot_name} is running it in a new chat.` : "Its last run and next run are updated below."}
        </Notice>
      ))}
      {tabbed(list)}
      {pc ? null : (
        <Text size="sm" tone="muted">
          Add, edit and delete schedules on the PC.
        </Text>
      )}
      {ui.confirm?.kind === "pause-all" ? (
        <Dialog
          title="Pause every schedule?"
          icon="pause"
          onClose={props.onCancel}
          actions={
            <>
              <Button variant="ghost" label="Cancel" onPress={props.onCancel} />
              <Button icon="pause" label="Pause all" busy={ui.busy} onPress={props.onConfirm} />
            </>
          }
        >
          <Text>Nothing fires until you resume. Runs that are going finish.</Text>
        </Dialog>
      ) : null}
      {ui.confirm?.kind === "resume-all" ? (
        <Dialog
          title="Resume all schedules?"
          icon="play"
          onClose={props.onCancel}
          actions={
            <>
              <Button variant="ghost" label="Cancel" onPress={props.onCancel} />
              <Button icon="play" label="Resume all" busy={ui.busy} onPress={props.onConfirm} />
            </>
          }
        >
          <Text>Fire times missed while paused follow each schedule's missed-run rule.</Text>
        </Dialog>
      ) : null}
      {filtering && !pc ? <FilterSheet data={data} ui={ui} onFilter={props.onFilter} onClear={props.onClearFilters} onClose={() => setFiltering(false)} /> : null}
      {ui.form && pc ? (
        <ScheduleForm
          form={ui.form}
          bots={data.bots}
          harnesses={props.harnesses}
          {...props.form}
        />
      ) : null}
    </Screen>
  );
}
