import type { CatalogItem, CatalogTier, JobDownload } from "../../api/plugins";
import { shownName } from "../../design/contract/pluginIds";
import { Badge, InstallProgress, Notice, Stack, Text } from "../../design/primitives";
import { formatCount } from "../shared/format";
import { progressView } from "../shared/PluginInstalls";
import { doneTitle, STAGE_TEXT, type Job, type Review } from "./change";
import { addedTo, RESTART_TEXT } from "./news";

// The job of the change modal on the install machine (UX11-20): the bar with its percent and stage, the six stages and
// the log, as every install in place shows them; over them, for a dataset, the request that runs and the rows that came. A cancel stops the job until it installs; from there it is too late.
// Then the result: what it put in the app ("Yahoo chart has its own tab in the left bar.", "Added to Datasets: ...")
// with the button that goes there, the restart a package needs, the failure with the last five lines, or the cancel that changed nothing.

export interface JobProgressProps {
  review: Review;
  job: Job;
  /** The catalog item, for where an installed profile or dataset is listed. */
  item: (Pick<CatalogItem, "kind" | "id" | "tier"> & Partial<Pick<CatalogItem, "title">>) | null;
  /** The tier the dialog's mark shows: it names the plugin. */
  tier: CatalogTier | null;
  /** Go to another page of the app. */
  onGo: (address: string) => void;
}

/** The job as the shared progress reads it; a failure keeps its last five lines and the error. */
function viewOf(job: Job) {
  const view = progressView({ state: job.state, stage: job.stage, percent: job.percent, log: job.log ? [...job.log] : [], result: null, error: job.error });
  return job.state === "failed" ? { ...view, log: view.log.slice(-5) } : view;
}

const counted = (count: number, word: string): string => `${formatCount(count)} ${word}${count === 1 ? "" : "s"}`;

/** The request that runs, its symbol and the rows that came; nothing before the first request (FINAL-6706). */
function Downloading({ download }: { download: JobDownload }) {
  const { requests_done: done, requests_total: total, symbol, rows } = download;
  if (done === null || total === null) {
    return null;
  }
  return (
    <Stack direction="row" gap={4} align="baseline" wrap>
      <Text weight="medium">{`Request ${formatCount(Math.min(done + 1, total))} of ${formatCount(total)}`}</Text>
      {symbol === null ? null : (
        <Text variant="mono" verbatim>
          {symbol}
        </Text>
      )}
      <Text tone="muted">{`${counted(rows, "row")} so far`}</Text>
    </Stack>
  );
}

/** What the download made: the rows and symbols of the dataset, and the symbols without data. */
function Downloaded({ download }: { download: JobDownload }) {
  const { rows, symbols, skipped } = download;
  if (symbols === null) {
    return null;
  }
  return (
    <>
      <Text>{`${counted(rows, "row")} for ${counted(symbols, "symbol")}. ${rows === 1 ? "It is" : "They are"} in your datasets.`}</Text>
      {skipped ? <Text>{`${counted(skipped, "symbol")} had no data for this period.`}</Text> : null}
    </>
  );
}

export function JobProgress({ review, job, item, tier, onGo }: JobProgressProps) {
  const { request } = job;
  const name = shownName(request.id, tier);
  const tone = job.state === "running" ? "running" : job.state === "succeeded" ? "done" : "failed";
  const known = item ?? (job.kind === "js" ? { kind: "js" as const, id: request.id, tier: tier ?? ("community" as const) } : null);
  const added = job.state === "succeeded" && request.action !== "remove" ? addedTo(known) : null;
  return (
    <Stack gap={4}>
      {job.state === "succeeded" ? (
        <Notice
          tone="success"
          title={doneTitle({ action: request.action, id: request.id, kind: job.kind, tier, version: review.to })}
          action={added ? { label: added.open, onPress: () => onGo(added.address), variant: "secondary" } : undefined}
        >
          {job.download ? (
            <Stack gap={1}>
              <Downloaded download={job.download} />
              {added ? <Text>{added.text}</Text> : null}
            </Stack>
          ) : (
            added?.text
          )}
        </Notice>
      ) : null}
      {job.state === "succeeded" && job.restart ? (
        <Notice tone="warning" icon="refresh" title="Restart needed">
          {RESTART_TEXT}
        </Notice>
      ) : null}
      {job.state === "failed" ? (
        <Notice tone="danger" title={job.kind === "dataset" && job.stage === "install" ? "The download failed" : job.stage ? `Failed at: ${STAGE_TEXT[job.stage]}` : "The change failed"}>
          <Stack gap={1}>
            {job.error ? <Text>{job.error}</Text> : null}
            <Text weight="medium">Nothing was changed.</Text>
          </Stack>
        </Notice>
      ) : null}
      {job.state === "cancelled" ? (
        <Notice tone="warning" title="Cancelled">
          Nothing was changed: the change stopped before it installed.
        </Notice>
      ) : null}
      {job.state === "running" && job.download ? <Downloading download={job.download} /> : null}
      <InstallProgress title={name} progress={viewOf(job)} tone={tone} />
      {job.state === "running" ? (
        <Stack gap={1} align="start">
          {job.cancel === "too_late" ? <Badge label="Too late to cancel: it is installing" tone="warning" icon="info" announce /> : null}
          <Text size="sm" tone="muted">
            Closing this window leaves it running: its row shows the step.
          </Text>
        </Stack>
      ) : null}
    </Stack>
  );
}
