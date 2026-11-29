import { History } from "lucide-react";
import { Link } from "react-router-dom";
import type { JobView } from "../api/sse";
import { useI18n } from "../lib/i18n";

/** The id of the stored run a finished job reused, read from the `reused` field of its result. */
export function reusedRunId(view: Pick<JobView, "state" | "result">): string | null {
  if (view.state !== "succeeded" || view.result?.reused !== true) return null;
  const id = view.result.run_id;
  return typeof id === "string" && id ? id : null;
}

/** The "run again" checkbox: off by default; on, the command gets `--rerun`. */
export function RerunToggle({ checked, onChange, disabled }: { checked: boolean; onChange: (on: boolean) => void; disabled?: boolean }) {
  const { t } = useI18n();
  return (
    <label className="flex items-start gap-2 text-sm" title={t("rerun.hint")}>
      <input type="checkbox" className="mt-0.5" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
      <span className="min-w-0">
        {t("rerun.label")}
        <span className="block text-xs text-muted">{t("rerun.hint")}</span>
      </span>
    </label>
  );
}

/** Says which stored run a finished job reused; nothing for a new run or a job still running. */
export function ReusedNotice({ view, link }: { view: Pick<JobView, "state" | "result">; link?: (id: string) => string }) {
  const { t } = useI18n();
  const id = reusedRunId(view);
  if (!id) return null;
  return (
    <div role="status" className="flex flex-wrap items-center gap-x-2 gap-y-1 rounded border border-line bg-panel2 px-2 py-1.5 text-xs">
      <History size={12} className="shrink-0 text-accent" />
      <span className="min-w-0 break-words">{t("rerun.reused", { id })}</span>
      {link && <Link className="text-accent" to={link(id)}>{t("rerun.open")}</Link>}
    </div>
  );
}
