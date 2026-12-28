import type { BoardRun, SchedulesApi } from "../../design/contract/schedules";
import { Badge, Button, Card, DenseTable, Notice, Skeleton, Stack, Text } from "../../design/primitives";
import { useResource } from "../shared/resource";
import { RUN_TONE, durationText, utcText } from "./format";
import { runProblem, runStateText } from "./node";
import { ExitChip, RunOutput, RunProblem, outputOf, useRunLog } from "./RunList";

// A bot's latest runs on its page (Spec 16 sections 18.22 and 18.23): `bots schedules board --bot ID --range 7d`, the newest
// 10 runs, each with its schedule's name, its status, its start, its duration and a link to the chat it opened or, for a
// command run, its exit code and its log; a failed or timed-out run shows its error's message. A run with neither (a
// skipped one, a command that did not start) is listed too. The part loads and fails on its own.

/** Runs shown on the bot's page; the runs board has the rest. */
export const RECENT_RUNS = 10;

export interface BotRunsProps {
  api: SchedulesApi;
  now: () => string;
  bot: string;
  onOpenSession: (sessionId: string) => void;
  onAllRuns: () => void;
}

export function BotRuns({ api, now, bot, onOpenSession, onAllRuns }: BotRunsProps) {
  const board = useResource((signal) => api.board("7d", bot, null, signal), { now });
  const { state } = board;
  const rows: BoardRun[] = state.data?.runs.slice(0, RECENT_RUNS) ?? [];
  const log = useRunLog(api.log);
  const output = outputOf(rows);
  return (
    <Card title="Schedule runs" headingLevel={2}>
      {state.status === "loading" ? (
        <Skeleton label="Loading the schedule runs" shape="table" rows={3} slow={state.slow} />
      ) : state.data === null ? (
        <Notice tone="danger" title="The runs did not load" action={{ label: "Try again", onPress: board.retry }}>
          {state.error?.message ?? "The PC did not answer."}
        </Notice>
      ) : (
        <Stack gap={3}>
          {rows.length === 0 ? (
            <Text tone="muted">No scheduled runs in the last 7 days.</Text>
          ) : (
            <DenseTable
              label="Schedule runs"
              columns={[
                { key: "schedule", header: "Schedule", primary: true, clip: true, full: (run) => run.schedule_name, cell: (run) => run.schedule_name },
                { key: "started", header: "Started (UTC)", cell: (run) => <Text size="sm" variant="number">{utcText(run.started_at).replace(" UTC", "")}</Text> },
                { key: "state", header: "Status", cell: (run) => <Badge label={runStateText(run)} tone={RUN_TONE[run.status]} dot={run.status === "running"} /> },
                ...(output.exit ? [{ key: "exit", header: "Exit", cell: (run: BoardRun) => <ExitChip run={run} /> }] : []),
                { key: "duration", header: "Duration", align: "end", cell: (run) => <Text size="sm" variant="number">{durationText(run)}</Text> },
                {
                  key: "error",
                  header: "Error",
                  clip: true,
                  full: (run) => runProblem(run) ?? "",
                  cell: (run) => <RunProblem run={run} />,
                },
                { key: "output", header: output.header, control: true, cell: (run) => <RunOutput run={run} onOpenSession={onOpenSession} onOpenLog={log.open} /> },
              ]}
              rows={rows}
              rowKey={(run) => run.run_id}
            />
          )}
          <Stack align="start">
            <Button variant="link" label="All runs and schedules" onPress={onAllRuns} />
          </Stack>
        </Stack>
      )}
      {log.viewer}
    </Card>
  );
}
