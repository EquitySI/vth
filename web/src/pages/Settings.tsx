import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { clearDataCache, dataSettingsView, installState, installUpdate, setDataSettings, versionInfo, viewed, asScreenError } from "../api/settings";
import { appRestart, isDesktop } from "../api/desktop";
import type { SettingsView, UpdateInfo } from "../design/contract/settings";
import { UpdatingMark } from "../design/primitives";
import { type SettingsCalls, Settings as SettingsScreen } from "../screens/settings/Settings";
import { readSettingsAddress, type SectionId, type ShellCheck } from "../screens/settings/settings";
import { datasetAddress } from "../screens/datasets/entries";
import { UPDATE_KEY, type UpdateInfo as ShellUpdate, checkForUpdate } from "../components/UpdateDialog";
import { useI18n } from "../lib/i18n";
import { useThemePref } from "../lib/theme";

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

/** Settings and update (S-31, Spec 16 section 18.28): the version, the update, the theme and the language, and the Data
 * section (S-38, 18.35, `/settings?tab=data`): what the data cache holds in each process, its budget and the SQL limits.
 * It sends no check when it opens: it shows the answer of the shell's one check per page load (`useUpdateCheck`, without
 * `--force`). */
export function Settings() {
  const [theme, setTheme] = useThemePref();
  const { locale, setLocale } = useI18n();
  const queries = useQueryClient();
  const navigate = useNavigate();
  const [query, setQuery] = useSearchParams();
  const address = useMemo(() => readSettingsAddress(query), [query]);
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

  const api: SettingsCalls = useMemo(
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
      checkUpdate: async () => {
        const info = await viewed(() => checkForUpdate(true), "update check");
        // The system menu and the update dialog read the same answer.
        queries.setQueryData(UPDATE_KEY, info);
        return viewOf(info);
      },
      installUpdate,
      dataSettings: () => viewed(dataSettingsView, "data cache status"),
      setDataSettings,
      clearDataCache: () => viewed(clearDataCache, "data cache clear"),
    }),
    [queries, theme, locale],
  );

  return (
    <>
      {/* The shell does not mount the mark yet; a read again that keeps the data says "Updating" here. */}
      <UpdatingMark />
      <SettingsScreen
        api={api}
        now={now}
        theme={theme}
        onTheme={setTheme}
        locale={locale}
        onLocale={setLocale}
        shell={shell}
        onRestart={isDesktop() ? () => void appRestart().catch(() => undefined) : undefined}
        address={address}
        onSection={(section: SectionId) => setQuery(section === "general" ? {} : { tab: section }, { replace: true })}
        onDataset={(id) => navigate(datasetAddress(id))}
      />
    </>
  );
}
