import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import { errorText } from "../../api/cli";
import { scheduleShow } from "../../api/schedules";
import { Loading } from "../ui";
import { RunHistory } from "./RunHistory";
import { formatInZone, formatMinutes, triggerZone } from "./TriggerPicker";

export interface ScheduleDetailPaneProps {
  bot: string;
  scheduleId: string;
  onClose?: () => void;
}

const SESSION_TEXT = {
  new: "New chat each run",
  reuse: "Continue one chat",
} as const;

const MISFIRE_TEXT = {
  "run-once": "Run once when the computer is back",
  skip: "Skip missed runs",
} as const;

/** One schedule below the list: prompt, next runs, options and run history (Spec 32 12.4). */
export function ScheduleDetailPane({ bot, scheduleId, onClose }: ScheduleDetailPaneProps) {
  const detailQuery = useQuery({
    queryKey: ["schedules", "detail", bot, scheduleId],
    queryFn: () => scheduleShow(bot, scheduleId),
  });

  if (detailQuery.isLoading) {
    return (
      <div className="card p-4">
        <Loading label="Loading schedule..." />
      </div>
    );
  }

  if (detailQuery.isError || !detailQuery.data) {
    return (
      <div className="card flex flex-col items-start gap-3 p-4">
        <p className="whitespace-pre-wrap text-sm text-bad">{errorText(detailQuery.error)}</p>
        <button type="button" className="btn btn-sm" onClick={() => void detailQuery.refetch()}>
          Retry
        </button>
      </div>
    );
  }

  const schedule = detailQuery.data;
  const zone = triggerZone(schedule.trigger);

  return (
    <section className="card flex flex-col gap-4 p-4" aria-label={`Schedule ${schedule.id}`}>
      <header className="flex items-start justify-between gap-3 border-b border-line pb-3">
        <div className="min-w-0">
          <h3 className="truncate text-sm font-semibold text-fg">{schedule.name}</h3>
          <p className="font-mono text-xs text-muted">{schedule.id}</p>
        </div>
        {onClose && (
          <button type="button" className="iconbtn" aria-label="Close details" onClick={onClose}>
            <X size={16} />
          </button>
        )}
      </header>

      <div>
        <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted">Prompt</h4>
        <pre className="max-h-56 overflow-auto whitespace-pre-wrap rounded-lg border border-line bg-panel2 p-3 font-mono text-xs text-fg">
          {schedule.prompt}
        </pre>
      </div>

      <div>
        <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted">Next runs</h4>
        <ul data-testid="next-runs" aria-live="polite" className="flex flex-col gap-0.5 font-mono text-xs">
          {schedule.next_runs.length === 0 ? (
            <li className="text-muted">-</li>
          ) : (
            schedule.next_runs.map((time) => <li key={time}>{formatInZone(time, zone)}</li>)
          )}
        </ul>
      </div>

      <dl className="grid grid-cols-1 gap-x-4 gap-y-2 text-xs sm:grid-cols-2 lg:grid-cols-3">
        <div>
          <dt className="text-muted">Session</dt>
          <dd>{SESSION_TEXT[schedule.session]}</dd>
        </div>
        <div>
          <dt className="text-muted">Harness</dt>
          <dd>{schedule.harness ?? "bot default"}</dd>
        </div>
        <div>
          <dt className="text-muted">Model</dt>
          <dd>{schedule.model ?? "bot default"}</dd>
        </div>
        <div>
          <dt className="text-muted">Missed runs</dt>
          <dd>{MISFIRE_TEXT[schedule.misfire]}</dd>
        </div>
        <div>
          <dt className="text-muted">Catch-up</dt>
          <dd className="font-mono">{formatMinutes(schedule.catchup_minutes)}</dd>
        </div>
        <div>
          <dt className="text-muted">Timeout</dt>
          <dd className="font-mono">{formatMinutes(schedule.timeout_minutes)}</dd>
        </div>
        <div>
          <dt className="text-muted">Created by</dt>
          <dd>{schedule.created_by}</dd>
        </div>
      </dl>

      <RunHistory bot={schedule.bot_id} scheduleId={schedule.id} />
    </section>
  );
}
