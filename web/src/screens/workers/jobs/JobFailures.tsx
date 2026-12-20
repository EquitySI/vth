import type { JobDetail } from "../../../design/contract/workers";
import { Button, Card, Dialog, KeyValue, Notice, Stack, Text } from "../../../design/primitives";
import { formatBytes } from "../../datasets/format";
import { formatAgo, formatDateTime } from "../../shared/format";
import { IMPORT_FAILED_TEXT, MARK_LOST_WHAT, SPOOLED_TEXT, STOP_SENT, STOP_UNKNOWN_TEXT, UNVERIFIABLE_NEXT, UNVERIFIABLE_TEXT } from "./jobs";
import { canMarkLost, canRetryImport } from "./machine";

// What the main cannot confirm about a job on a worker (UX-10 W4, DIST-08): a stop sent and not confirmed (Check again
// beside Cancel, Mark as lost anyway with its confirm), a worker that does not answer (unverifiable, then lost after the window and a
// failed stop check), a result waiting in the worker's spool, and a result that failed its hash check (Retry import).
// Offline is never proof of stopped: nothing here says a job stopped because its worker is silent. Pure views.

export interface FailureNoticesProps {
  detail: JobDetail;
  whereName: string;
  now: Date;
  onMarkLost: () => void;
}

export function FailureNotices({ detail, whereName, now, onMarkLost }: FailureNoticesProps) {
  const { job } = detail;
  const unverifiable = job.state === "running" && Boolean(job.unverifiable_since) && job.stop === null;
  const heartbeat = detail.heartbeat_at ? new Date(detail.heartbeat_at).getTime() : null;
  const past = heartbeat !== null && now.getTime() - heartbeat > detail.heartbeat_window_s * 1000;
  return (
    <>
      {job.stop === "stop_unknown" ? (
        <Notice
          tone="warning"
          title={STOP_SENT}
          action={canMarkLost(job) ? { label: "Mark as lost anyway", onPress: onMarkLost, variant: "secondary" } : undefined}
        >
          {STOP_UNKNOWN_TEXT(whereName)}
        </Notice>
      ) : null}
      {unverifiable ? (
        <Notice tone="warning" icon="wifiOff" title={UNVERIFIABLE_TEXT(whereName, detail.missed ?? 1)}>
          {UNVERIFIABLE_NEXT(detail.heartbeat_window_s, past)}
        </Notice>
      ) : null}
      {job.result_state === "waiting" && detail.spooled ? (
        <Notice tone="info" icon="clock" title={SPOOLED_TEXT(whereName)}>
          {`It finished ${formatAgo(detail.spooled.finished_at, now)}. ${whereName} keeps the result (${formatBytes(detail.spooled.bytes)}) in its spool and sends it when the main reaches it again; the main then checks its hash and imports it.`}
        </Notice>
      ) : null}
    </>
  );
}

export interface MarkLostDialogProps {
  jobId: string;
  whereName: string;
  busy?: boolean | undefined;
  onClose: () => void;
  onConfirm: () => unknown;
}

export function MarkLostDialog({ jobId, whereName, busy, onClose, onConfirm }: MarkLostDialogProps) {
  return (
    <Dialog
      title={`Mark job ${jobId} as lost?`}
      tone="danger"
      icon="wifiOff"
      dismissible={!busy}
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" label="Keep waiting" onPress={onClose} />
          <Button variant="danger" label="Mark as lost" busy={busy} onPress={() => void onConfirm()} />
        </>
      }
    >
      <Stack gap={2}>
        <Text>{MARK_LOST_WHAT(whereName)}</Text>
        <Text tone="muted" size="sm">{`Nothing is sent to ${whereName}. Mark it lost only when you know the job stopped there, or when running it twice does no harm: a compute job is side-effect free.`}</Text>
      </Stack>
    </Dialog>
  );
}

export interface ImportFailedProps {
  detail: JobDetail;
  whereName: string;
  now: Date;
  importing?: boolean | undefined;
  onRetryImport: () => unknown;
}

/** The result card of a job whose result failed its hash check; null for any other job. */
export function ImportFailedResult({ detail, whereName, now, importing, onRetryImport }: ImportFailedProps) {
  const failure = detail.import_failure;
  if (!canRetryImport(detail.job) || !failure) {
    return null;
  }
  return (
    <Card title="Result">
      <Stack gap={2}>
        <Notice tone="danger" title={IMPORT_FAILED_TEXT}>
          {`${whereName} finished the job, but the result the main pulled has another hash than ${whereName} announced: it may have been cut or changed on the way. The main's runs are as they were. Retry import pulls it again and checks it again.`}
        </Notice>
        <KeyValue
          columns={1}
          items={[
            { label: "Announced hash", value: failure.expected.slice(0, 16), mono: true },
            { label: "Hash received", value: failure.got.slice(0, 16), mono: true },
            { label: "Result size", value: formatBytes(failure.bytes) },
            { label: "Checked", value: `${formatDateTime(failure.at)}, ${formatAgo(failure.at, now)}` },
          ]}
        />
        <Stack direction="row" gap={2}>
          <Button label="Retry import" icon="refresh" mainOnly busy={importing} onPress={() => void onRetryImport()} />
        </Stack>
      </Stack>
    </Card>
  );
}
