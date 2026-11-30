import { RefreshCw, Send, Square } from "lucide-react";
import type { ReactNode } from "react";
import type { HarnessInfo, ModelInfo } from "../../api/commands";
import { useI18n } from "../../lib/i18n";
import { isReady } from "./harness";

// `.input` is plain CSS and sets the full width, so the pill sizes are forced.
const pill = "input !w-auto max-w-[16rem] !py-1 text-xs";

/** Harness choice: every harness is listed; one that is not ready is disabled with its reason. */
export function HarnessPill({ items, value, onChange }: { items: HarnessInfo[]; value: string | null; onChange: (name: string) => void }) {
  const { t } = useI18n();
  return (
    <select aria-label={t("chat.harness")} value={value ?? ""} onChange={(e) => onChange(e.target.value)} className={`${pill} font-medium`}>
      {value === null && <option value="">{t("chat.noHarness")}</option>}
      {items.map((h) => (
        <option key={h.name} value={h.name} disabled={!isReady(h)}>
          {isReady(h) ? h.display_name : `${h.display_name} · ${t(`chat.status.${h.status}`)}`}
        </option>
      ))}
    </select>
  );
}

export interface ModelPillProps {
  models: ModelInfo[];
  value: string;
  onChange: (id: string) => void;
  custom: string | null;
  onCustom: (id: string | null) => void;
  source?: string;
  note?: string | null;
  refreshing?: boolean;
  onRefresh?: () => void;
}

/** Model choice: a listed model or a custom id, with the catalog source and Refresh. */
export function ModelPill({ models, value, onChange, custom, onCustom, source, note, refreshing, onRefresh }: ModelPillProps) {
  const { t } = useI18n();
  return (
    <span className="flex items-center gap-1">
      {custom === null ? (
        <select aria-label={t("chat.model")} value={value} onChange={(e) => onChange(e.target.value)} className={pill} disabled={models.length === 0}>
          {models.map((m) => (
            <option key={m.id} value={m.id}>
              {m.name}
            </option>
          ))}
          {models.length === 0 && <option value="">{t("chat.noModels")}</option>}
        </select>
      ) : (
        <input
          aria-label={t("chat.model")}
          placeholder={t("chat.customModelPlaceholder")}
          value={custom}
          onChange={(e) => onCustom(e.target.value)}
          className={`${pill} !w-40`}
        />
      )}
      <button type="button" onClick={() => onCustom(custom === null ? "" : null)} className="text-[11px] text-accent underline">
        {t(custom === null ? "chat.customId" : "chat.pickListed")}
      </button>
      {source && (
        <span className="chip !py-0 text-[10px]" title={note || t(source === "live" ? "chat.liveCatalog" : "chat.staticFallback")}>
          {source}
        </span>
      )}
      {onRefresh && (
        <button type="button" onClick={onRefresh} className="iconbtn text-muted hover:text-fg" aria-label={t("chat.refreshModels")} disabled={refreshing}>
          <RefreshCw size={12} className={refreshing ? "animate-spin" : ""} />
        </button>
      )}
    </span>
  );
}

/** Reasoning choice; "(default)" sends no `--reasoning`. Hidden when the harness lists no level. */
export function ReasoningPill({ levels, value, onChange }: { levels: string[]; value: string; onChange: (v: string) => void }) {
  const { t } = useI18n();
  if (levels.length === 0) return null;
  return (
    <select aria-label={t("chat.reasoning")} value={value} onChange={(e) => onChange(e.target.value)} className={pill}>
      <option value="">{t("chat.defaultOption")}</option>
      {levels.map((l) => (
        <option key={l} value={l}>
          {l}
        </option>
      ))}
    </select>
  );
}

export interface ComposerProps {
  value: string;
  onChange: (text: string) => void;
  onSend: () => void;
  onStop: () => void;
  busy: boolean;
  /** The text field is closed (a disabled bot). */
  disabled?: boolean;
  /** Send is closed although there is text (no harness to send to). */
  cannotSend?: boolean;
  label: string;
  placeholder: string;
  pills?: ReactNode;
  /** A line above the text field: a failed last turn, or a link to the harness panel. */
  hint?: ReactNode;
}

/** The text field with Send and Stop: Enter sends, Shift+Enter adds a line. */
export function Composer({ value, onChange, onSend, onStop, busy, disabled, cannotSend, label, placeholder, pills, hint }: ComposerProps) {
  const { t } = useI18n();
  const canSend = value.trim().length > 0 && !busy && !disabled && !cannotSend;
  return (
    <div className="border-t border-line bg-bg/40 p-2.5 md:p-3">
      {pills && <div className="mb-2 flex flex-wrap items-center gap-2 text-xs">{pills}</div>}
      {hint && <div className="mb-2 text-[11px]">{hint}</div>}
      <div className="flex gap-2">
        <textarea
          aria-label={label}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              if (canSend) onSend();
            }
          }}
          placeholder={placeholder}
          rows={2}
          disabled={disabled}
          className="input flex-1 resize-none text-xs leading-relaxed"
        />
        <div className="flex flex-col justify-end">
          {busy ? (
            <button type="button" onClick={onStop} className="btn flex items-center gap-1 !border-bad !bg-bad px-3 py-2 text-xs !text-white hover:!bg-bad/80" title={t("botChat.stopGeneration")}>
              <Square size={14} /> {t("botChat.stop")}
            </button>
          ) : (
            <button type="button" onClick={onSend} disabled={!canSend} className="btn btn-primary flex items-center gap-1 px-3 py-2 text-xs" title={t("botChat.sendMessage")}>
              <Send size={14} /> {t("botChat.send")}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
