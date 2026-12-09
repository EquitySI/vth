import type { BoardRun, SchedulesApi } from "../../design/contract/schedules";
import { Badge, Button, Card, DenseTable, Notice, Skeleton, Stack, Text } from "../../design/primitives";
import { useResource } from "../shared/resource";
import { RUN_LABEL, RUN_TONE, durationText, problemText, utcText } from "./format";

// A bot's latest runs on its page (Spec 16 section 18.22): `bots schedules board --bot ID --range 7d`, the newest 10 runs
// that opened a chat, each with its schedule's name, its status, its start, its duration and a link to its chat; a failed
// or timed-out run shows its error's message. The part loads and fails on its own.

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
  const rows: BoardRun[] = state.data?.runs.filter((run) => run.session_id !== null).slice(0, RECENT_RUNS) ?? [];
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
                { key: "state", header: "Status", cell: (run) => <Badge label={RUN_LABEL[run.status]} tone={RUN_TONE[run.status]} dot={run.status === "running"} /> },
                { key: "duration", header: "Duration", align: "end", cell: (run) => <Text size="sm" variant="number">{durationText(run)}</Text> },
                {
                  key: "error",
                  header: "Error",
                  clip: true,
                  full: (run) => problemText(run) ?? "",
                  cell: (run) => {
                    const problem = problemText(run);
                    return problem ? <Text size="sm" tone="danger">{problem}</Text> : <Text tone="muted">-</Text>;
                  },
                },
              ]}
              rows={rows}
              rowKey={(run) => run.run_id}
              onOpen={(run) => run.session_id && onOpenSession(run.session_id)}
              openLabel={(run) => `Open the chat of the run started ${utcText(run.started_at)}`}
            />
          )}
          <Stack align="start">
            <Button variant="link" label="All runs and schedules" onPress={onAllRuns} />
          </Stack>
        </Stack>
      )}
    </Card>
  );
}
