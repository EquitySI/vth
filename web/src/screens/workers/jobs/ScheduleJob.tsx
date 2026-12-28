import type { JobDetail, JobSchedule } from "../../../design/contract/workers";
import { Button, Card, KeyValue, Notice, Stack, Text } from "../../../design/primitives";
import { formatDuration } from "../../shared/format";

// A job of the kind Schedule: the run of a command schedule the main sent to a worker. Its page names the schedule that
// started it, its result is the command's exit code with the log kept with the run, and it is never retried.

export const SCHEDULE_NOT_RETRIED = "A schedule run is not retried: a command may have side effects. It runs again at its next time or with Run now.";

const LOST_WITH = (worker: string) => `The main lost contact with ${worker} while this ran. It may still have run there. Nothing was retried.`;

export type OpenSchedule = (bot: string, id: string) => void;

export function ScheduleOrigin({ schedule, onOpen }: { schedule: JobSchedule; onOpen: OpenSchedule }) {
  return (
    <Stack direction="row" gap={1} align="center" wrap>
      <Text>Started by schedule</Text>
      <Button variant="link" label={schedule.schedule_name} context="schedule page" onPress={() => onOpen(schedule.bot_id, schedule.schedule_id)} />
      <Text variant="mono" size="sm" tone="muted" verbatim>{schedule.run_id}</Text>
    </Stack>
  );
}

export function ScheduleResult({ detail, whereName, onOpen }: { detail: JobDetail; whereName: string; onOpen: OpenSchedule }) {
  const { job, schedule } = detail;
  if (job.state === "lost") {
    return (
      <Card title="Result">
        <Notice tone="warning" icon="wifiOff" title="Failed: worker lost">
          {LOST_WITH(whereName)}
        </Notice>
      </Card>
    );
  }
  if (!schedule?.ended) {
    return (
      <Card title="Result">
        {detail.error ? (
          <Text tone="danger">{detail.error.message}</Text>
        ) : (
          <Text tone="muted">{`No result yet: when the command ends, ${whereName} sends its exit code and log back, and the main keeps them with the run.`}</Text>
        )}
      </Card>
    );
  }
  return (
    <Card title="Result">
      <Stack gap={2}>
        {detail.error ? <Text tone="danger">{detail.error.message}</Text> : null}
        <KeyValue
          columns={1}
          items={[
            { label: "Exit", value: schedule.exit_code === null ? "none" : String(schedule.exit_code), mono: true },
            { label: "Duration", value: formatDuration(schedule.duration_ms) },
            { label: "Log", value: schedule.has_log ? "Kept with the run" : "None" },
          ]}
        />
        {schedule.has_log ? (
          <Stack direction="row" gap={2}>
            <Button variant="secondary" icon="terminal" label="Open the run's schedule" onPress={() => onOpen(schedule.bot_id, schedule.schedule_id)} />
          </Stack>
        ) : null}
      </Stack>
    </Card>
  );
}

/** In place of Retry. */
export function NotRetried() {
  return (
    <Card title="Retry">
      <Text size="sm">{SCHEDULE_NOT_RETRIED}</Text>
    </Card>
  );
}
