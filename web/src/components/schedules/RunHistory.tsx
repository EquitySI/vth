import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { errorText } from "../../api/cli";
import { type RunInfo, scheduleRuns } from "../../api/schedules";
import { EvalCell } from "../evals/EvalDeltaCard";
import { useI18n } from "../../lib/i18n";
import { formatLocalTime } from "./TriggerPicker";
import { RunStatusBadge } from "./ScheduleStatusBadge";

export interface RunHistoryProps {
  bot: string;
  scheduleId: string;
}

function durationText(run: RunInfo, running: string): string {
  if (run.status === "running") return running;
  const ms = Math.max(0, run.duration_ms);
  if (ms < 1000) return `${ms}ms`;
  const totalSeconds = Math.round(ms / 1000);
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  if (hours > 0) return `${hours}h ${minutes}m`;
  if (minutes > 0) return `${minutes}m ${seconds}s`;
  return `${seconds}s`;
}

/** The run history of one schedule (Spec 32 8.6 and 12.4). */
export function RunHistory({ bot, scheduleId }: RunHistoryProps) {
  const { t } = useI18n();
  const runsQuery = useQuery({
    queryKey: ["schedule-runs", bot, scheduleId],
    queryFn: () => scheduleRuns(bot, scheduleId, { limit: 50 }),
  });

  return (
    <div data-testid="run-history" className="flex flex-col gap-2">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-muted">{t("schedules.runHistory")}</h3>

      {runsQuery.isLoading ? (
        <p className="text-xs text-muted">{t("schedules.loadingRuns")}</p>
      ) : runsQuery.isError ? (
        <div className="flex flex-col items-start gap-2">
          <p className="whitespace-pre-wrap text-xs text-bad">{errorText(runsQuery.error)}</p>
          <button type="button" className="btn btn-sm" onClick={() => void runsQuery.refetch()}>
            {t("bots.retry")}
          </button>
        </div>
      ) : (runsQuery.data?.items.length ?? 0) === 0 ? (
        <p className="text-xs text-muted">{t("schedules.noRuns")}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="grid">
            <thead>
              <tr>
                <th scope="col">{t("schedules.colStarted")}</th>
                <th scope="col">{t("schedules.statusLabel")}</th>
                <th scope="col">{t("schedules.colDuration")}</th>
                <th scope="col">{t("schedules.session")}</th>
                <th scope="col">{t("schedules.colError")}</th>
                <th scope="col">{t("evals.col")}</th>
              </tr>
            </thead>
            <tbody>
              {runsQuery.data?.items.map((run) => (
                <tr key={run.run_id} data-testid={`run-row-${run.run_id}`}>
                  <td className="whitespace-nowrap font-mono text-xs">
                    {formatLocalTime(run.started_at, true)}
                  </td>
                  <td>
                    <RunStatusBadge status={run.status} />
                  </td>
                  <td className="whitespace-nowrap font-mono text-xs">{durationText(run, t("schedules.durationRunning"))}</td>
                  <td className="whitespace-nowrap text-xs">
                    {run.session_id ? (
                      <Link to={`/bots/${run.bot_id}?tab=chat&session=${run.session_id}`}>{t("schedules.openChat")}</Link>
                    ) : (
                      "-"
                    )}
                  </td>
                  <td className="max-w-72 text-xs">
                    {run.error ? (
                      <span className="text-bad" title={`${run.error.code}: ${run.error.message}`}>
                        {run.error.code}: {run.error.message}
                      </span>
                    ) : (
                      "-"
                    )}
                  </td>
                  <td className="text-xs">
                    <EvalCell sessionId={run.session_id} messageId={run.message_id} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
