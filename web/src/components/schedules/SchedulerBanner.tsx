import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { errorText } from "../../api/cli";
import { type SchedulerBrief, schedulesResumeAll } from "../../api/schedules";

export interface SchedulerBannerProps {
  scheduler: SchedulerBrief;
}

const RESUME_ALL_CONFIRM =
  "Resume all schedules? Fire times missed while paused follow each schedule's missed-run rule.";

/** The scheduler banner of Spec 32 12.4. Renders nothing when enabled and running. */
export function SchedulerBanner({ scheduler }: SchedulerBannerProps) {
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (scheduler.enabled && scheduler.running) return null;

  const resumeAll = async () => {
    if (!window.confirm(RESUME_ALL_CONFIRM)) return;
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
          <span className="font-medium">All schedules are paused.</span>
          <button
            type="button"
            className="btn btn-sm border-line bg-panel text-fg"
            onClick={() => void resumeAll()}
            disabled={busy}
          >
            Resume all
          </button>
        </div>
      )}
      {!scheduler.running && (
        <p>
          No scheduler is running, so schedules do not fire. Start pbt serve or run pbt bots schedules
          daemon on this computer.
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
