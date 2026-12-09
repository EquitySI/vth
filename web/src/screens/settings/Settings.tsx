import { useEffect, useReducer } from "react";
import type { InstallEvent, InstallResult, Locale, SettingsView as SettingsData, ThemePref, UpdateInfo } from "../../design/contract/settings";
import { toErrorView, useResource } from "../shared/resource";
import { SettingsView } from "./SettingsView";
import type { SettingsActions } from "./SettingsActions";
import { initialSettingsUi, settingsUi, type ShellCheck } from "./settings";

// S-31: Settings. Reads the page once, then each control calls its own command: a check asks for the newest release,
// an install streams its steps. The theme and the language are the device's: the app owns them and hands them down.
// Settings sends no check when it opens: it shows what the shell's one check per page load said (`shell`).

/** The calls of this screen. */
export interface SettingsCalls {
  /** The page's data: `["version"]` and what the PC says of an install that runs or ran. */
  settings(): Promise<SettingsData>;
  /** `update check --force`: asks for the newest published release. */
  checkUpdate(): Promise<UpdateInfo>;
  /** `update install`, streamed: calls `onEvent` for each step and resolves when the install ends. */
  installUpdate(onEvent: (event: InstallEvent) => void): Promise<InstallResult>;
}

export interface SettingsProps {
  api: SettingsCalls;
  /** The clock, as an ISO time. */
  now: () => string;
  /** The theme and the language of this device, and how to change them: the app keeps them. */
  theme: ThemePref;
  onTheme: (pref: ThemePref) => void;
  locale: Locale;
  onLocale: (locale: Locale) => void;
  /** What the shell's check of this page load has said. */
  shell: ShellCheck;
  /** Restart the desktop app; absent in a browser. */
  onRestart?: (() => void) | undefined;
}

export function Settings({ api, now, theme, onTheme, locale, onLocale, shell, onRestart }: SettingsProps) {
  const [ui, dispatch] = useReducer(settingsUi, initialSettingsUi);
  const resource = useResource<SettingsData>(async (signal) => {
    const view = await api.settings();
    if (!signal.aborted) {
      dispatch({ type: "loaded", view });
    }
    return view;
  }, { now });
  const loaded = resource.state.data !== null;
  useEffect(() => {
    if (loaded) {
      dispatch({ type: "shell", check: shell });
    }
  }, [loaded, shell]);

  const check = () => {
    dispatch({ type: "check" });
    api.checkUpdate().then(
      (info) => dispatch({ type: "checked", info }),
      (error: unknown) => dispatch({ type: "check-failed", error: toErrorView(error) }),
    );
  };

  const install = () => {
    dispatch({ type: "install" });
    api
      .installUpdate((event) => dispatch({ type: "install-event", event }))
      .then(
        (result) => dispatch({ type: "installed", result }),
        (error: unknown) => dispatch({ type: "install-failed", error: toErrorView(error) }),
      );
  };

  const actions: SettingsActions = {
    onTheme,
    onLocale,
    onCheck: check,
    onAskInstall: () => dispatch({ type: "ask-install" }),
    onInstall: install,
    onCloseDialog: () => dispatch({ type: "close-dialog" }),
    onRefresh: resource.refresh,
    onRetry: resource.retry,
    onRestart,
  };

  // What the person chose on this device and what the shell found are the view's, whatever the PC answered.
  const shown = resource.state.data
    ? { ...resource.state, data: { ...resource.state.data, locale, update: shell.status === "ready" ? shell.info : resource.state.data.update } }
    : resource.state;
  return <SettingsView state={shown} ui={ui} theme={theme} actions={actions} />;
}
