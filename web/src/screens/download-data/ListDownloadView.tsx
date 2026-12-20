import type { ScreenState } from "../../design/contract/common";
import type { DatasetRow } from "../../design/contract/datasets";
import { Badge, Button, Card, Checkbox, Columns, Grid, KeyValue, Notice, ProgressBar, Segmented, Select, Skeleton, Spinner, Stack, Text, TextField } from "../../design/primitives";
import { formatCount, plural } from "../shared/format";
import { defaultStart } from "../datasets/start";
import { PlacedLine, PlacementBlock } from "../workers/placement/PlacementBlock";
import type { PlacementHook } from "../workers/placement/usePlacement";
import { canStart, fieldErrors, missingIn, scopeOf, type ListDraft, type ListForm } from "./listForm";

// S-14 for a broker market's dataset: the form (the dataset, the symbols of its list to fetch, the range, live) beside Check
// and Start, then the job it became with what to do next. Check says what the download would do before anything runs.

/** The download that was started, as the window's job reports it. */
export interface ListJob {
  id: string;
  dataset: string;
  /** queued, running, succeeded, failed or cancelled. */
  state: string;
  percent: number;
  info: Record<string, unknown>;
  result: { rows?: number; symbols?: string[]; start?: string; end?: string; skipped?: string[] } | null;
  error: string | null;
  /** The request it was started with, said under the job. */
  asked: { scope: "missing" | "all"; start: string; end: string; live: boolean };
}

export interface ListDownloadHandlers {
  onRetry: () => void;
  onEdit: (change: Partial<ListDraft>) => void;
  onList: (market: string) => void;
  onCheck: () => unknown;
  onStart: () => unknown;
  onCancel: () => void;
  onOpenDataset: (id: string) => void;
  /** Leave the job and go back to the form with what was typed. */
  onChange: () => void;
}

export interface ListDownloadViewProps extends ListDownloadHandlers {
  state: ScreenState<DatasetRow[]>;
  model: ListForm;
  job: ListJob | null;
  now: string;
  placement?: PlacementHook | null | undefined;
}

const day = (text: string | undefined) => (text ?? "").slice(0, 10);

function FormCard({ props, rows, row }: { props: ListDownloadViewProps; rows: DatasetRow[]; row: DatasetRow }) {
  const { model, now } = props;
  const errors = fieldErrors(model, now);
  const missing = missingIn(row).length;
  const listed = row.listed.length;
  return (
    <Card title="Dataset">
      <Stack gap={3}>
        <Select label="Dataset" value={row.id} options={rows.map((item) => ({ value: item.id, label: item.id }))} onChange={(dataset) => props.onEdit({ dataset, scope: null })} />
        <Stack direction="row" gap={3} align="center" wrap>
          <Text weight="medium">
            {listed === 0 ? "The list is made at the first download" : `${plural(listed, "symbol")} of the list, ${missing === 0 ? "none" : formatCount(missing)} missing`}
          </Text>
          {row.market_id ? <Button variant="link" label="Open the symbol list" onPress={() => props.onList(row.market_id ?? "")} /> : null}
        </Stack>
        {row.file !== null && missing > 0 ? (
          <Stack direction="row">
            <Segmented
              label="Symbols to download"
              value={scopeOf(model.draft, row)}
              options={[
                { value: "missing", label: "Missing only" },
                { value: "all", label: "All of the list" },
              ]}
              onChange={(value) => props.onEdit({ scope: value === "all" ? "all" : "missing" })}
            />
          </Stack>
        ) : (
          <Text size="sm" tone="muted">
            {row.file === null ? "Nothing is downloaded yet: all of the list is downloaded." : "All of the list is downloaded again."}
          </Text>
        )}
        <Grid min={160} gap={3}>
          <TextField label="From" mono placeholder={defaultStart(row.interval, now)} value={model.draft.start} {...(errors.start ? { error: errors.start } : {})} onChange={(start) => props.onEdit({ start })} />
          <TextField label="To" mono placeholder="Latest closed bar" value={model.draft.end} {...(errors.end ? { error: errors.end } : {})} onChange={(end) => props.onEdit({ end })} />
        </Grid>
        <Checkbox label="Keep it live: add new bars as they close" checked={model.draft.live} onChange={(live) => props.onEdit({ live })} />
      </Stack>
    </Card>
  );
}

function CheckCard({ props, row }: { props: ListDownloadViewProps; row: DatasetRow }) {
  const { model } = props;
  const { check } = model;
  const checking = check.status === "checking";
  const placement = props.placement ?? null;
  const blocked = placement?.view.blocked ?? null;
  const missingOnly = scopeOf(model.draft, row) === "missing";
  return (
    <Card title="Check and start">
      <Stack gap={3}>
        {placement ? <PlacementBlock model={placement.model} view={placement.view} on={placement.on} /> : null}
        <Stack direction="row" gap={2} align="center" wrap>
          <Button label="Check" icon="check" variant="secondary" busy={checking} disabled={checking} onPress={props.onCheck} />
          <Button label="Start" icon="download" disabled={!canStart(model, blocked)} onPress={props.onStart} />
        </Stack>
        {blocked ? (
          <Text size="sm" tone="danger">
            {blocked}
          </Text>
        ) : null}
        {check.status === "idle" ? (
          <Text size="sm" tone="muted">
            Check before Start: it says what will be downloaded.
          </Text>
        ) : null}
        {checking ? <Spinner label="Checking the download" /> : null}
        {check.status === "failed" ? (
          <Notice tone="danger" title="The check did not run">
            {check.message}
          </Notice>
        ) : null}
        {check.status === "ok" ? (
          <>
            {check.plan.refusals.length > 0 ? (
              <Notice tone="danger" title="The download would be refused">
                {check.plan.refusals.map((refusal) => refusal.message).join(" ")}
              </Notice>
            ) : null}
            <KeyValue
              columns={1}
              items={[
                { label: "Dataset", value: check.plan.dataset_id, mono: true },
                { label: "Held", value: plural(check.plan.held.length, "symbol") },
                { label: "To download", value: missingOnly ? `${plural(check.plan.missing.length, "symbol")}, the missing ones` : `${plural(check.plan.requests.reduce((sum, request) => sum + request.symbols.length, 0), "symbol")}, all of the list` },
                { label: "Rows", value: `at most ${formatCount(check.plan.rows)}` },
                { label: "Requests", value: plural(check.plan.chunks, "request") },
              ]}
            />
            {check.plan.warnings.map((warning) => (
              <Notice key={warning} tone="warning" title={warning} />
            ))}
          </>
        ) : null}
      </Stack>
    </Card>
  );
}

const BADGE: Record<string, { label: string; tone: "info" | "success" | "danger" | "muted" }> = {
  queued: { label: "Starting", tone: "info" },
  running: { label: "Running", tone: "info" },
  succeeded: { label: "Succeeded", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
  cancelled: { label: "Cancelled", tone: "muted" },
};

function JobCard({ props, job }: { props: ListDownloadViewProps; job: ListJob }) {
  const running = job.state === "queued" || job.state === "running";
  const badge = BADGE[job.state] ?? { label: "Running", tone: "info" as const };
  const placement = props.placement ?? null;
  const result = job.result;
  return (
    <Card title="Download job" actions={<Badge label={badge.label} tone={badge.tone} dot announce />}>
      <Stack gap={3}>
        {running ? (
          <>
            <Stack direction="row" gap={3} align="center">
              <ProgressBar label={`Progress of the download of ${job.dataset}`} value={job.percent / 100} />
              <Text variant="number" weight="medium">{`${Math.round(job.percent)} %`}</Text>
            </Stack>
            <KeyValue
              items={[
                { label: "Now on", value: String(job.info.symbol ?? "Starting"), mono: true },
                { label: "Rows written", value: formatCount(Number(job.info.rows ?? 0)) },
                { label: "Requests", value: `${formatCount(Number(job.info.chunks_done ?? 0))} of ${job.info.chunks_total === undefined ? "-" : formatCount(Number(job.info.chunks_total))}` },
              ]}
            />
            <Text size="sm" tone="muted">The job keeps running if you leave this page. Jobs in the top bar lists it too.</Text>
            <Stack direction="row" gap={2}>
              <Button label="Cancel download" variant="secondary" icon="stop" onPress={props.onCancel} />
            </Stack>
          </>
        ) : null}
        {placement ? <PlacedLine model={placement.model} on={placement.on} /> : null}
        {job.state === "succeeded" ? (
          <Notice
            tone="success"
            title={`${job.dataset} is ready`}
            action={{ label: "Open dataset", onPress: () => props.onOpenDataset(job.dataset), variant: "primary" }}
            secondaryAction={{ label: "Download more", onPress: props.onChange }}
          >
            <Stack gap={1}>
              {result ? <Text>{`${formatCount(result.rows ?? 0)} rows of ${plural(result.symbols?.length ?? 0, "symbol")}, ${day(result.start)} to ${day(result.end)}.`}</Text> : null}
              {(result?.skipped?.length ?? 0) > 0 ? <Text tone="warning">{`${result?.skipped?.join(", ") ?? ""} had no data and was skipped.`}</Text> : null}
              {job.asked.live ? <Text tone="muted">The live feed keeps it current.</Text> : null}
            </Stack>
          </Notice>
        ) : null}
        {job.state === "failed" ? (
          <Notice
            tone="danger"
            title="The download failed"
            action={{ label: "Try again", onPress: props.onStart, variant: "primary" }}
            secondaryAction={{ label: "Change the form", onPress: props.onChange }}
          >
            <Stack gap={1}>
              <Text>{job.error ?? "The server gave no reason."}</Text>
              <Text tone="muted">{`${job.dataset} is as it was: nothing was written.`}</Text>
            </Stack>
          </Notice>
        ) : null}
        {job.state === "cancelled" ? (
          <Notice tone="info" title="The download was cancelled" action={{ label: "Start again", onPress: props.onStart, variant: "primary" }} secondaryAction={{ label: "Change the form", onPress: props.onChange }}>
            {`The partial download was discarded. ${job.dataset} is as it was.`}
          </Notice>
        ) : null}
      </Stack>
    </Card>
  );
}

export function ListDownloadView(props: ListDownloadViewProps) {
  const { state, job } = props;
  if (state.status === "loading") {
    return <Skeleton label="Loading the datasets" shape="rows" rows={4} slow={state.slow} />;
  }
  const rows = state.data ?? [];
  const row = rows.find((item) => item.id === props.model.draft.dataset) ?? null;
  if (state.status === "error" && !state.data) {
    return (
      <Notice tone="danger" title="The datasets did not load" action={{ label: "Try again", onPress: props.onRetry }}>
        {state.error?.message ?? "The server did not answer."}
      </Notice>
    );
  }
  if (!row) {
    return <Notice tone="info" title="No broker market is known here. Pick the symbols of a venue instead." />;
  }
  if (job) {
    return (
      <Stack gap={4}>
        <JobCard props={props} job={job} />
        <Card title="What was asked">
          <KeyValue
            items={[
              { label: "Dataset", value: job.dataset, mono: true },
              { label: "Symbols", value: job.asked.scope === "missing" ? "Missing only" : "All of the list" },
              { label: "Range", value: `${job.asked.start} to ${job.asked.end || "the latest closed bar"}` },
              { label: "Keep it live", value: job.asked.live ? "Yes" : "No" },
            ]}
          />
        </Card>
      </Stack>
    );
  }
  return <Columns ratio="3:2" main={<FormCard props={props} rows={rows} row={row} />} side={<CheckCard props={props} row={row} />} />;
}
