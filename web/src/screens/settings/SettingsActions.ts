import type { DataSettingKey, Locale, ThemePref } from "../../design/contract/settings";
import type { Box } from "./data";
import type { SectionId } from "./settings";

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
  /** A value typed in the Data section and not yet saved. */
  onDataType: (key: DataSettingKey, text: string) => void;
  /** Save what a box of the Data section holds. */
  onDataSave: (box: Box) => void;
  onDataRetry: () => void;
  /** "Clear": opens the question. */
  onAskClear: () => void;
  /** Yes, empty the cache of the process that answers. */
  onClearCache: () => void;
  onMoreCached: () => void;
  /** Open the dataset an entry of the data cache holds. */
  onOpenDataset: (dataset: string) => void;
  /** Jump to a section and keep it in the address. */
  onSection: (section: SectionId) => void;
  /** Restart the desktop app after it installed its own update; absent in a browser. */
  onRestart?: (() => void) | undefined;
}
