import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { errorText } from "../../api/cli";
import { type SchedulerBrief, schedulesResumeAll } from "../../api/schedules";
import { useI18n } from "../../lib/i18n";

export interface SchedulerBannerProps {
  scheduler: SchedulerBrief;
}

/** The scheduler banner of Spec 32 12.4. Renders nothing when enabled and running. */
export function SchedulerBanner({ scheduler }: SchedulerBannerProps) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (scheduler.enabled && scheduler.running) return null;

  const resumeAll = async () => {
    if (!window.confirm(t("schedules.resumeAllConfirm"))) return;
    setBusy(true);
    setError(null);
    try {
      await schedulesResumeAll();
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["schedules"] }),
        qc.invalidateQueries({ queryKey: ["schedule-runs"] }),
      ]);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      data-testid="scheduler-banner"
      role="status"
      className="flex flex-col gap-2 rounded-xl border border-warn bg-warn-bg px-3.5 py-2.5 text-xs text-warn"
    >
      {!scheduler.enabled && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="font-medium">{t("schedules.allPausedBanner")}</span>
          <button
            type="button"
            className="btn btn-sm border-line bg-panel text-fg"
            onClick={() => void resumeAll()}
            disabled={busy}
          >
            {t("schedules.resumeAll")}
          </button>
        </div>
      )}
      {!scheduler.running && (
        <p>
          {t("schedules.noScheduler")}
        </p>
      )}
      {error && (
        <p role="alert" className="whitespace-pre-wrap text-bad">
          {error}
        </p>
      )}
    </div>
  );
}
