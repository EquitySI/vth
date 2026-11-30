import { Trash2 } from "lucide-react";
import { type ReactNode, useState } from "react";
import type { ChatSession } from "../../api/commands";
import { useI18n } from "../../lib/i18n";
import { Badge } from "../ui";

export interface SessionListProps {
  sessions: ChatSession[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  onDelete: (id: string) => Promise<void>;
  /** Above the list: New, search. */
  header?: ReactNode;
  /** In place of the list (search hits, loading, an error). */
  override?: ReactNode;
  empty: ReactNode;
  /** The second line of a row. */
  detail?: (s: ChatSession) => ReactNode;
  /** Chips after the title (the bot of the session). */
  chips?: (s: ChatSession) => ReactNode;
}

/** The sessions of a chat; Delete asks once more in the row itself. */
export function SessionList({ sessions, selectedId, onSelect, onDelete, header, override, empty, detail, chips }: SessionListProps) {
  const { t } = useI18n();
  const [confirming, setConfirming] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const remove = async (id: string) => {
    setConfirming(null);
    setError(null);
    try {
      await onDelete(id);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      {header && <div className="border-b border-line p-3">{header}</div>}
      {error && (
        <div role="alert" className="px-3 pt-2 text-[11px] text-bad">
          {error}
        </div>
      )}
      <div className="flex-1 overflow-y-auto p-2">
        {override ??
          (sessions.length === 0 ? (
            <div className="p-4 text-center text-xs text-muted">{empty}</div>
          ) : (
            <ul className="space-y-1">
              {sessions.map((s) => (
                <li
                  key={s.id}
                  className={`group flex items-center justify-between rounded-lg px-2.5 py-2 text-xs transition-colors ${
                    selectedId === s.id ? "bg-accent-bg font-medium text-fg" : "text-muted hover:bg-hover hover:text-fg"
                  }`}
                >
                  <div onClick={() => onSelect(s.id)} className="min-w-0 flex-1 cursor-pointer pr-2">
                    <div className="flex items-center gap-1.5">
                      <button type="button" className="truncate text-left">
                        {s.title || t("botChat.untitled")}
                      </button>
                      {chips?.(s)}
                      {s.schedule_id && (
                        <Badge kind="accent" title={s.schedule_id}>
                          {t("botChat.scheduled")}
                        </Badge>
                      )}
                    </div>
                    <div className="mt-0.5 flex items-center gap-1.5 text-[10px] text-muted">
                      {detail ? detail(s) : t("botChat.msgs", { n: s.message_count })}
                    </div>
                  </div>
                  {confirming === s.id ? (
                    <button type="button" onClick={() => void remove(s.id)} className="btn btn-sm text-[10px] text-bad">
                      {t("chat.confirmDelete")}
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={() => setConfirming(s.id)}
                      className="p-1 opacity-60 hover:text-bad group-hover:opacity-100"
                      aria-label={t("botChat.deleteSession")}
                      title={t("botChat.deleteSession")}
                    >
                      <Trash2 size={13} />
                    </button>
                  )}
                </li>
              ))}
            </ul>
          ))}
      </div>
    </div>
  );
}
