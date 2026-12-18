import type { ErrorView } from "../../design/contract/common";
import type {
  InstallEvent,
  InstallMode,
  InstallResult,
  Locale,
  SettingsView,
  ThemePref,
  UpdateInfo,
} from "../../design/contract/settings";
import { dataReducer, initialDataUi, type DataAction, type DataUi } from "./data";

// The words and the rules of Settings (S-31) that the view draws and the container drives. Everything here is
// pure: the update flow, the address and the reducer of what is open or busy. The Data section (S-38) has its own
// rules in `data.ts`. The design also holds the phone's pairing data and the harness table; the packages that
// build those take them over.

export const THEME_OPTIONS: { value: ThemePref; label: string }[] = [
  { value: "auto", label: "Auto" },
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
];

export const LOCALE_OPTIONS: { value: Locale; label: string }[] = [
  { value: "en", label: "English" },
  { value: "vi", label: "Tiếng Việt" },
];

export function isThemePref(value: string): value is ThemePref {
  return value === "auto" || value === "light" || value === "dark";
}

export function isLocale(value: string): value is Locale {
  return value === "en" || value === "vi";
}

export const MODE_TEXT: Record<InstallMode, string> = {
  pip_wheel: "A Python package (wheel)",
  editable_git: "A source checkout (git)",
  frozen_sidecar: "The desktop app's bundled build",
  desktop_app: "The desktop app",
};

export const RESTART_TEXT = "Restart vth to run the new version.";
export const RESTART_APP_TEXT = "Restart the app to run the new version.";

/** Only a wheel installation is changed by `update install` (Spec 28); a checkout is updated with git, and the
 * bundled build is replaced by the desktop app. On the desktop the check is the app's own, and so is the install. */
export function canInstall(info: UpdateInfo | null): info is UpdateInfo & { latest_version: string } {
  return (
    info !== null &&
    info.update_available &&
    (info.install_mode === "pip_wheel" || info.install_mode === "desktop_app") &&
    info.latest_version !== null
  );
}

/** The newer version the check found, or null when there is none. */
export function newerOf(info: UpdateInfo | null): string | null {
  return info?.update_available && info.latest_version ? info.latest_version : null;
}

// ---------------------------------------------------------------------------------------------- update flow

export type UpdateFlow =
  | { step: "idle" }
  | { step: "checking" }
  | { step: "checked"; info: UpdateInfo }
  | { step: "check-failed"; error: ErrorView }
  /** This page started the install and its stream is running. `percent` is null until a step has a length. */
  | { step: "installing"; info: UpdateInfo; percent: number | null; message: string | null }
  /** An install started somewhere else was running when the page loaded: the page can only read again. */
  | { step: "elsewhere"; message: string | null }
  | { step: "installed"; result: InstallResult }
  | { step: "install-failed"; error: ErrorView; info: UpdateInfo };

/** Where the flow starts for what the PC said on load. */
export function flowOf(view: SettingsView): UpdateFlow {
  if (view.install.state === "running") {
    return { step: "elsewhere", message: view.install.message };
  }
  if (view.install.state === "done" && view.install.message) {
    return { step: "installed", result: { version: view.update?.latest_version ?? "", message: view.install.message } };
  }
  return view.update ? { step: "checked", info: view.update } : { step: "idle" };
}

export function isWorking(flow: UpdateFlow): boolean {
  return flow.step === "checking" || flow.step === "installing";
}

// ------------------------------------------------------------------------------------------------ address

export type SectionId = "general" | "data";

export const SECTIONS: { id: SectionId; label: string }[] = [
  { id: "general", label: "General" },
  { id: "data", label: "Data" },
];

/** What the address keeps: the section it jumps to (`/settings?tab=data`, Spec 16 section 13.2; the old `?section=` redirects). */
export interface SettingsAddress {
  section: SectionId | null;
}

export const NO_ADDRESS: SettingsAddress = { section: null };

export function isSection(value: string | null): value is SectionId {
  return SECTIONS.some((section) => section.id === value);
}

export function readSettingsAddress(query: URLSearchParams): SettingsAddress {
  const section = query.get("tab");
  return { section: isSection(section) ? section : null };
}

// ------------------------------------------------------------------------------------------------ reducer

export type Dialog = "install" | "clear-cache";

export interface SettingsUi {
  update: UpdateFlow;
  dialog: Dialog | null;
  data: DataUi;
}

export const initialSettingsUi: SettingsUi = { update: { step: "idle" }, dialog: null, data: initialDataUi };

/** What the shell's one check per page load has said (Spec 16 section 18.1): Settings sends no check of its own. */
export type ShellCheck =
  | { status: "pending" }
  | { status: "ready"; info: UpdateInfo }
  | { status: "failed"; error: ErrorView };

export type SettingsAction =
  | { type: "loaded"; view: SettingsView }
  | { type: "shell"; check: ShellCheck }
  | { type: "check" }
  | { type: "checked"; info: UpdateInfo }
  | { type: "check-failed"; error: ErrorView }
  | { type: "ask-install" }
  | { type: "close-dialog" }
  | { type: "install" }
  | { type: "install-event"; event: InstallEvent }
  | { type: "installed"; result: InstallResult }
  | { type: "install-failed"; error: ErrorView }
  | { type: "ask-clear" }
  | DataAction;

export function settingsUi(ui: SettingsUi, action: SettingsAction): SettingsUi {
  const { update } = ui;
  switch (action.type) {
    case "loaded":
      // The flow starts from the PC's answer only while nothing of this page's own is running or shown.
      return update.step === "idle" || update.step === "elsewhere" ? { ...ui, update: flowOf(action.view) } : ui;
    case "shell":
      // The shell's answer shows until a check or an install of this page's own has a word to say.
      if (update.step !== "idle" && update.step !== "checked") {
        return ui;
      }
      if (action.check.status === "ready") {
        return { ...ui, update: { step: "checked", info: action.check.info } };
      }
      return action.check.status === "failed" ? { ...ui, update: { step: "check-failed", error: action.check.error } } : ui;
    case "check":
      return isWorking(update) ? ui : { ...ui, update: { step: "checking" } };
    case "checked":
      return update.step === "checking" ? { ...ui, update: { step: "checked", info: action.info } } : ui;
    case "check-failed":
      return update.step === "checking" ? { ...ui, update: { step: "check-failed", error: action.error } } : ui;
    case "ask-install":
      return update.step === "checked" && canInstall(update.info) ? { ...ui, dialog: "install" } : ui;
    case "close-dialog":
      return { ...ui, dialog: null };
    case "install":
      return ui.dialog === "install" && update.step === "checked"
        ? { ...ui, dialog: null, update: { step: "installing", info: update.info, percent: null, message: null } }
        : ui;
    case "install-event":
      return update.step === "installing"
        ? { ...ui, update: { ...update, percent: action.event.percent ?? update.percent, message: action.event.message } }
        : ui;
    case "installed":
      return update.step === "installing" ? { ...ui, update: { step: "installed", result: action.result } } : ui;
    case "install-failed":
      return update.step === "installing"
        ? { ...ui, update: { step: "install-failed", error: action.error, info: update.info } }
        : ui;
    case "ask-clear":
      return { ...ui, dialog: "clear-cache" };
    case "data-clearing":
      return { ...ui, dialog: null, data: dataReducer(ui.data, action) };
    case "data-type":
    case "data-saving":
    case "data-saved":
    case "data-refused":
    case "data-save-failed":
    case "data-cleared":
    case "data-clear-failed":
    case "data-more":
      return { ...ui, data: dataReducer(ui.data, action) };
  }
}
