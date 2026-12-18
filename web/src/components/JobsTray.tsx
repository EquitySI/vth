import { useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Loader2, X, XCircle } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { type Job, type JobState, cancelJob, dismissJob, useJobs } from "../api/jobs";
import type { ScreenState } from "../design/contract/common";
import type { JobRow } from "../design/contract/workspace";
import { useI18n } from "../lib/i18n";
import { fullState } from "../screens/shared/state";

// The jobs of this window (Spec 16 sections 14.5 and 18.25) for the list under Jobs in the top bar. A download keeps
// running on the server when its page is left; the list is where you see it. The list itself is the design's
// `JobsList` (`web/src/screens/workspace/JobsList.tsx`).

const DONE: JobState[] = ["succeeded", "failed", "cancelled"];
/** A finished job stays in the list this long. */
const KEPT_MS = 10 * 60_000;

/** The address the result of a finished job opens, when it has one. */
export function linkOf(job: Job): string | null {
  if (job.state !== "succeeded") {
    return null;
  }
  const dataset = (job.result as { dataset_id?: unknown } | null)?.dataset_id;
  if (typeof dataset === "string" && dataset !== "") {
    return `/research/datasets/${encodeURIComponent(dataset)}`;
  }
  const run = (job.result as { run_id?: unknown } | null)?.run_id;
  return typeof run === "string" && run !== "" ? `/research/runs/${encodeURIComponent(run)}` : null;
}

export function rowOf(job: Job): JobRow {
  return {
    id: job.id,
    kind: job.kind,
    label: job.label,
    state: job.state,
    progress: Math.round(job.progress),
    started: job.started,
    finished: job.finished,
    error: job.error,
    link: linkOf(job),
  };
}

/** The jobs as the list shows them: the running first, then the newest finished ones. */
export function useJobRows(now: number = Date.now()): ScreenState<JobRow[]> {
  const jobs = useJobs();
  return useMemo(() => {
    const shown = jobs.filter((job) => !DONE.includes(job.state) || (job.finished !== null && now - Date.parse(job.finished) < KEPT_MS));
    return fullState(shown.slice(0, 30).map(rowOf), new Date(now).toISOString());
  }, [jobs, now]);
}

/** Reads the lists again once, when a job finishes: its data is new. */
export function useRefreshWhenJobsFinish(): void {
  const jobs = useJobs();
  const qc = useQueryClient();
  const seen = useRef<Set<string>>(new Set());
  useEffect(() => {
    for (const job of jobs) {
      if (DONE.includes(job.state) && !seen.current.has(job.id)) {
        seen.current.add(job.id);
        void qc.invalidateQueries({ queryKey: ["datasets"] });
        void qc.invalidateQueries({ queryKey: ["runs"] });
        void qc.invalidateQueries({ queryKey: ["library"] });
      }
    }
  }, [jobs, qc]);
}

/** The earlier tray of the sidebar. The list under Jobs in the top bar replaced it there; it stays for the words
 *  and the Stop and dismiss controls its tests cover. Running jobs on every page: percent, the current item, Stop; finished ones stay until dismissed.
 *  A download keeps running on the server when you leave its page; this is where you see it. */
export function JobsTray() {
  const { t } = useI18n();
  const jobs = { data: useJobs() };
  const qc = useQueryClient();
  const [dismissed, setDismissed] = useState<string[]>([]);
  const seen = useRef<Set<string>>(new Set());

  // refresh the lists once when a job finishes
  useEffect(() => {
    for (const j of jobs.data ?? []) {
      if (DONE.includes(j.state) && !seen.current.has(j.id)) {
        seen.current.add(j.id);
        void qc.invalidateQueries({ queryKey: ["datasets"] });
        void qc.invalidateQueries({ queryKey: ["runs"] });
        void qc.invalidateQueries({ queryKey: ["library"] });
      }
    }
  }, [jobs.data, qc]);

  const now = Date.now();
  const visible = (jobs.data ?? [])
    .filter((j) => !dismissed.includes(j.id))
    .filter((j) => !DONE.includes(j.state) || (j.finished && now - Date.parse(j.finished) < 10 * 60_000))
    .slice(0, 5);
  if (!visible.length) return null;

  return (
    <div className="mt-3 space-y-2 border-t border-line pt-3">
      <div className="px-1 text-xs font-medium uppercase text-muted">{t("jobsTray.title")}</div>
      {visible.map((j) => {
        const running = !DONE.includes(j.state);
        const dataset = (j.result as { dataset_id?: string } | null)?.dataset_id;
        const failure = (j.error as { message?: string } | null)?.message ?? "";
        return (
          <div key={j.id} className="rounded-md bg-panel2 p-2 text-xs">
            <div className="flex items-center justify-between gap-1">
              <span className="flex min-w-0 items-center gap-1">
                {running ? <Loader2 size={12} className="shrink-0 animate-spin" /> : j.state === "succeeded" ? <CheckCircle2 size={12} className="shrink-0 text-good" /> : <XCircle size={12} className="shrink-0 text-bad" />}
                {dataset && j.state === "succeeded" ? (
                  <Link className="truncate text-accent" to={`/research/datasets/${dataset}`}>{j.label}</Link>
                ) : (
                  <span className="truncate" title={failure || j.label}>{j.label}</span>
                )}
              </span>
              {running ? (
                <button className="text-muted hover:text-bad" title={t("jobsTray.stop")} onClick={() => cancelJob(j.id)}>
                  <X size={12} />
                </button>
              ) : (
                <button className="text-muted hover:text-fg" title={t("jobsTray.dismiss")} onClick={() => { setDismissed([...dismissed, j.id]); dismissJob(j.id); }}>
                  <X size={12} />
                </button>
              )}
            </div>
            {running && j.kind === "live" && <div className="mt-1 text-good">{t("jobsTray.realtimeFeed")}</div>}
            {running && j.kind !== "live" && (
              <div className="mt-1.5 flex items-center gap-2">
                <div className="h-1.5 flex-1 overflow-hidden rounded bg-panel"><div className="h-full bg-accent transition-all" style={{ width: `${j.progress}%` }} /></div>
                <span className="tabular-nums text-muted">{j.progress.toFixed(0)}%</span>
              </div>
            )}
            {j.state === "failed" && <div className="mt-1 line-clamp-2 text-bad">{failure}</div>}
          </div>
        );
      })}
    </div>
  );
}
