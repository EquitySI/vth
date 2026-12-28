import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { RunStatus, ScheduleItem, SchedulesFilters, SchedulesView as SchedulesData } from "../../design/contract/schedules";
import {
  Button,
  Dialog,
  EmptyState,
  Notice,
  Screen,
  Skeleton,
  Text,
} from "../../design/primitives";
import { RUN_LABEL } from "./format";
import type { ScheduleNodes } from "./node";
import { ScheduleViews } from "./RunsView";
import { ScheduleForm, type ScheduleFormProps } from "./ScheduleForm";
import { SchedulesTable } from "./SchedulesTable";
import { countsText, isFiltered, type SchedulesUi } from "./schedules";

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
  harnesses: readonly string[];
  /** The main and its workers; null until read, or when no schedule names a worker. */
  nodes: ScheduleNodes | null;
  onRetry: () => void;
  onFilter: (change: Partial<SchedulesFilters>) => void;
  onClearFilters: () => void;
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

function Banner({ data, onAskResumeAll }: { data: SchedulesData; onAskResumeAll: () => void }) {
  if (!data.scheduler.enabled) {
    return (
      <Notice
        tone="warning"
        title="All schedules are paused."
        action={{ label: "Resume all", onPress: onAskResumeAll }}
      >
        Nothing fires until you resume.
      </Notice>
    );
  }
  if (!data.scheduler.running) {
    return (
      <Notice tone="warning" title="No scheduler is running, so schedules do not fire.">
        Start vth serve or run vth bots schedules daemon on this computer.
      </Notice>
    );
  }
  return null;
}

export function SchedulesView(props: SchedulesViewProps) {
  const { state, ui, changes = [], onRetry } = props;
  const data = state.data;
  const tabbed = (children: ReactNode) => <ScheduleViews view="list" onView={props.onView}>{children}</ScheduleViews>;
  const aside = (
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
  );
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
  const filtered = isFiltered(ui.filters);
  const nothing =
    data.items.length === 0 && !filtered ? (
      <EmptyState icon="calendar" title="No schedules yet">
        Create one with New schedule, or ask the chief of staff in chat.
      </EmptyState>
    ) : (
      <EmptyState icon="filter" title="No schedule matches the filters" action={{ label: "Clear filters", onPress: props.onClearFilters, variant: "secondary" }}>
        <Text tone="muted">Change the agent or the state.</Text>
      </EmptyState>
    );
  const list = (
    <SchedulesTable
      data={data}
      ui={ui}
      nodes={props.nodes}
      empty={nothing}
      onFilter={props.onFilter}
      onClearFilters={props.onClearFilters}
      onOpen={props.onOpen}
      onToggle={props.onToggle}
      onRun={props.onRun}
      onEdit={props.onEdit}
    />
  );
  return (
    <Screen title="Schedules" large views subtitle={countsText(data.items)} aside={aside}>
      {state.stale && state.error ? (
        <Notice tone="warning" title="The schedules could not be refreshed" action={{ label: "Try again", onPress: onRetry }}>
          {state.error.message}
        </Notice>
      ) : null}
      <Banner data={data} onAskResumeAll={props.onAskResumeAll} />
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
      {ui.form ? (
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
