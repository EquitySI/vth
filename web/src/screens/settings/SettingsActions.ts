import type { Locale, ThemePref } from "../../design/contract/settings";

/** Everything a person can do on Settings. The container wires each to the API or the device. */
export interface SettingsActions {
  onTheme: (pref: ThemePref) => void;
  onLocale: (locale: Locale) => void;
  /** Ask the PC for the newest published release. */
  onCheck: () => void;
  /** "Install 0.3.1": opens the question. */
  onAskInstall: () => void;
  /** Yes, install it. */
  onInstall: () => void;
  onCloseDialog: () => void;
  /** Read the page again: an install that started elsewhere may have ended. */
  onRefresh: () => void;
  onRetry: () => void;
  /** Restart the desktop app after it installed its own update; absent in a browser. */
  onRestart?: (() => void) | undefined;
}
