import type { DockSession } from "../../api/dock-types";
import { useI18n } from "../../lib/i18n";

/** The sessions of one bot as a list for the picker: Home, the other sessions newest first, then History. */
export function pickerGroups(sessions: DockSession[], homeId: string | null) {
  const byNewest = (a: DockSession, b: DockSession) => (a.updated_at < b.updated_at ? 1 : a.updated_at > b.updated_at ? -1 : 0);
  const rest = sessions.filter((s) => s.id !== homeId);
  return {
    sessions: rest.filter((s) => !s.home_until).sort(byNewest),
    history: rest.filter((s) => Boolean(s.home_until)).sort(byNewest),
  };
}

export interface SessionPickerProps {
  sessions: DockSession[];
  homeId: string | null;
  value: string | null;
  onChange: (id: string) => void;
  disabled?: boolean;
}

/** Home first, then the other sessions; a Home that was renewed is listed under History. */
export function SessionPicker({ sessions, homeId, value, onChange, disabled }: SessionPickerProps) {
  const { t } = useI18n();
  const { sessions: others, history } = pickerGroups(sessions, homeId);
  const title = (s: DockSession) => s.title || t("botChat.untitled");
  return (
    <select
      aria-label={t("dock.session")}
      className="input !w-auto min-w-0 max-w-full flex-1 !py-1 text-xs"
      value={value ?? ""}
      disabled={disabled}
      onChange={(e) => onChange(e.target.value)}
    >
      {homeId && <option value={homeId}>{t("dock.home")}</option>}
      {others.map((s) => (
        <option key={s.id} value={s.id}>
          {title(s)}
        </option>
      ))}
      {history.length > 0 && (
        <optgroup label={t("dock.history")}>
          {history.map((s) => (
            <option key={s.id} value={s.id}>
              {title(s)}
            </option>
          ))}
        </optgroup>
      )}
    </select>
  );
}
