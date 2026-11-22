import { Crown, MessageSquare } from "lucide-react";
import { Link } from "react-router-dom";
import type { BotInfo } from "../../api/bots-types";

export interface FatherCardProps {
  father: BotInfo;
}

export function FatherCard({ father }: FatherCardProps) {
  const harnessText = `${father.harness.name ?? "default"} · ${father.harness.model ?? "default"}`;

  return (
    <section
      aria-labelledby="father-card-title"
      className="card p-5 border-line bg-panel shadow-sm"
      data-testid="father-card"
    >
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="flex items-start gap-3.5">
          <div className="inline-flex h-11 w-11 items-center justify-center rounded-full bg-accent/20 text-accent shrink-0">
            <Crown size={22} />
          </div>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h2 id="father-card-title" className="text-base font-semibold text-fg">
                Chief of staff
              </h2>
              <span className="badge accent">Chief of staff</span>
            </div>
            <p className="mt-1 text-sm text-muted">
              Manages every bot, department and schedule
            </p>
            <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted">
              <span className="chip text-[11px] py-0.5">{harnessText}</span>
              <span className="font-mono text-muted">{father.dir}</span>
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2 shrink-0 self-end sm:self-center">
          <Link
            to="/bots/father"
            className="btn btn-primary"
            aria-label="Chat with the chief of staff"
          >
            <MessageSquare size={14} />
            Chat
          </Link>
        </div>
      </div>
    </section>
  );
}
