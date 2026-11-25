import { Loader2, X } from "lucide-react";
import type { JobView } from "../api/sse";
import { useI18n, type MessageKey, type Translate } from "../lib/i18n";

const STATE_KEY: Record<string, MessageKey> = {
  queued: "state.queued",
  running: "state.running",
  succeeded: "state.succeeded",
  failed: "state.failed",
  cancelled: "state.cancelled",
};

/** A job or run state in the current language (an unknown state is shown as it is). */
export const stateLabel = (t: Translate, state: string): string => (STATE_KEY[state] ? t(STATE_KEY[state]!) : state);

export function JobProgress({ view, onCancel }: { view: JobView; onCancel?: () => void }) {
  const { t } = useI18n();
  if (view.state === "idle") return null;
  const running = view.state === "queued" || view.state === "running";
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between text-xs text-muted">
        <span className="flex items-center gap-1">
          {running && <Loader2 size={12} className="animate-spin" />}
          {stateLabel(t, view.state)} {view.phase && `· ${view.phase}`} {view.label && `· ${view.label}`}
        </span>
        {running && onCancel && (
          <button className="flex items-center gap-1 hover:text-bad" onClick={onCancel}>
            <X size={12} /> {t("jobProgress.stop")}
          </button>
        )}
      </div>
      <div className="h-1.5 overflow-hidden rounded bg-panel2">
        <div
          className={`h-full ${view.state === "failed" ? "bg-bad" : "bg-accent"} transition-all`}
          style={{ width: `${view.percent}%` }}
        />
      </div>
    </div>
  );
}
