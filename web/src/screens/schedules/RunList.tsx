import type { BoardRun } from "../../design/contract/schedules";
import { Badge, Button, DenseTable, Dot, GroupList, Parts, Text, useDevice, type DenseColumn, type DotTone, type GroupRow } from "../../design/primitives";
import { EMPTY } from "../shared/format";
import { RUN_LABEL, RUN_TONE, durationText, problemText, triggerKindText, utcText } from "./format";

// Runs as a list: when each was due and started, how long it took, how it ended, what started it, what went wrong,
// and the chat it opened. The PC has a table; the app has rows.

export interface RunListProps {
  /** The list's name, read by screen readers. */
  label: string;
  runs: readonly BoardRun[];
  onOpenSession: (sessionId: string) => void;
  /** Left out on a schedule's own page, which drops the schedule and bot columns. */
  onOpenSchedule?: ((bot: string, id: string) => void) | undefined;
}

const dash = <Text tone="muted">{EMPTY}</Text>;
const time = (iso: string | null) => (iso ? <Text size="sm" variant="number">{utcText(iso).replace(" UTC", "")}</Text> : dash);

function State({ run }: { run: BoardRun }) {
  return <Badge label={RUN_LABEL[run.status]} tone={RUN_TONE[run.status]} dot={run.status === "running"} />;
}

function Chat({ run, onOpenSession }: { run: BoardRun; onOpenSession: (sessionId: string) => void }) {
  const session = run.session_id;
  return session ? <Button size="sm" variant="ghost" icon="message" label="Open chat" context={`of ${run.schedule_name}, ${utcText(run.started_at)}`} onPress={() => onOpenSession(session)} /> : dash;
}

function columns({ onOpenSession, onOpenSchedule }: RunListProps): DenseColumn<BoardRun>[] {
  const named: DenseColumn<BoardRun>[] = onOpenSchedule
    ? [
        {
          key: "schedule",
          header: "Schedule",
          primary: true,
          cell: (run) => <Text size="sm">{run.schedule_name}</Text>,
        },
        { key: "bot", header: "Agent", drop: 2, cell: (run) => <Text size="sm">{run.bot_name}</Text> },
      ]
    : [];
  return [
    ...named,
    { key: "due", header: "Due (UTC)", drop: 1, cell: (run) => time(run.due_at) },
    { key: "started", header: "Started (UTC)", primary: onOpenSchedule === undefined, cell: (run) => time(run.started_at) },
    { key: "duration", header: "Duration", align: "end", drop: 2, cell: (run) => <Text size="sm" variant="number">{durationText(run)}</Text> },
    { key: "state", header: "State", cell: (run) => <State run={run} /> },
    { key: "trigger", header: "Trigger", drop: 1, cell: (run) => <Text size="sm">{triggerKindText(run)}</Text> },
    {
      key: "error",
      header: "Error",
      clip: true,
      full: (run) => problemText(run) ?? "",
      cell: (run) => {
        const problem = problemText(run);
        return problem ? <Text size="sm" tone={run.status === "skipped" ? "muted" : "danger"}>{problem}</Text> : dash;
      },
    },
    { key: "chat", header: "Chat", control: true, cell: (run) => <Chat run={run} onOpenSession={onOpenSession} /> },
  ];
}

const DOT: Record<BoardRun["status"], DotTone> = { ok: "success", running: "info", failed: "danger", timeout: "danger", skipped: "muted" };

/** A run as a grouped row: its dot and word, when it started, and a chevron to the chat it opened. */
function rowOf(run: BoardRun, { onOpenSession, onOpenSchedule }: RunListProps): GroupRow {
  const problem = problemText(run);
  const session = run.session_id;
  const rest = [onOpenSchedule ? run.bot_name : null, triggerKindText(run), run.status === "ok" ? durationText(run) : null].filter(Boolean);
  return {
    id: `${run.bot_id}:${run.run_id}`,
    lead: <Dot bare tone={DOT[run.status] ?? "muted"} label={RUN_LABEL[run.status]} />,
    title: onOpenSchedule ? run.schedule_name : utcText(run.started_at),
    second: <Parts items={[RUN_LABEL[run.status], onOpenSchedule ? utcText(run.started_at) : null]} />,
    meta: <Parts items={rest} />,
    below: problem ? <Text size="sm" tone={run.status === "skipped" ? "muted" : "danger"} lines={2}>{problem}</Text> : undefined,
    onPress: session ? () => onOpenSession(session) : undefined,
    openLabel: session ? "Open its chat" : undefined,
  };
}

export function RunList(props: RunListProps) {
  const { platform } = useDevice();
  return platform === "pc" ? (
    <DenseTable
      label={props.label}
      columns={columns(props)}
      rows={props.runs}
      rowKey={(run) => `${run.bot_id}:${run.run_id}`}
      onOpen={props.onOpenSchedule ? (run) => props.onOpenSchedule?.(run.bot_id, run.schedule_id) : undefined}
      openLabel={(run) => `Open the schedule ${run.schedule_name}`}
    />
  ) : (
    <GroupList label={props.label} rows={props.runs.map((run) => rowOf(run, props))} />
  );
}
