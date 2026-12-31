import { useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";
import { Navigate, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { chatHarnessesList, chatModels, type HarnessInfo } from "../api/chat";
import { run } from "../api/cli";
import { exampleFundApi } from "../api/examples";
import { installState, versionInfo, viewed } from "../api/settings";
import type { HarnessRow, SettingsView } from "../design/contract/settings";
import { UpdatingMark, useDevice } from "../design/primitives";
import { SETTINGS_PAGES, settingsPageOf } from "../screens/app-settings/pages";
import { copyText } from "../screens/connections/copyText";
import { ExamplesTab } from "../screens/settings/ExamplesTab";
import { type SettingsCalls, Settings as SettingsScreen } from "../screens/settings/Settings";
import { movedAddress, readSettingsAddress, writeSettingsAddress } from "../screens/settings/settings";
import { useI18n } from "../lib/i18n";
import { useThemePref } from "../lib/theme";
import { AppSettings, useUpdateCalls } from "./AppSettings";

const now = () => new Date().toISOString();

/** A row of `chat harnesses` as the table reads it; the models come after, from `chat models`. */
export const harnessRowOf = (info: HarnessInfo): HarnessRow => ({
  name: info.name,
  detected: info.detected,
  path: info.path,
  version: info.version,
  enabled: info.enabled,
  default_model: info.default_model || null,
  extra_args: info.extra_args,
  login_hint: info.login_hint ?? null,
  last_turn: info.last_turn ?? null,
  models: [],
});

/** `chat harnesses set`: an empty model goes as `--model ""`, which gives the choice back to the harness. */
const setHarness = (name: string, change: { enabled?: boolean | undefined; default_model?: string | undefined }) =>
  run<HarnessInfo>([
    "chat",
    "harnesses",
    "set",
    name,
    ...(change.default_model === undefined ? [] : ["--model", change.default_model]),
    ...(change.enabled === true ? ["--enable"] : change.enabled === false ? ["--disable"] : []),
  ]);

/** Settings by the width: below 1 024 px the app's own list and pages (`AppSettings`), from there up the page of the PC, which
 * has no `/settings/<page>` and sends each on to what it shows of it. */
export function Settings() {
  const { platform } = useDevice();
  const page = settingsPageOf(useLocation().pathname);
  if (platform === "app") {
    return <AppSettings />;
  }
  return page === null ? <PcSettings /> : <Navigate to={SETTINGS_PAGES[page].pc} replace />;
}

/** Settings and update (S-31, Spec 16 section 18.28, `/settings?tab=general|theme|language|harnesses|examples`): the
 * version and the update, the theme, the language, the harnesses and the example fund. It sends no check when it opens: it shows the answer of the
 * shell's one check per page load (`useUpdateCheck`, without `--force`). The old Data tab is the Storage panel of the
 * datasets page now: its address lands there. */
function PcSettings() {
  const [theme, setTheme] = useThemePref();
  const { locale, setLocale } = useI18n();
  const queries = useQueryClient();
  const navigate = useNavigate();
  const [query, setQuery] = useSearchParams();
  const address = useMemo(() => readSettingsAddress(query), [query]);
  const moved = movedAddress(query);
  const { shell, checkUpdate, installUpdate, onRestart } = useUpdateCalls();

  const api: SettingsCalls = useMemo(
    () => ({
      settings: async (): Promise<SettingsView> => {
        const [version, harnesses] = await Promise.all([viewed(versionInfo, "version"), viewed(chatHarnessesList, "chat harnesses")]);
        return {
          theme,
          locale,
          version,
          update: null,
          install: installState(),
          device: null,
          harnesses: harnesses.map(harnessRowOf),
          app: null,
        };
      },
      checkUpdate,
      installUpdate,
      setHarness: async (name, change) => harnessRowOf(await viewed(() => setHarness(name, change), "chat harnesses set")),
      models: async (name) => (await chatModels(name)).items.map((model) => model.id),
    }),
    [theme, locale, checkUpdate, installUpdate],
  );

  if (moved) {
    return <Navigate to={moved} replace />;
  }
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
        copy={copyText}
        onRestart={onRestart}
        address={address}
        onTab={(tab) => setQuery(writeSettingsAddress({ tab, harness: null }).split("?")[1] ?? "", { replace: true })}
        onHarnessOpen={(harness) => setQuery(writeSettingsAddress({ tab: "harnesses", harness }).split("?")[1] ?? "", { replace: true })}
        examples={<ExamplesTab api={exampleFundApi} now={now} copy={copyText} onOpen={navigate} onEnded={() => void queries.invalidateQueries()} />}
      />
    </>
  );
}
