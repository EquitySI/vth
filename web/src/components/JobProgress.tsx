import { Loader2, X } from "lucide-react";
import type { JobView } from "../api/sse";

export function JobProgress({ view, onCancel }: { view: JobView; onCancel?: () => void }) {
  if (view.state === "idle") return null;
  const running = view.state === "queued" || view.state === "running";
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between text-xs text-muted">
        <span className="flex items-center gap-1">
          {running && <Loader2 size={12} className="animate-spin" />}
          {view.state} {view.phase && `· ${view.phase}`} {view.label && `· ${view.label}`}
        </span>
        {running && onCancel && (
          <button className="flex items-center gap-1 hover:text-bad" onClick={onCancel}>
            <X size={12} /> Stop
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
