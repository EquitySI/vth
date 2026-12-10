import { useEffect, useReducer, useState } from "react";
import type {
  DataSettings,
  DataSettingsView,
  InstallEvent,
  InstallResult,
  Locale,
  SettingsView as SettingsData,
  ThemePref,
  UpdateInfo,
} from "../../design/contract/settings";
import { toErrorView, useResource } from "../shared/resource";
import { changeOf, keyOfOption, type Box } from "./data";
import { SettingsView } from "./SettingsView";
import type { SettingsActions } from "./SettingsActions";
import { initialSettingsUi, settingsUi, type SectionId, type SettingsAddress, type ShellCheck } from "./settings";

// S-31: Settings. Reads the page once, then each control calls its own command: a check asks for the newest release,
// an install streams its steps. The theme and the language are the device's: the app owns them and hands them down.
// Settings sends no check when it opens: it shows what the shell's one check per page load said (`shell`).
// The Data section (S-38) is read apart, every 10 s while the page is open, and saves its values or clears the cache
// through its own calls.

/** `data cache status` is read this often while the section is open. */
const DATA_REFRESH_MS = 10_000;

/** The calls of this screen. */
export interface SettingsCalls {
  /** The page's data: `["version"]` and what the PC says of an install that runs or ran. */
  settings(): Promise<SettingsData>;
  /** `update check --force`: asks for the newest published release. */
  checkUpdate(): Promise<UpdateInfo>;
  /** `update install`, streamed: calls `onEvent` for each step and resolves when the install ends. */
  installUpdate(onEvent: (event: InstallEvent) => void): Promise<InstallResult>;
  /** `data cache status` and `config show`: the cache of every process and where each setting comes from. */
  dataSettings(signal: AbortSignal): Promise<DataSettingsView>;
  /** `data cache set`: a value out of range is refused, the problem's field being its option. */
  setDataSettings(change: Partial<DataSettings>): Promise<DataSettingsView>;
  /** `data cache clear`: the cache of the process that answers. */
  clearDataCache(): Promise<DataSettingsView>;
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
  /** The section the address names (`?section=data`). */
  address: SettingsAddress;
  /** Keep the section jumped to in the address, without a history entry. */
  onSection: (section: SectionId) => void;
  /** Open the dataset an entry of the data cache holds. */
  onDataset: (dataset: string) => void;
}

export function Settings({ api, now, theme, onTheme, locale, onLocale, shell, onRestart, address, onSection, onDataset }: SettingsProps) {
  const [ui, dispatch] = useReducer(settingsUi, initialSettingsUi);
  // The section follows what was pressed; a new address (Back, a link) puts its own.
  const [place, setPlace] = useState({ from: address.section, section: address.section });
  if (place.from !== address.section) {
    setPlace({ from: address.section, section: address.section });
  }
  const cache = useResource<DataSettingsView>((signal) => api.dataSettings(signal), { now, refreshMs: DATA_REFRESH_MS });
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

  const saveData = (box: Box) => {
    const change = cache.state.data ? changeOf(ui.data, cache.state.data, box) : null;
    if (!change) {
      return;
    }
    dispatch({ type: "data-saving", box });
    api.setDataSettings(change).then(
      (view) => {
        cache.patch(() => view);
        dispatch({ type: "data-saved", box });
      },
      (error: unknown) => {
        const { message, problems } = toErrorView(error);
        // A refused value is said under its field; anything else under the Save that failed.
        const key = keyOfOption(problems[0]?.field ?? "");
        dispatch(key ? { type: "data-refused", box, key, message } : { type: "data-save-failed", box, message });
      },
    );
  };

  const clearCache = () => {
    dispatch({ type: "data-clearing" });
    api.clearDataCache().then(
      (view) => {
        cache.patch(() => view);
        dispatch({ type: "data-cleared" });
      },
      (error: unknown) => dispatch({ type: "data-clear-failed", message: toErrorView(error).message }),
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
    onDataType: (key, text) => dispatch({ type: "data-type", key, text }),
    onDataSave: saveData,
    // With the figures on the page, a retry reads again beside them ("Updating"); with none it draws the loading rows.
    onDataRetry: cache.state.data ? cache.refresh : cache.retry,
    onAskClear: () => dispatch({ type: "ask-clear" }),
    onClearCache: clearCache,
    onMoreCached: () => dispatch({ type: "data-more" }),
    onOpenDataset: onDataset,
    onSection: (section) => {
      setPlace({ from: address.section, section });
      onSection(section);
    },
  };

  // What the person chose on this device and what the shell found are the view's, whatever the PC answered.
  const shown = resource.state.data
    ? { ...resource.state, data: { ...resource.state.data, locale, update: shell.status === "ready" ? shell.info : resource.state.data.update } }
    : resource.state;
  return <SettingsView state={shown} data={cache.state} ui={ui} theme={theme} address={{ section: place.section }} actions={actions} />;
}
