import type { ScreenState } from "../../../design/contract/common";
import type { Attempt, JobDetail, MainLink, RetryTarget } from "../../../design/contract/workers";
import { MAIN_TARGET, NOT_AVAILABLE } from "../../../design/contract/workers";
import { Badge, Button, Card, Columns, CopyCode, DenseTable, KeyValue, Menu, Notice, Screen, Skeleton, Stack, Steps, Text, useOnRemote, type DenseColumn, type MenuGroup, type StepItem } from "../../../design/primitives";
import { JobStateChip, LogPanel } from "../parts";
import { useNow } from "../../shared/clock";
import { formatAgo, formatClock, formatDateTime } from "../../shared/format";
import { canCancel, canCheckStop, canMarkLost, canRetry, startsText, stoppedAfterStarts, timelineOf, MAX_STARTS } from "./machine";
import { KIND_WORD, LOST_TEXT, RAN_ON_MAIN, RETRY_WHY, chipOf, durationOf, heartbeatText, namesOf } from "./jobs";
import { NotRetried, ScheduleOrigin, ScheduleResult, type OpenSchedule } from "./ScheduleJob";
import { FailureNotices, ImportFailedResult, MarkLostDialog } from "./JobFailures";

// The page of one job (UX-10 W2, PC): where it runs and why it was placed there, the states it went through, every
// attempt, the facts, the result (imported, failed, lost) and the tail of its log. Cancel while it runs (the answer may be
// "stop unknown": offline is never proof of stopped), Check again for that, and Retry on the same or another worker once
// it ended without a result. A pure view.

export interface JobLocal {
  /** What the last Cancel or Check again answered. */
  answer: "cancelled" | "stop_unknown" | null;
  /** A call that failed, in the server's words. */
  failure: string | null;
  copied: string | null;
}

export const NO_JOB_LOCAL: JobLocal = { answer: null, failure: null, copied: null };

export interface JobDetailViewProps {
  id: string;
  state: ScreenState<JobDetail>;
  /** Where a retry may go; null until read. */
  targets: readonly RetryTarget[] | null;
  local: JobLocal;
  /** The gallery draws the busy presses and the retry menu open. */
  cancelling?: boolean | undefined;
  checking?: boolean | undefined;
  retryOpen?: boolean | undefined;
  onCancel: () => unknown;
  onCheckStop: () => unknown;
  onRetry: (target: string) => unknown;
  /** DIST-08: Mark as lost anyway asks first; the confirm says what it means. */
  askLost?: boolean | undefined;
  markingLost?: boolean | undefined;
  importing?: boolean | undefined;
  onMarkLost?: (() => void) | undefined;
  onMarkLostClose?: (() => void) | undefined;
  onMarkLostConfirm?: (() => unknown) | undefined;
  onRetryImport?: (() => unknown) | undefined;
  onCopy: (text: string) => void;
  onOpenWorker: (id: string) => void;
  onOpenRun: (id: string) => void;
  onOpenSchedule: OpenSchedule;
  onJobs: () => void;
  onReload: () => void;
  /** The page's link to its main; left out, it answers. While it does not, the shell's banner says so and the page draws no error of its own. */
  link?: MainLink | undefined;
}

export function JobDetailView(props: JobDetailViewProps) {
  const { state, id } = props;
  const back = { label: "All jobs", onPress: props.onJobs };
  if (state.status === "loading" || (!state.data && state.status !== "error")) {
    return (
      <Screen title={`Job ${id}`} subtitle="Reading the job" back={back}>
        <Stack gap={3}>
          <Skeleton label="Loading the job" shape="detail" slow={state.slow} />
          <Skeleton label="Loading its attempts" shape="table" rows={3} slow={state.slow} />
        </Stack>
      </Screen>
    );
  }
  if (!state.data) {
    return (
      <Screen title={`Job ${id}`} back={back}>
        {props.link && props.link.state !== "connected" ? null : (
          <Notice tone="danger" title="The job did not load" action={{ label: "Try again", onPress: props.onReload }} secondaryAction={{ label: "All jobs", onPress: props.onJobs, variant: "secondary" }}>
            {state.error?.message ?? "The main did not answer."}
          </Notice>
        )}
      </Screen>
    );
  }
  return <Page {...props} detail={state.data} />;
}

function retryGroups(targets: readonly RetryTarget[], same: string | null): MenuGroup[] {
  const here = targets.filter((one) => one.target === same);
  const others = targets.filter((one) => one.target !== same);
  return [
    ...(here.length > 0
      ? [{ id: "here", items: here.map((one) => ({ id: one.target, label: "Retry here", icon: "refresh" as const, detail: `${one.name}: ${one.verdict}`, disabled: !one.ready })) }]
      : []),
    {
      id: "others",
      label: "On another worker",
      items: others.map((one) => ({
        id: one.target,
        label: one.target === MAIN_TARGET ? `${one.name} (the main)` : one.name,
        icon: "server" as const,
        detail: one.verdict,
        disabled: !one.ready,
      })),
    },
  ];
}

function Page(props: JobDetailViewProps & { detail: JobDetail }) {
  const { detail, local } = props;
  const now = useNow();
  const { job } = detail;
  const scheduled = job.kind === "schedule";
  const names = namesOf(detail);
  const where = job.worker_id ?? job.placement.target;
  const whereName = names(where);
  const onMain = where === MAIN_TARGET;
  const last = job.attempts.at(-1) ?? null;
  const cancel = canCancel(job);
  const check = canCheckStop(job);
  const markLost = canMarkLost(job);
  const retry = canRetry(job, detail.retryable);
  const remote = detail.viewed_from.from === "remote";
  // `jobs retry` and `jobs import` run at the main's own console only: a remote is not offered them (UX11-25).
  const onRemote = useOnRemote();
  const aside = (
    <Stack direction="row" gap={2}>
      {cancel ? <Button label="Cancel job" icon="stop" variant="danger" busy={props.cancelling} onPress={props.onCancel} /> : null}
      {check ? <Button label="Check again" icon="refresh" variant="secondary" mainOnly busy={props.checking} onPress={props.onCheckStop} /> : null}
      {markLost ? <Button label="Mark as lost anyway" icon="wifiOff" variant="secondary" popup="dialog" onPress={() => props.onMarkLost?.()} /> : null}
      {retry && !onRemote ? (
        <Menu
          label="Retry"
          text="Retry"
          icon="refresh"
          look="button"
          align="end"
          defaultOpen={props.retryOpen}
          disabled={props.targets === null}
          header={props.targets === null ? "Reading the workers" : `${job.attempts.length > 0 ? `Attempt ${job.attempts.length + 1}` : "Attempt 1"}: where to run it`}
          groups={props.targets ? retryGroups(props.targets, last?.worker_id ?? job.worker_id) : []}
          onPick={props.onRetry}
        />
      ) : null}
    </Stack>
  );
  const attemptColumns: DenseColumn<Attempt>[] = [
    { key: "n", header: "Attempt", primary: true, share: 10, cell: (row) => <Text variant="number">{`${row.n} of ${Math.max(scheduled ? 1 : MAX_STARTS, job.attempts.length)}`}</Text> },
    {
      key: "worker",
      header: "Worker",
      share: 16,
      control: true,
      cell: (row) =>
        row.worker_id === MAIN_TARGET ? (
          <Text>{`${detail.main_name} (main)`}</Text>
        ) : (
          <Button label={names(row.worker_id)} variant="link" context="worker page" onPress={() => props.onOpenWorker(row.worker_id)} />
        ),
    },
    { key: "started", header: "Started", share: 14, cell: (row) => <Text variant="number">{formatClock(row.started_at)}</Text> },
    { key: "ended", header: "Ended", share: 14, cell: (row) => <Text variant="number" tone={row.ended_at ? undefined : "muted"}>{row.ended_at ? formatClock(row.ended_at) : "not yet"}</Text> },
    { key: "state", header: "State", share: 14, cell: (row) => <JobStateChip state={row === last && (job.state === row.state || job.result_state === "import_failed") ? chipOf(job) : row.state} /> },
    { key: "reason", header: "Reason", share: 32, clip: true, full: (row) => row.reason ?? "", cell: (row) => <Text size="sm" tone="muted">{row.reason ?? ""}</Text> },
  ];
  const steps: StepItem[] = timelineOf(job).map((step) => ({
    id: step.id,
    label: step.label,
    state: step.state === "current" ? "running" : step.state === "todo" ? "waiting" : step.state,
    word: step.state === "current" ? "Now" : step.state === "todo" ? "Not yet" : step.state === "failed" ? "Ended" : "Done",
    note: step.at ? `${formatClock(step.at)}, ${formatAgo(step.at, now)}` : undefined,
  }));
  return (
    <Screen title={`Job ${job.id}`} subtitle={`${KIND_WORD[job.kind]}, created ${formatAgo(job.created_at, now)}${remote ? `. Seen from ${detail.viewed_from.remote_name ?? "a remote"}` : ""}`} back={{ label: "All jobs", onPress: props.onJobs }} aside={aside}>
      <Stack gap={3}>
        {props.link && props.link.state !== "connected" ? null : props.state.stale && props.state.error ? (
          <Notice tone="warning" title="The job could not be read again" action={{ label: "Try again", onPress: props.onReload }}>
            {`${props.state.error.message} Showing what was read ${formatAgo(props.state.fetched_at, now)}.`}
          </Notice>
        ) : null}
        <Stack direction="row" gap={2} align="center" wrap>
          <JobStateChip state={chipOf(job)} />
          <Badge label={KIND_WORD[job.kind]} quiet />
          {job.state === "queued" ? (
            <Text>{`Waits for ${whereName}`}</Text>
          ) : (
            <Stack direction="row" gap={1} align="center">
              <Text>{job.state === "running" || job.state === "placed" ? "On" : "Ran on"}</Text>
              {onMain ? <Text weight="medium">{`${detail.main_name}, the main`}</Text> : <Button label={whereName} variant="link" context="worker page" onPress={() => props.onOpenWorker(where)} />}
            </Stack>
          )}
          <Text tone="muted">{`Placed because: ${job.placement.reason}.`}</Text>
        </Stack>
        {detail.schedule ? <ScheduleOrigin schedule={detail.schedule} onOpen={props.onOpenSchedule} /> : null}
        <CopyCode label="Command" value={`vth ${job.command}`} copied={local.copied === `vth ${job.command}`} onCopy={() => props.onCopy(`vth ${job.command}`)} />
        {local.failure ? <Notice tone="danger" title={local.failure} /> : null}
        <FailureNotices detail={detail} whereName={whereName} now={now} />
        {local.answer === "cancelled" && job.state === "cancelled" ? <Notice tone="success" title={`Cancelled: ${whereName} confirmed the stop.`} /> : null}
        {stoppedAfterStarts(job, detail.starts) ? (
          <Notice tone="danger" title={`Started ${detail.starts?.max ?? MAX_STARTS} times and failed: stopped`}>
            {`${whereName} did not take it ${detail.starts?.max ?? MAX_STARTS} times in a row: ${job.attempts.at(-1)?.reason ?? "no reason given"}. No more start is tried. Fix the cause there, then retry.`}
          </Notice>
        ) : null}
        <Columns
          ratio="2:1"
          main={
            <Stack gap={3}>
              <Card title="States">
                <Steps label={`States of job ${job.id}`} steps={steps} dense />
              </Card>
              <Card title="Attempts">
                {job.attempts.length === 0 ? (
                  <Text tone="muted">{job.state === "cancelled" ? "No attempt: it was cancelled before it started." : "No attempt yet: it starts when the worker takes it."}</Text>
                ) : (
                  <Stack gap={2}>
                    <DenseTable label={`Attempts of job ${job.id}`} columns={attemptColumns} rows={job.attempts} rowKey={(row) => String(row.n)} />
                    <Text size="sm" tone="muted">{scheduled ? "A schedule run has one attempt: the main never starts it again. The schedule runs at its next time." : `A failed start is tried again on the same worker; after ${MAX_STARTS} failed starts the job stops. A retry by you is a new attempt.`}</Text>
                  </Stack>
                )}
              </Card>
              {job.result_state === "import_failed" && detail.import_failure ? (
                <ImportFailedResult detail={detail} whereName={whereName} now={now} importing={props.importing} onRetryImport={() => props.onRetryImport?.()} />
              ) : scheduled ? (
                <ScheduleResult detail={detail} whereName={whereName} onOpen={props.onOpenSchedule} />
              ) : (
                <Result detail={detail} whereName={whereName} now={now} onOpenRun={props.onOpenRun} />
              )}
              <Card title="Log">
                <Stack gap={2}>
                  <LogPanel label={`Log of job ${job.id}`} lines={detail.log.map((line) => ({ at: formatClock(line.at), text: line.text, error: line.error }))} />
                  <Text size="sm" tone="muted">The last lines the main and the worker wrote for this job. Times are this computer's.</Text>
                </Stack>
              </Card>
            </Stack>
          }
          side={
            <Stack gap={3}>
              <Card title="Facts">
                <KeyValue
                  columns={1}
                  items={[
                    { label: "Request id", value: job.request_id, mono: true },
                    { label: "Target", value: job.placement.asked === "auto" ? `Auto, placed on ${whereName}` : `${names(job.placement.asked)}, named` },
                    { label: "Started", value: job.started_at ? formatDateTime(job.started_at) : "not yet" },
                    { label: "Duration", value: durationOf(job, now) },
                    { label: "Heartbeat", value: heartbeatText(detail, now) },
                    ...(detail.starts ? [{ label: "Start", value: startsText(detail.starts) }] : []),
                    { label: "Worker state", value: onMain ? "the main" : detail.worker ? `${detail.worker.state}: ${detail.worker.reason}` : "unchecked" },
                  ]}
                />
              </Card>
              {scheduled && (job.state === "lost" || job.state === "failed") ? <NotRetried /> : null}
              {retry ? (
                <Card title="Retry">
                  <Stack gap={2}>
                    <Text size="sm">{RETRY_WHY}</Text>
                    <Text size="sm" tone="muted">{`Retry here runs it on ${whereName} again; another worker must have what the job needs. The new try is attempt ${job.attempts.length + 1}.`}</Text>
                  </Stack>
                </Card>
              ) : null}
            </Stack>
          }
        />
      </Stack>
      {props.askLost ? (
        <MarkLostDialog jobId={job.id} whereName={whereName} busy={props.markingLost} onClose={() => props.onMarkLostClose?.()} onConfirm={() => props.onMarkLostConfirm?.()} />
      ) : null}
    </Screen>
  );
}

function Result({ detail, whereName, now, onOpenRun }: { detail: JobDetail; whereName: string; now: Date; onOpenRun: (id: string) => void }) {
  const { job } = detail;
  if (job.state === "succeeded" && detail.result) {
    const result = detail.result;
    return (
      <Card title="Result">
        <Stack gap={2}>
          <Stack direction="row" gap={1} align="center" wrap>
            <Text>Result imported into run</Text>
            <Button label={result.run_id} variant="link" context="run page" onPress={() => onOpenRun(result.run_id)} />
          </Stack>
          <KeyValue
            columns={1}
            items={[
              { label: "Hash check", value: result.hash === NOT_AVAILABLE ? NOT_AVAILABLE : result.hash_ok ? "checked: it matches what the worker sent" : "differs" },
              ...(result.hash === NOT_AVAILABLE ? [] : [{ label: "SHA-256", value: result.hash, mono: true, wide: true }]),
              { label: "Imported", value: `${formatDateTime(result.imported_at)}, ${formatAgo(result.imported_at, now)}` },
            ]}
          />
        </Stack>
      </Card>
    );
  }
  if (job.state === "failed" && detail.error) {
    return (
      <Card title="Result">
        <Stack gap={2}>
          <Text tone="danger">{detail.error.message}</Text>
          <LogPanel label={`Last lines of job ${job.id}`} rows={4} lines={detail.error.last_lines.map((text) => ({ at: job.ended_at ? formatClock(job.ended_at) : "", text, error: true }))} />
          <Text size="sm" tone="muted">Nothing was imported: the main's runs are as they were.</Text>
        </Stack>
      </Card>
    );
  }
  if (job.state === "lost") {
    return (
      <Card title="Result">
        <Notice tone="warning" title="Lost" icon="wifiOff">
          {LOST_TEXT(whereName)}
        </Notice>
      </Card>
    );
  }
  if (job.state === "succeeded" && job.worker_id === MAIN_TARGET) {
    return (
      <Card title="Result">
        <Text tone="muted">{RAN_ON_MAIN}</Text>
      </Card>
    );
  }
  if (job.state === "cancelled") {
    return (
      <Card title="Result">
        <Text tone="muted">Cancelled. Nothing was imported: the main's runs are as they were.</Text>
      </Card>
    );
  }
  return (
    <Card title="Result">
      <Text tone="muted">{job.stop === "stop_unknown" ? `No result: the stop was not confirmed, so ${whereName} may still finish it. A result it sends is imported.` : "No result yet: the main imports it, with a hash check, when the job succeeds."}</Text>
    </Card>
  );
}
