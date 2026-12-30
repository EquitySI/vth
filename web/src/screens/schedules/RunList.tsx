import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { scheduleNodes } from "../../api/nodes";
import { LOG_LINES, type BoardRun, type RunLog } from "../../design/contract/schedules";
import { Badge, Button, CellLink, CellText, DataTable, Dialog, KeyValue, LogPanel, Notice, Skeleton, Stack, StatusChip, Text, type DataColumn, type StatusTone } from "../../design/primitives";
import { copyText } from "../../design/primitives/clipboard";
import { useNow } from "../shared/clock";
import { EMPTY } from "../shared/format";
import { useResource } from "../shared/resource";
import { NodeName } from "../workers/parts";
import { workerAddress } from "../workers/workers";
import { dueText, durationText, exitOf, limitReached, problemCode, triggerKindText, utcText } from "./format";
import { isLost, isPlacementSkip, runNode, runProblem, runStateText, type NodeView, type ScheduleNodes } from "./node";
import { useScheduleNodes } from "./useNodes";

// Runs as a table: when each was due and started, how long it took, how it ended, what started it, what went wrong,
// and the chat it opened. A command run opens no chat: it has its exit code, its log, the node it ran on and, when a
// worker ran it, its job.

export interface RunListProps {
  /** The list's name, read by screen readers. */
  label: string;
  runs: readonly BoardRun[];
  onOpenSession: (sessionId: string) => void;
  /** Reads a command run's log; left out, no log is offered. */
  onLog?: ((bot: string, runId: string, signal?: AbortSignal) => Promise<RunLog>) | undefined;
  /** Left out on a schedule's own page, which drops the schedule and bot columns. */
  onOpenSchedule?: ((bot: string, id: string) => void) | undefined;
  /** The main and its workers, for the names of the nodes; without them the main is "This main" and a worker its id. */
  nodes?: ScheduleNodes | null | undefined;
  /** The page of the worker a run ran on, by its node id. */
  onOpenNode?: ((id: string) => void) | undefined;
  /** The job of a run sent to a worker. */
  onOpenJob?: ((id: string) => void) | undefined;
}

const dash = <Text tone="muted">{EMPTY}</Text>;

const TONE: Record<BoardRun["status"], StatusTone> = { ok: "success", running: "info", failed: "danger", timeout: "danger", skipped: "muted" };

function State({ run }: { run: BoardRun }) {
  return <StatusChip label={runStateText(run)} tone={TONE[run.status]} />;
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
  const problem = runProblem(run);
  const code = problemCode(run);
  if (!problem) {
    return dash;
  }
  const text = <Text size="sm" tone={run.status === "skipped" || isLost(run) ? "muted" : "danger"}>{problem}</Text>;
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

/** The worker of a run, in a list that does not say how to open a worker's page. */
function WorkerNode({ run, nodes }: { run: BoardRun; nodes: ScheduleNodes | null }) {
  const navigate = useNavigate();
  return nodeCell(run, 0, { nodes, onOpenNode: (id) => navigate(workerAddress(id)) });
}

/** The log viewer: how the run ended, when it was due, where it ran and the last lines of its output, in a box that scrolls
 * on its own. A list that did not read the names of the nodes (none of its runs names a worker, or it has no Node column)
 * leaves them to the viewer. */
function LogBody({ run, onLog, nodes, onOpenNode, onClose }: { run: BoardRun; onLog: NonNullable<RunListProps["onLog"]>; onClose: () => void } & Pick<RunListProps, "nodes" | "onOpenNode">) {
  const now = useNow();
  const read = useScheduleNodes(scheduleNodes, nodes ? null : "none");
  const known = nodes ?? read;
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
            { label: "Due", value: dueText(run) },
            { label: "Node", value: run.node_id && !onOpenNode ? <WorkerNode run={run} nodes={known} /> : nodeCell(run, 0, { nodes: known, onOpenNode }) },
          ]}
        />
        {run.status === "timeout" ? (
          <Notice tone="warning" title={limitReached(run.duration_ms)}>
            The script and its child processes were stopped.
          </Notice>
        ) : null}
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

/** The log a list has open: `open` for its rows, and the viewer to draw beside it. `at` is what the list knows of the nodes. */
export function useRunLog(onLog: RunListProps["onLog"], at: Pick<RunListProps, "nodes" | "onOpenNode"> = {}) {
  const [run, setRun] = useState<BoardRun | null>(null);
  return {
    open: onLog ? setRun : undefined,
    viewer: run && onLog ? <LogBody key={run.run_id} run={run} onLog={onLog} nodes={at.nodes} onOpenNode={at.onOpenNode} onClose={() => setRun(null)} /> : null,
  };
}

const none = <CellText tone="muted">{EMPTY}</CellText>;
const time = (iso: string | null) => (iso ? <CellText number>{utcText(iso).replace(" UTC", "")}</CellText> : none);
const ofRun = (run: BoardRun) => `${run.schedule_name}, ${utcText(run.started_at)}`;

/** The chat a run opened, or the log it kept, and beside it the job of a run a worker had. */
function outputCell(run: BoardRun, tab: 0 | -1, { onOpenSession, onOpenJob }: RunListProps, onOpenLog: ((run: BoardRun) => void) | undefined) {
  if (run.kind !== "command") {
    const session = run.session_id;
    return session ? <CellLink label={`Open chat of ${ofRun(run)}`} tab={tab} onPress={() => onOpenSession(session)}>Open chat</CellLink> : none;
  }
  const log = run.has_log && onOpenLog ? <CellLink label={`Log of ${ofRun(run)}`} tab={tab} onPress={() => onOpenLog(run)}>Log</CellLink> : null;
  const job = run.job_id;
  if (job === null || !onOpenJob) {
    return log ?? none;
  }
  return (
    <Stack direction="row" gap={2} align="center">
      {log}
      <CellLink label={`Open job ${job} of ${ofRun(run)}`} tab={tab} onPress={() => onOpenJob(job)}>Job</CellLink>
    </Stack>
  );
}

/** The whole name of a node on hover, and that it is the main: the column has room for the name alone. */
const nodeTitle = (node: NodeView | null) => (node === null || node.name === "" ? undefined : node.main ? `${node.name} (main)` : node.name);

/** Where a run ran: the main by its name, or a worker whose name opens its page. */
function nodeCell(run: BoardRun, tab: 0 | -1, { nodes, onOpenNode }: Pick<RunListProps, "nodes" | "onOpenNode">) {
  const node = runNode(run, nodes ?? null);
  if (node === null) {
    return none;
  }
  if (node.main) {
    return node.name === "" ? <CellText tone="muted">This main</CellText> : <NodeName name={node.name} />;
  }
  return <NodeName name={node.name} tab={tab} onPress={onOpenNode ? () => onOpenNode(node.id) : undefined} />;
}

function columns(props: RunListProps, onOpenLog: ((run: BoardRun) => void) | undefined): DataColumn<BoardRun>[] {
  const { runs, onOpenSchedule } = props;
  const output = outputOf(runs);
  // A run skipped for its worker or lost with it has a longer state, and a reason that must stay in view.
  const placed = runs.some((run) => isPlacementSkip(run) || isLost(run));
  const commands: DataColumn<BoardRun>[] = output.exit
    ? [
        { id: "exit", label: "Exit", priority: 1, width: 72, render: (run) => <ExitChip run={run} /> },
        // Beside the settings of a schedule there is less room: the node stays, the error is cut or goes first.
        { id: "node", label: "Node", priority: 2, width: 120, title: (run) => nodeTitle(runNode(run, props.nodes ?? null)), render: (run, cell) => nodeCell(run, cell.tab, props) },
      ]
    : [];
  const named: DataColumn<BoardRun>[] = onOpenSchedule
    ? [
        {
          id: "schedule",
          label: "Schedule",
          priority: 1,
          minWidth: 180,
          primary: true,
          title: (run) => run.schedule_name,
          render: (run, cell) => (
            <CellLink tab={cell.tab} label={`Open the schedule ${run.schedule_name}`} onPress={() => onOpenSchedule(run.bot_id, run.schedule_id)}>
              {run.schedule_name}
            </CellLink>
          ),
        },
        { id: "bot", label: "Agent", priority: placed ? 3 : 2, width: 150, title: (run) => run.bot_name, render: (run) => <CellText>{run.bot_name}</CellText> },
      ]
    : [];
  return [
    ...named,
    { id: "due", label: "Due (UTC)", priority: output.exit ? 3 : 2, width: 150, render: (run) => time(run.due_at) },
    { id: "started", label: "Started (UTC)", priority: 1, width: 150, primary: onOpenSchedule === undefined, render: (run) => time(run.started_at) },
    { id: "duration", label: "Duration", align: "end", priority: 3, width: 90, render: (run) => <CellText number>{durationText(run)}</CellText> },
    { id: "state", label: "State", priority: 1, width: placed ? 210 : 110, title: runStateText, render: (run) => <State run={run} /> },
    ...commands,
    { id: "trigger", label: "Trigger", priority: output.exit ? 3 : 2, width: 130, render: (run) => <CellText>{triggerKindText(run)}</CellText> },
    {
      id: "error",
      label: "Error",
      priority: placed ? 1 : output.exit ? 2 : 3,
      minWidth: placed ? 160 : output.exit ? 120 : 200,
      title: (run) => runProblem(run) ?? undefined,
      render: (run) => <RunProblem run={run} />,
    },
    { id: "output", label: output.header, priority: 1, width: output.exit ? 100 : 120, render: (run, cell) => outputCell(run, cell.tab, props, onOpenLog) },
  ];
}

export function RunList(props: RunListProps) {
  const log = useRunLog(props.onLog, props);
  return (
    <>
      <DataTable
        label={props.label}
        columns={columns(props, log.open)}
        rows={props.runs}
        rowKey={(run) => `${run.bot_id}:${run.run_id}`}
        onOpen={props.onOpenSchedule ? (run) => props.onOpenSchedule?.(run.bot_id, run.schedule_id) : undefined}
        openLabel={(run) => `Open the schedule ${run.schedule_name}`}
        copyId={(run) => run.run_id}
        footer={{ total: props.runs.length, noun: "runs" }}
      />
      {log.viewer}
    </>
  );
}
