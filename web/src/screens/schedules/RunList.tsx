import { useState } from "react";
import { LOG_LINES, type BoardRun, type RunLog } from "../../design/contract/schedules";
import { Badge, Button, DenseTable, Dialog, Dot, GroupList, KeyValue, LogPanel, Notice, Parts, Skeleton, Stack, StatusChip, Text, useDevice, type DenseColumn, type DotTone, type GroupRow } from "../../design/primitives";
import { copyText } from "../../design/primitives/clipboard";
import { useNow } from "../shared/clock";
import { EMPTY } from "../shared/format";
import { useResource } from "../shared/resource";
import { RUN_LABEL, RUN_TONE, durationText, exitOf, problemCode, problemText, triggerKindText, utcText } from "./format";

// Runs as a list: when each was due and started, how long it took, how it ended, what started it, what went wrong,
// and the chat it opened. A command run opens no chat: it has its exit code and its log. The PC has a table; the app
// has rows.

export interface RunListProps {
  /** The list's name, read by screen readers. */
  label: string;
  runs: readonly BoardRun[];
  onOpenSession: (sessionId: string) => void;
  /** Reads a command run's log; left out, no log is offered. */
  onLog?: ((bot: string, runId: string, signal?: AbortSignal) => Promise<RunLog>) | undefined;
  /** Left out on a schedule's own page, which drops the schedule and bot columns. */
  onOpenSchedule?: ((bot: string, id: string) => void) | undefined;
}

const dash = <Text tone="muted">{EMPTY}</Text>;
const time = (iso: string | null) => (iso ? <Text size="sm" variant="number">{utcText(iso).replace(" UTC", "")}</Text> : dash);

function State({ run }: { run: BoardRun }) {
  return <Badge label={RUN_LABEL[run.status]} tone={RUN_TONE[run.status]} dot={run.status === "running"} />;
}

/** Where a run's output is: the chat it opened, or the log it kept. */
export function RunOutput({ run, onOpenSession, onOpenLog }: { run: BoardRun; onOpenSession: (sessionId: string) => void; onOpenLog?: ((run: BoardRun) => void) | undefined }) {
  if (run.kind === "command") {
    return run.has_log && onOpenLog ? <Button size="sm" variant="ghost" icon="terminal" label="Log" context={`of ${run.schedule_name}, ${utcText(run.started_at)}`} onPress={() => onOpenLog(run)} /> : dash;
  }
  const session = run.session_id;
  return session ? <Button size="sm" variant="ghost" icon="message" label="Open chat" context={`of ${run.schedule_name}, ${utcText(run.started_at)}`} onPress={() => onOpenSession(session)} /> : dash;
}

/** A command run's exit code as a chip; a dash for an agent run and one with no exit. */
export function ExitChip({ run }: { run: BoardRun }) {
  const exit = exitOf(run);
  return exit ? <StatusChip label={exit.label} tone={exit.tone} /> : dash;
}

/** What went wrong, after the code of a command that did not start. */
export function RunProblem({ run }: { run: BoardRun }) {
  const problem = problemText(run);
  const code = problemCode(run);
  if (!problem) {
    return dash;
  }
  const text = <Text size="sm" tone={run.status === "skipped" ? "muted" : "danger"}>{problem}</Text>;
  return code ? (
    <>
      <Badge label={code} tone="danger" quiet verbatim /> {text}
    </>
  ) : (
    text
  );
}

/** Whether a list needs the Exit column, and what its last column is called: Chat, Log, or both. */
export function outputOf(runs: readonly BoardRun[]): { exit: boolean; header: string } {
  const exit = runs.some((run) => run.kind === "command");
  return { exit, header: !exit ? "Chat" : runs.some((run) => run.kind === "agent") ? "Chat or log" : "Log" };
}

/** The log viewer: how the run ended and the last lines of its output, in a box that scrolls on its own. */
function LogBody({ run, onLog, onClose }: { run: BoardRun; onLog: NonNullable<RunListProps["onLog"]>; onClose: () => void }) {
  const now = useNow();
  const { state, retry } = useResource((signal) => onLog(run.bot_id, run.run_id, signal), { now: () => now.toISOString() });
  const [copied, setCopied] = useState(false);
  const exit = exitOf(run);
  const lines = state.data?.lines ?? [];
  return (
    <Dialog
      title={`Log of ${run.schedule_name}`}
      icon="terminal"
      size="wide"
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" icon={copied ? "check" : "copy"} label={copied ? "Copied" : "Copy log"} disabled={lines.length === 0} onPress={() => void copyText(lines.join("\n")).then(setCopied)} />
          <Button label="Close" onPress={onClose} />
        </>
      }
    >
      <Stack gap={3}>
        <KeyValue
          columns="line"
          items={[
            { label: "State", value: <State run={run} /> },
            { label: "Exit", value: exit ? <StatusChip label={exit.label} tone={exit.tone} /> : EMPTY },
            { label: "Started", value: utcText(run.started_at) },
            { label: "Duration", value: durationText(run) },
          ]}
        />
        {state.status === "loading" ? (
          <Skeleton label="Loading the log" rows={8} slow={state.slow} />
        ) : state.data === null ? (
          <Notice tone="danger" title="The log could not be read" action={{ label: "Try again", onPress: retry }}>
            {state.error?.message ?? "The PC did not answer."}
          </Notice>
        ) : (
          <Stack gap={2}>
            <LogPanel label={`Log of ${run.schedule_name}, ${utcText(run.started_at)}`} rows={12} empty="The script wrote nothing." lines={lines.map((text) => ({ text }))} />
            {lines.length >= LOG_LINES ? <Text size="sm" tone="muted">{`The last ${LOG_LINES} lines.`}</Text> : null}
            {lines.some((line) => line.includes("[secret]")) ? <Text size="sm" tone="muted">Secret values are removed from logs.</Text> : null}
          </Stack>
        )}
      </Stack>
    </Dialog>
  );
}

/** The log a list has open: `open` for its rows, and the viewer to draw beside it. */
export function useRunLog(onLog: RunListProps["onLog"]) {
  const [run, setRun] = useState<BoardRun | null>(null);
  return {
    open: onLog ? setRun : undefined,
    viewer: run && onLog ? <LogBody key={run.run_id} run={run} onLog={onLog} onClose={() => setRun(null)} /> : null,
  };
}

type OpenLog = ((run: BoardRun) => void) | undefined;

function columns({ runs, onOpenSession, onOpenSchedule }: RunListProps, onOpenLog: OpenLog): DenseColumn<BoardRun>[] {
  const output = outputOf(runs);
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
    ...(output.exit ? [{ key: "exit", header: "Exit", cell: (run: BoardRun) => <ExitChip run={run} /> }] : []),
    { key: "trigger", header: "Trigger", drop: 1, cell: (run) => <Text size="sm">{triggerKindText(run)}</Text> },
    {
      key: "error",
      header: "Error",
      clip: true,
      full: (run) => problemText(run) ?? "",
      cell: (run) => <RunProblem run={run} />,
    },
    { key: "chat", header: output.header, control: true, cell: (run) => <RunOutput run={run} onOpenSession={onOpenSession} onOpenLog={onOpenLog} /> },
  ];
}

const DOT: Record<BoardRun["status"], DotTone> = { ok: "success", running: "info", failed: "danger", timeout: "danger", skipped: "muted" };

/** A run as a grouped row: its dot and word, when it started, and a chevron to the chat it opened or the log it kept. */
function rowOf(run: BoardRun, { onOpenSession, onOpenSchedule }: RunListProps, onOpenLog: OpenLog): GroupRow {
  const problem = problemText(run);
  const session = run.session_id;
  const log = run.has_log ? onOpenLog : undefined;
  const exit = exitOf(run);
  const rest = [onOpenSchedule ? run.bot_name : null, triggerKindText(run), run.status === "ok" ? durationText(run) : null, exit ? `Exit ${exit.label}` : null].filter(Boolean);
  return {
    id: `${run.bot_id}:${run.run_id}`,
    lead: <Dot bare tone={DOT[run.status] ?? "muted"} label={RUN_LABEL[run.status]} />,
    title: onOpenSchedule ? run.schedule_name : utcText(run.started_at),
    second: <Parts items={[RUN_LABEL[run.status], onOpenSchedule ? utcText(run.started_at) : null]} />,
    meta: <Parts items={rest} />,
    below: problem ? <Text size="sm" tone={run.status === "skipped" ? "muted" : "danger"} lines={2}>{problem}</Text> : undefined,
    onPress: log ? () => log(run) : session ? () => onOpenSession(session) : undefined,
    openLabel: log ? "Open its log" : session ? "Open its chat" : undefined,
  };
}

export function RunList(props: RunListProps) {
  const { platform } = useDevice();
  const log = useRunLog(props.onLog);
  return (
    <>
      {platform === "pc" ? (
        <DenseTable
          label={props.label}
          columns={columns(props, log.open)}
          rows={props.runs}
          rowKey={(run) => `${run.bot_id}:${run.run_id}`}
          onOpen={props.onOpenSchedule ? (run) => props.onOpenSchedule?.(run.bot_id, run.schedule_id) : undefined}
          openLabel={(run) => `Open the schedule ${run.schedule_name}`}
        />
      ) : (
        <GroupList label={props.label} rows={props.runs.map((run) => rowOf(run, props, log.open))} />
      )}
      {log.viewer}
    </>
  );
}
