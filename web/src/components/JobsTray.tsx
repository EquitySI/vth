import { useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Loader2, X, XCircle } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { cancelJob, dismissJob, useJobs } from "../api/jobs";
import { useI18n } from "../lib/i18n";

const DONE = ["succeeded", "failed", "cancelled"];

/** Running jobs on every page: percent, the current item, Stop; finished ones stay until dismissed.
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
                  <Link className="truncate text-accent" to={`/datasets/${dataset}`}>{j.label}</Link>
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
