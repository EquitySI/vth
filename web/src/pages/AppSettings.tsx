import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";
import { useLocation, useNavigate, useOutletContext } from "react-router-dom";
import { appRestart, isDesktop } from "../api/desktop";
import { asScreenError, installState, installUpdate, versionInfo, viewed } from "../api/settings";
import type { SettingsView, UpdateInfo } from "../design/contract/settings";
import { useI18n } from "../lib/i18n";
import { useThemePref } from "../lib/theme";
import { AppSettings as AppSettingsScreen } from "../screens/app-settings/AppSettings";
import { SETTINGS_ROOT, settingsPageAddress, settingsPageOf } from "../screens/app-settings/pages";
import type { AppLink } from "../screens/app-shell/AppShellView";
import { copyText } from "../screens/connections/copyText";
import type { SettingsCalls } from "../screens/settings/Settings";
import type { ShellCheck } from "../screens/settings/settings";
import { UPDATE_KEY, type UpdateInfo as ShellUpdate, checkForUpdate } from "../screens/settings/updateCheck";

const now = () => new Date().toISOString();

/** The shell's check as the screen reads it. */
const viewOf = (info: ShellUpdate): UpdateInfo => ({
  current_version: info.current,
  latest_version: info.latest,
  update_available: info.available,
  install_mode: info.mode === "desktop" ? "desktop_app" : info.mode,
  published_at: info.published,
  notes: info.notes,
});

/** The answer of the shell's one check per page load, and the check, the install and the restart: the same for the Settings
 * of the PC and of the app below 1 024 px. */
export function useUpdateCalls(): Pick<SettingsCalls, "checkUpdate" | "installUpdate"> & { shell: ShellCheck; onRestart: (() => void) | undefined } {
  const queries = useQueryClient();
  // The shell's query, read without starting it: `enabled: false` never fetches, not even again after a failure.
  const check = useQuery({ queryKey: UPDATE_KEY, queryFn: () => checkForUpdate(false), enabled: false, staleTime: Infinity });
  const shell: ShellCheck = useMemo(
    () =>
      check.data
        ? { status: "ready", info: viewOf(check.data) }
        : check.isError
          ? { status: "failed", error: asScreenError(check.error, "update check").view }
          : { status: "pending" },
    [check.data, check.isError, check.error],
  );
  return useMemo(
    () => ({
      shell,
      checkUpdate: async () => {
        const info = await viewed(() => checkForUpdate(true), "update check");
        // The system menu reads the same answer.
        queries.setQueryData(UPDATE_KEY, info);
        return viewOf(info);
      },
      installUpdate,
      onRestart: isDesktop() ? () => void appRestart().catch(() => undefined) : undefined,
    }),
    [queries, shell],
  );
}

/** Settings below 1 024 px (`/settings` and `/settings/<page>`): the list and its four pages. It reads `version` and has
 * the update of the PC's Settings; the harnesses and the example fund are the PC's only. */
export function AppSettings() {
  const link = useOutletContext<AppLink>();
  const [theme] = useThemePref();
  const { locale } = useI18n();
  const queries = useQueryClient();
  const navigate = useNavigate();
  const { pathname, state } = useLocation();
  const { shell, checkUpdate, installUpdate, onRestart } = useUpdateCalls();
  const api = useMemo(
    () => ({
      settings: async (): Promise<SettingsView> => ({
        theme,
        locale,
        version: await viewed(versionInfo, "version"),
        update: null,
        install: installState(),
        device: null,
        harnesses: null,
        app: null,
      }),
      checkUpdate,
      installUpdate,
    }),
    [theme, locale, checkUpdate, installUpdate],
  );
  // A page opened from the list goes back to it as Back of the browser does; one opened by its address is replaced by it.
  const fromList = (state as { fromList?: boolean } | null)?.fromList === true;
  return (
    <AppSettingsScreen
      api={api}
      now={now}
      shell={shell}
      onRestart={onRestart}
      link={link}
      page={settingsPageOf(pathname)}
      copy={copyText}
      // The reads of the banner's Retry; it is over when the server has answered, or has not.
      onTry={() => {
        link.onRetry();
        return queries.refetchQueries({ queryKey: ["health"] }, { cancelRefetch: false });
      }}
      onOpen={(page) => navigate(settingsPageAddress(page), { state: { fromList: true } })}
      onBack={() => (fromList ? navigate(-1) : navigate(SETTINGS_ROOT, { replace: true }))}
    />
  );
}
