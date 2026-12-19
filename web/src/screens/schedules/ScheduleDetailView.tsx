import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { RunRange, ScheduleDetail, SchedulesRuns } from "../../design/contract/schedules";
import {
  Badge,
  Button,
  Card,
  Columns,
  Dialog,
  KeyValue,
  Notice,
  RowList,
  RunLegend,
  RunTimeline,
  Screen,
  Segmented,
  Skeleton,
  Stack,
  Text,
  useDevice,
  GroupList,
  RowSwitch,
} from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatCount } from "../shared/format";
import { STATUS_LABEL, STATUS_TONE, harnessText, lastRunText, misfireText, nextText, utcText, zoneOf } from "./format";
import { RunList } from "./RunList";
import { RANGES, boardOfOne, nowPlace, ticksOf, timelineRows } from "./timeline";

// One schedule (Spec 32 section 12.4): its run history on a timeline and as a list, each run with the chat it
// opened, beside its settings, its next runs and its task. Pause or Resume and Run now are anyone's; Edit and Delete
// are the PC's.

export interface DetailUi {
  /** What a dialog asks: Delete, or Run now (the app asks before it runs). */
  confirm: "delete" | "run" | null;
  /** Run now is running: the badge says Running and Stop is offered. */
  running: boolean;
  /** Pause, Resume or Delete is waiting for its answer. */
  busy: boolean;
  /** An answer that refused, verbatim: SCHEDULE_BUSY. */
  refusal: string | null;
  /** The span of the timeline. */
  range: RunRange;
  /** How many times "Show more" was pressed under the runs. */
  pages: number;
}

export const initialDetailUi: DetailUi = { confirm: null, running: false, busy: false, refusal: null, range: "7d", pages: 0 };

export interface ScheduleDetailViewProps {
  detail: ScreenState<ScheduleDetail>;
  runs: ScreenState<SchedulesRuns>;
  ui: DetailUi;
  /** The way back to the list; none beside the list on a tablet. */
  onBack?: (() => void) | undefined;
  /** The Edit form, when it is open. */
  form?: ReactNode | undefined;
  onRetry: () => void;
  onPause: () => void;
  onResume: () => void;
  onRun: () => void;
  onStop: () => void;
  onEdit: () => void;
  onAskDelete: () => void;
  onConfirm: () => void;
  onCancel: () => void;
  onDismiss: () => void;
  onRange: (range: RunRange) => void;
  onMore: () => void;
  onOpenSession: (sessionId: string) => void;
}

/** Runs shown first, and added by "Show more". */
const RUN_ROWS = 20;

function History({ detail, props }: { detail: ScheduleDetail; props: ScheduleDetailViewProps }) {
  const { runs, ui } = props;
  const now = useNow();
  if (runs.status === "loading") {
    return <Skeleton label="Loading the runs" shape="table" rows={4} slow={runs.slow} />;
  }
  if (runs.data === null) {
    return (
      <Notice tone="danger" title="The runs did not load" action={{ label: "Try again", onPress: props.onRetry }}>
        {runs.error?.message ?? "The PC did not answer."}
      </Notice>
    );
  }
  if (runs.data.items.length === 0) {
    return <Text tone="muted">It has not run yet.</Text>;
  }
  const board = boardOfOne(detail, runs.data, ui.range, now);
  const all = runs.data.items.map((run) => ({ ...run, schedule_name: detail.name, bot_name: detail.bot_name }));
  const shown = all.slice(0, RUN_ROWS * (ui.pages + 1));
  return (
    <Stack gap={3}>
      <Stack align="start">
        <Segmented label="Range" value={ui.range} options={RANGES} onChange={(range) => props.onRange(range as RunRange)} />
      </Stack>
      <RunTimeline label="Its runs on a timeline" rows={timelineRows(board, "all", { onOpenSession: props.onOpenSession })} ticks={ticksOf(board)} now={nowPlace(board)} />
      <Stack direction="row" gap={4} wrap>
        <RunLegend states={["ok", "running", "failed", "timeout", "skipped", "upcoming"]} />
        <Text size="xs" tone="muted">Times are UTC.</Text>
      </Stack>
      <RunList label="Runs" runs={shown} onOpenSession={props.onOpenSession} />
      {all.length > shown.length ? (
        <Stack direction="row" gap={3} align="center" wrap>
          <Text tone="muted" announce>{`Showing ${formatCount(shown.length)} of ${formatCount(all.length)} runs`}</Text>
          <Button variant="secondary" label={`Show ${Math.min(RUN_ROWS, all.length - shown.length)} more`} onPress={props.onMore} />
        </Stack>
      ) : null}
    </Stack>
  );
}

function Body({ detail, props }: { detail: ScheduleDetail; props: ScheduleDetailViewProps }) {
  const { ui } = props;
  const { platform } = useDevice();
  const pc = platform === "pc";
  const zone = zoneOf(detail.trigger);
  return (
    <Stack gap={4}>
      {detail.status === "bot-disabled" ? (
        <Notice tone="warning" title={`${detail.bot_name} is off`}>
          Its schedules do not fire until the agent is turned on. Missed runs follow the rule below.
        </Notice>
      ) : null}
      {ui.refusal ? (
        <Notice tone="danger" title="Run now was refused" action={{ label: "Dismiss", onPress: props.onDismiss }}>
          {ui.refusal}
        </Notice>
      ) : null}
      {ui.running ? (
        <Notice tone="info" title="Running now" action={platform === "app" ? { label: "Stop", onPress: props.onStop } : undefined}>
          Keep this page open until the run finishes; leaving stops it.
        </Notice>
      ) : null}
      {pc || detail.status === "done" ? null : (
        <GroupList
          label="On"
          rows={[
            {
              id: "on",
              title: "On",
              action: (
                <RowSwitch label={`${detail.name} is on`} checked={detail.status !== "paused"} disabled={ui.busy} onChange={(on) => (on ? props.onResume() : props.onPause())} />
              ),
            },
          ]}
        />
      )}
      <Columns
        ratio="2:1"
        main={
          <Card title="Runs" headingLevel={2}>
            <History detail={detail} props={props} />
          </Card>
        }
        side={
          <Stack gap={4}>
            <Card title="Settings" headingLevel={2}>
              <KeyValue
                columns={1}
                items={[
                  { label: "Agent", value: detail.bot_name },
                  { label: "When", value: zone && !detail.trigger_text.includes(`(${zone})`) ? `${detail.trigger_text} (${zone})` : detail.trigger_text },
                  { label: "Next run", value: nextText(detail) },
                  { label: "Last run", value: lastRunText(detail.last_run) },
                  { label: "Chat", value: "A new one each run" },
                  { label: "Harness", value: harnessText(detail) },
                  { label: "Missed runs", value: misfireText(detail) },
                  { label: "Timeout", value: `${formatCount(detail.timeout_minutes)} min` },
                  { label: "Created by", value: detail.created_by },
                ]}
              />
            </Card>
            {detail.next_runs.length > 0 && detail.next_run_at ? (
              <Card title="Next runs" headingLevel={2}>
                <RowList label="Next runs" items={detail.next_runs.map((time) => ({ id: time, primary: utcText(time) }))} />
              </Card>
            ) : null}
            <Card title="Task" headingLevel={2}>
              <Stack gap={1}>
                {detail.prompt.split("\n").map((line, at) => (
                  <Text key={`${at}:${line}`} size="sm">
                    {line === "" ? " " : line}
                  </Text>
                ))}
              </Stack>
            </Card>
          </Stack>
        }
      />
      {pc ? null : (
        <Text size="sm" tone="muted">
          Add, edit and delete schedules on the PC.
        </Text>
      )}
      {ui.confirm === "delete" ? (
        <Dialog
          title={`Delete schedule ${detail.name}?`}
          icon="trash"
          tone="danger"
          onClose={props.onCancel}
          actions={
            <>
              <Button variant="ghost" label="Cancel" onPress={props.onCancel} />
              <Button variant="danger" icon="trash" label="Delete schedule" busy={ui.busy} onPress={props.onConfirm} />
            </>
          }
        >
          <Text>Its run history stays.</Text>
        </Dialog>
      ) : null}
      {ui.confirm === "run" ? (
        <Dialog
          title={`Run ${detail.name} now?`}
          icon="zap"
          onClose={props.onCancel}
          actions={
            <>
              <Button variant="ghost" label="Cancel" onPress={props.onCancel} />
              <Button icon="zap" label="Run" onPress={props.onConfirm} />
            </>
          }
        >
          <Text>It opens a new chat with {detail.bot_name} and runs the task now, as well as at its times.</Text>
        </Dialog>
      ) : null}
    </Stack>
  );
}

function Actions({ detail, props }: { detail: ScheduleDetail; props: ScheduleDetailViewProps }) {
  const { ui } = props;
  const { platform } = useDevice();
  return (
    <>
      {platform === "pc" ? <Badge label={STATUS_LABEL[detail.status]} tone={STATUS_TONE[detail.status]} /> : null}
      {ui.running ? <Badge label="Running" tone="info" dot announce /> : null}
      {platform === "app" ? null : detail.status === "paused" ? (
        <Button variant="secondary" icon="play" label="Resume" busy={ui.busy} disabled={ui.busy} onPress={props.onResume} />
      ) : detail.status === "done" ? null : (
        <Button variant="secondary" icon="pause" label="Pause" busy={ui.busy} disabled={ui.busy} onPress={props.onPause} />
      )}
      <Button variant="primary" icon="zap" label="Run now" busy={ui.running} disabled={ui.running || ui.busy || detail.status === "bot-disabled"} onPress={props.onRun} />
      {platform === "pc" ? (
        <>
          <Button variant="secondary" icon="edit" label="Edit" disabled={ui.running} onPress={props.onEdit} />
          <Button variant="ghost" icon="trash" label="Delete" disabled={ui.running || ui.busy} onPress={props.onAskDelete} />
        </>
      ) : null}
    </>
  );
}

export function ScheduleDetailView(props: ScheduleDetailViewProps) {
  const { detail, onBack, onRetry } = props;
  const data = detail.data;
  const app = useDevice().platform === "app";
  return (
    <>
      <Screen
        title={data?.name ?? "Schedule"}
        subtitle={data ? `${data.bot_name} · ${data.trigger_text}` : undefined}
        back={onBack ? { label: "Schedules", onPress: onBack } : undefined}
        large
        status={data && app ? { tone: data.status === "active" ? "success" : data.status === "done" || data.status === "bot-disabled" ? "muted" : "warning", label: STATUS_LABEL[data.status] } : undefined}
        aside={data ? <Actions detail={data} props={props} /> : undefined}
      >
        {detail.status === "loading" ? (
          <Skeleton label="Loading the schedule" slow={detail.slow} shape="detail" />
        ) : data === null ? (
          <Notice tone="danger" title="The schedule did not load" action={{ label: "Try again", onPress: onRetry }}>
            {detail.error?.message ?? "The PC did not answer."}
          </Notice>
        ) : (
          <Body detail={data} props={props} />
        )}
      </Screen>
      {props.form}
    </>
  );
}
