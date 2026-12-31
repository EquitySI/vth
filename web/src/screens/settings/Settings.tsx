import { useEffect, useReducer, useState, type ReactNode } from "react";
import type {
  HarnessChange,
  HarnessRow,
  InstallEvent,
  InstallResult,
  Locale,
  SettingsView as SettingsData,
  ThemePref,
  UpdateInfo,
} from "../../design/contract/settings";
import { useTicker } from "../devices/useTicker";
import { NowProvider } from "../shared/clock";
import { toErrorView, useResource } from "../shared/resource";
import { SettingsView } from "./SettingsView";
import type { SettingsActions } from "./SettingsActions";
import type { UpdateActions } from "./UpdateCard";
import { harnessKey, initialSettingsUi, settingsUi, type SettingsAddress, type SettingsTab, type ShellCheck } from "./settings";

// S-31: Settings. Reads the page once, then each control calls its own command: a check asks for the newest release,
// an install streams its steps, a harness is turned on or off or given a default model. The theme and the language
// are the device's: the app owns them and hands them down. Settings sends no check when it opens: it shows what the
// shell's one check per page load said (`shell`). The tab and the open harness are the address's.

/** The calls of this screen. */
export interface SettingsCalls {
  /** The page's data: `version`, what the PC says of an install that runs or ran, and `chat harnesses`. */
  settings(): Promise<SettingsData>;
  /** `update check --force`: asks for the newest published release. */
  checkUpdate(): Promise<UpdateInfo>;
  /** `update install`, streamed: calls `onEvent` for each step and resolves when the install ends. */
  installUpdate(onEvent: (event: InstallEvent) => void): Promise<InstallResult>;
  /** `chat harnesses set <name> --model M` or `--enable` / `--disable`. */
  setHarness(name: string, change: HarnessChange): Promise<HarnessRow>;
  /** `chat models <name>`: the models a found harness offers, read after the page so a slow harness never holds it. */
  models(name: string): Promise<string[]>;
}

/** What reads the version and runs the update, on every width. */
export type UpdateCalls = Pick<SettingsCalls, "settings" | "checkUpdate" | "installUpdate">;

export interface UpdateOptions {
  api: UpdateCalls;
  now: () => string;
  /** What the shell's check of this page load has said. */
  shell: ShellCheck;
  /** Restart the desktop app; absent in a browser. */
  onRestart?: (() => void) | undefined;
}

/** The version that runs and its update: the read of the page, the check, the question and the streamed install. The PC's
 * Settings and the app's below 1 024 px (screens/app-settings) both run on it, so they send the same commands. */
export function useSettings({ api, now, shell, onRestart }: UpdateOptions) {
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

  const actions: UpdateActions & Pick<SettingsActions, "onRetry"> = {
    onCheck: check,
    onAskInstall: () => dispatch({ type: "ask-install" }),
    onInstall: install,
    onCloseDialog: () => dispatch({ type: "close-dialog" }),
    onRefresh: resource.refresh,
    onRetry: resource.retry,
    onRestart,
  };

  // What the shell found is the view's, whatever the PC answered.
  const state = resource.state.data
    ? { ...resource.state, data: { ...resource.state.data, update: shell.status === "ready" ? shell.info : resource.state.data.update } }
    : resource.state;
  return { state, ui, dispatch, patch: resource.patch, actions };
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
  /** Put text on the clipboard. */
  copy: (text: string) => void;
  /** Restart the desktop app; absent in a browser. */
  onRestart?: (() => void) | undefined;
  address: SettingsAddress;
  /** Keep the tab pressed in the address, without a history entry. */
  onTab: (tab: SettingsTab) => void;
  /** Open or close a harness's row. */
  onHarnessOpen: (name: string | null) => void;
  /** The Examples tab. */
  examples?: ReactNode | undefined;
}

export function Settings({ api, now, theme, onTheme, locale, onLocale, shell, copy, onRestart, address, onTab, onHarnessOpen, examples }: SettingsProps) {
  const { state, ui, dispatch, patch, actions: update } = useSettings({ api, now, shell, onRestart });
  // "Worked 2 min ago" is measured against a clock that moves once a minute.
  const clock = useTicker(now, 60_000);
  // The tab follows what was pressed; a new address (Back, a link) puts its own.
  const [place, setPlace] = useState({ from: address.tab, tab: address.tab });
  if (place.from !== address.tab) {
    setPlace({ from: address.tab, tab: address.tab });
  }

  // The models of each found harness, one read each once the rows are on the page. A read that fails leaves the
  // harness's own default as the only choice.
  const found = state.data?.harnesses?.filter((row) => row.detected).map((row) => row.name).join(",") ?? "";
  useEffect(() => {
    if (!found) {
      return;
    }
    let live = true;
    for (const name of found.split(",")) {
      api.models(name).then(
        (models) => {
          if (live) {
            patch((view) => ({ ...view, harnesses: view.harnesses?.map((row) => (row.name === name ? { ...row, models } : row)) ?? null }));
          }
        },
        () => undefined,
      );
    }
    return () => {
      live = false;
    };
  }, [api, found, patch]);

  const changeHarness = (name: string, change: HarnessChange): Promise<void> | void => {
    const key = harnessKey(name);
    if (ui.busy.includes(key)) {
      return;
    }
    dispatch({ type: "change", key });
    // Returned, so the switch or the select that made the change shows it busy until the answer.
    return api.setHarness(name, change).then(
      (row) => {
        patch((view) => ({
          ...view,
          harnesses: view.harnesses?.map((item) => (item.name === name ? { ...row, models: row.models.length > 0 ? row.models : item.models } : item)) ?? null,
        }));
        dispatch({ type: "changed", key });
      },
      (error: unknown) => dispatch({ type: "change-failed", key, message: toErrorView(error).message }),
    );
  };

  const actions: SettingsActions = {
    ...update,
    onTheme,
    onLocale,
    onHarnessEnabled: (name, enabled) => changeHarness(name, { enabled }),
    onHarnessModel: (name, model) => changeHarness(name, { default_model: model }),
    onCopy: (id, text) => {
      copy(text);
      dispatch({ type: "copied", id });
    },
    onDismiss: (key) => dispatch({ type: "dismiss", key }),
    onTab: (tab) => {
      setPlace({ from: address.tab, tab });
      onTab(tab);
    },
    onHarnessOpen,
  };

  // What the person chose on this device is the view's, whatever the PC answered.
  const shown = state.data ? { ...state, data: { ...state.data, locale } } : state;
  return (
    <NowProvider now={clock}>
      <SettingsView state={shown} ui={ui} theme={theme} address={{ tab: place.tab, harness: address.harness }} actions={actions} examples={examples} />
    </NowProvider>
  );
}
