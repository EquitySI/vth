import { AlertTriangle, RotateCcw } from "lucide-react";
import { useI18n } from "../../lib/i18n";

export const FILE_LIMITS = { "AGENTS.md": 65_536, "SOUL.md": 16_384, "MEMORY.md": 65_536 } as const;

export interface ProfileFileEditorProps {
  file: keyof typeof FILE_LIMITS;
  value: string;
  onChange: (text: string) => void;
  /** True when the text on disk is the default text of the file. */
  isDefault?: boolean;
  /** Set when the digest the editor loaded is no longer the one on disk. */
  conflict?: boolean;
  onReload?: () => void;
  onOverwrite?: () => void;
  /** Only SOUL.md has a default text to go back to. */
  onResetDefault?: () => void;
  disabled?: boolean;
}

/** One profile file as text: a byte counter against its limit, a conflict banner and, for the soul, a reset. */
export function ProfileFileEditor({ file, value, onChange, isDefault, conflict, onReload, onOverwrite, onResetDefault, disabled }: ProfileFileEditorProps) {
  const { t } = useI18n();
  const bytes = new TextEncoder().encode(value).length;
  const max = FILE_LIMITS[file];
  const over = bytes > max;
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2" data-testid={`profile-file-${file}`}>
      {conflict && (
        <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-warn bg-warn-bg p-3 text-sm text-warn">
          <span className="flex items-center gap-2">
            <AlertTriangle size={16} className="shrink-0" />
            {t("cfg.conflict", { file })}
          </span>
          <span className="flex shrink-0 gap-2">
            <button type="button" className="btn btn-sm" onClick={onReload} disabled={disabled}>
              {t("cfg.reload")}
            </button>
            <button type="button" className="btn btn-sm" onClick={onOverwrite} disabled={disabled || over}>
              {t("cfg.overwrite")}
            </button>
          </span>
        </div>
      )}
      <textarea
        aria-label={file}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        disabled={disabled}
        spellCheck={false}
        className="min-h-[300px] w-full flex-1 resize-y rounded-xl border border-line bg-panel p-3 font-mono text-xs outline-none focus:border-accent"
      />
      <div className="flex items-center justify-between gap-2 text-xs">
        <span className={`font-mono ${over ? "font-semibold text-bad" : "text-muted"}`}>
          {t("cfg.fileBytes", { n: bytes, max })}
          {over ? ` · ${t("cfg.overLimit")}` : ""}
          {isDefault ? ` · ${t("cfg.fileDefault")}` : ""}
        </span>
        {onResetDefault && (
          <button type="button" className="btn btn-sm" onClick={onResetDefault} disabled={disabled}>
            <RotateCcw size={12} /> {t("cfg.resetSoul")}
          </button>
        )}
      </div>
    </div>
  );
}
