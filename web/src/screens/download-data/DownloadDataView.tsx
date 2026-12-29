import type { ScreenState } from "../../design/contract/common";
import type { DatasetRow } from "../../design/contract/datasets";
import { shownName, tierOf } from "../../design/contract/pluginIds";
import type { MarketSymbols } from "../../design/contract/universe";
import { Badge, Button, Card, Checkbox, Columns, Grid, KeyValue, Notice, OwnerBadge, ProgressBar, Screen, Segmented, Select, Skeleton, Spinner, Stack, Text, TextField } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatAgo, formatCount, plural } from "../shared/format";
import { formatBytes, listSummary } from "../datasets/format";
import type { Sourced } from "../datasets/list";
import { defaultStart } from "../datasets/start";
import { PlacedLine, PlacementBlock } from "../workers/placement/PlacementBlock";
import type { PlacementHook } from "../workers/placement/usePlacement";
import { keepDates, rangeLine } from "./format";
import { canStart, fieldErrors, missingIn, planRange, planSize, scopeOf, type ListDraft, type ListForm } from "./listForm";

// S-14: the form (the dataset, the symbols of its list to fetch, the range, live) beside Check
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
  /** When it started; null while the window does not know it. */
  started: string | null;
  /** Cancel was pressed and the job has not ended yet. */
  cancelling: boolean;
  /** The request it was started with, said under the job. */
  asked: { scope: "missing" | "all"; start: string; end: string; live: boolean };
}

export interface DownloadDataHandlers {
  onBack: () => void;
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

export interface DownloadDataViewProps extends DownloadDataHandlers {
  state: ScreenState<DatasetRow[]>;
  model: ListForm;
  job: ListJob | null;
  now: string;
  /** The list of the dataset picked, for the words of its link; null when it was not read. */
  list: MarketSymbols | null;
  placement?: PlacementHook | null | undefined;
}

const SUBTITLE = "Download the symbols of a list into a dataset. The download runs as a job.";

/** The plugin that adds the dataset, by its shown name with the owner's mark: the tier the server sends, else the id's. */
function Origin({ row }: { row: Sourced }) {
  if (!row.plugin) {
    return (
      <Text size="sm" tone="muted">
        No plugin adds this dataset. Its bars come from a data source plugin.
      </Text>
    );
  }
  const tier = row.tier ?? tierOf(row.plugin);
  return (
    <Stack direction="row" gap={2} align="center" wrap>
      <Text size="sm" tone="muted">{`From plugin ${shownName(row.plugin, tier)}`}</Text>
      {tier === "built_in" ? null : <OwnerBadge tier={tier} />}
    </Stack>
  );
}

function FormCard({ props, rows, row }: { props: DownloadDataViewProps; rows: DatasetRow[]; row: DatasetRow & Sourced }) {
  const { model, now } = props;
  const errors = fieldErrors(model, now);
  const missing = missingIn(row).length;
  const listed = row.listed.length;
  return (
    <Card title="Dataset">
      <Stack gap={3}>
        <Stack gap={1}>
          <Select label="Dataset" value={row.id} options={rows.map((item) => ({ value: item.id, label: item.id }))} onChange={(dataset) => props.onEdit({ dataset, scope: null })} />
          <Origin row={row} />
        </Stack>
        <Stack direction="row" gap={3} align="center" wrap>
          <Text weight="medium">
            {listed === 0 ? "The list is made at the first download" : `${plural(listed, "symbol")} of the list, ${missing === 0 ? "none" : formatCount(missing)} missing`}
          </Text>
          {row.market_id ? <Button variant="link" label={props.list ? `Symbol list: ${listSummary(props.list)}` : "Open the symbol list"} onPress={() => props.onList(row.market_id ?? "")} /> : null}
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
          <TextField label="From" mono placeholder={defaultStart(row.interval, now)} value={model.draft.start} {...(errors.start ? { error: keepDates(errors.start) } : {})} onChange={(start) => props.onEdit({ start })} />
          <TextField label="To" mono placeholder="Latest closed bar" value={model.draft.end} {...(errors.end ? { error: keepDates(errors.end) } : {})} onChange={(end) => props.onEdit({ end })} />
        </Grid>
        <Checkbox label="Keep it live: add new bars as they close" checked={model.draft.live} onChange={(live) => props.onEdit({ live })} />
      </Stack>
    </Card>
  );
}

function CheckCard({ props, row }: { props: DownloadDataViewProps; row: DatasetRow }) {
  const { model } = props;
  const { check } = model;
  const checking = check.status === "checking";
  const placement = props.placement ?? null;
  const blocked = placement?.view.blocked ?? null;
  const missingOnly = scopeOf(model.draft, row) === "missing";
  const plan = check.status === "ok" ? check.plan : null;
  const size = plan ? planSize(plan, row) : null;
  const range = plan ? planRange(plan) : null;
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
                { label: "Symbols", value: missingOnly ? `${plural(check.plan.missing.length, "symbol")}, the missing ones` : `${plural(check.plan.requests.reduce((sum, request) => sum + request.symbols.length, 0), "symbol")}, all of the list` },
                { label: "Rows and size", value: `At most ${formatCount(check.plan.rows)} rows${size === null ? "" : `, about ${formatBytes(size)}`}` },
                ...(range ? [{ label: "Range", value: rangeLine(range.start, range.end) }] : []),
                { label: "Requests", value: plural(check.plan.chunks, "request") },
              ]}
            />
            {check.plan.warnings.map((warning) => (
              <Notice key={warning} tone="warning" title={keepDates(warning)} />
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

function JobCard({ props, job }: { props: DownloadDataViewProps; job: ListJob }) {
  const running = job.state === "queued" || job.state === "running";
  const now = useNow();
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
                ...(job.started ? [{ label: "Started", value: formatAgo(job.started, now) }] : []),
              ]}
            />
            <Text size="sm" tone="muted">The job keeps running if you leave this page. Jobs in the top bar lists it too.</Text>
            <Stack direction="row" gap={2}>
              <Button label="Cancel download" variant="secondary" icon="stop" busy={job.cancelling} onPress={props.onCancel} />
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
              {result ? <Text>{`${formatCount(result.rows ?? 0)} rows of ${plural(result.symbols?.length ?? 0, "symbol")}${result.start && result.end ? `, ${rangeLine(result.start, result.end)}` : ""}.`}</Text> : null}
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

/** S-14: the page, its title and what it holds now. */
export function DownloadDataView(props: DownloadDataViewProps) {
  const shown = props.state.data !== null && props.state.status !== "loading";
  return (
    <Screen title="Download data" back={{ label: "Datasets", onPress: props.onBack }} {...(shown ? { subtitle: props.job?.dataset ?? SUBTITLE } : {})}>
      <Body {...props} />
    </Screen>
  );
}

function Body(props: DownloadDataViewProps) {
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
    return <Notice tone="info" title="No dataset with a symbol list is known here. Install a dataset plugin to add one." />;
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
              { label: "Range", value: job.asked.end ? rangeLine(job.asked.start, job.asked.end) : keepDates(`${job.asked.start} to the latest closed bar`) },
              { label: "Keep it live", value: job.asked.live ? "Yes" : "No" },
            ]}
          />
        </Card>
      </Stack>
    );
  }
  return <Columns ratio="3:2" main={<FormCard props={props} rows={rows} row={row} />} side={<CheckCard props={props} row={row} />} />;
}
