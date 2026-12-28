import type { PlacedSchedule, Worker } from "../../design/contract/workers";
import { Card, DenseTable, EmptyState, Notice, Stack, StatusChip, Text, type DenseColumn, type StatusTone } from "../../design/primitives";
import { nextText, utcText, RUN_LABEL } from "../schedules/format";

// "Schedules placed here": the schedules whose runs go to this node, on a worker's page and on the main's own (every
// agent task, and each command that names the main). Each opens its schedule. While a worker is not ready their runs
// are skipped, and the section says so. A remote sees the same list: nothing here is managed.

const TONE: Record<NonNullable<PlacedSchedule["last_run"]>["status"], StatusTone> = { ok: "success", running: "info", failed: "danger", timeout: "danger", skipped: "muted" };

export interface PlacedSchedulesProps {
  /** Null when they could not be read. */
  schedules: readonly PlacedSchedule[] | null;
  /** The node's name. */
  name: string;
  /** Null on the main's own page. */
  worker: Pick<Worker, "state"> | null;
  onOpen: (bot: string, id: string) => void;
}

const COLUMNS: DenseColumn<PlacedSchedule>[] = [
  { key: "name", header: "Schedule", primary: true, share: 20, cell: (row) => <Text weight="medium">{row.name}</Text> },
  { key: "agent", header: "Agent", share: 14, drop: 2, cell: (row) => <Text>{row.bot_name}</Text> },
  { key: "command", header: "Command", share: 14, cell: (row) => (row.command ? <Text variant="mono" size="sm" verbatim>{row.command}</Text> : <Text tone="muted" size="sm">Agent task</Text>) },
  { key: "when", header: "When", share: 18, clip: true, drop: 1, full: (row) => row.trigger_text, cell: (row) => <Text size="sm">{row.trigger_text}</Text> },
  { key: "next", header: "Next run", share: 16, drop: 2, cell: (row) => <Text variant="number" size="sm" tone={row.next_run_at ? undefined : "muted"}>{nextText(row)}</Text> },
  {
    key: "last",
    header: "Last run",
    share: 18,
    full: (row) => (row.last_run ? utcText(row.last_run.started_at) : ""),
    cell: (row) => (row.last_run ? <StatusChip label={RUN_LABEL[row.last_run.status]} tone={TONE[row.last_run.status]} /> : <Text tone="muted">Never run</Text>),
  },
];

export function PlacedSchedules({ schedules, name, worker, onOpen }: PlacedSchedulesProps) {
  return (
    <Card title="Schedules placed here">
      {schedules === null ? (
        <Text tone="muted">The schedules placed here could not be read.</Text>
      ) : schedules.length === 0 ? (
        <EmptyState icon="calendar" title="No schedule runs here" headingLevel={3}>
          <Text tone="muted">Choose this machine in a command schedule's Runs on.</Text>
        </EmptyState>
      ) : (
        <Stack gap={2}>
          {worker !== null && worker.state !== "connected" ? <Notice tone="warning" icon="wifiOff" title={`These schedules are skipped while ${name} is not ready.`} /> : null}
          <Text tone="muted" size="sm">
            {worker === null
              ? `The schedules that run on ${name}, the main: every agent task, and each command that names the main.`
              : `The command schedules that name ${name}. A run is never moved to another machine: when ${name} is not ready at its time, it is skipped.`}
          </Text>
          <DenseTable
            label={`Schedules placed on ${name}`}
            columns={COLUMNS}
            rows={schedules}
            rowKey={(row) => `${row.bot_id}:${row.id}`}
            onOpen={(row) => onOpen(row.bot_id, row.id)}
            openLabel={(row) => `Open schedule ${row.name}`}
          />
        </Stack>
      )}
    </Card>
  );
}
