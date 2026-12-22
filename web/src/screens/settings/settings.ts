import type { ErrorView } from "../../design/contract/common";
import type {
  HarnessRow,
  HarnessTurn,
  InstallEvent,
  InstallMode,
  InstallResult,
  Locale,
  SettingsView,
  ThemePref,
  UpdateInfo,
} from "../../design/contract/settings";
import { formatAgo } from "../shared/format";

// The words and the rules of Settings (S-31) that the view draws and the container drives. Everything here is
// pure: the update flow, the harness commands, the tabs of the address and the reducer of what is open or busy. The
// data cache settings are the Storage panel of the datasets page (`screens/datasets/storage`), which reads its rules
// from `data.ts`.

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

// ----------------------------------------------------------------------------------------------- harnesses

export type HarnessTone = "success" | "warning" | "muted";

/** A harness is Ready when it is found and enabled (the chat picker lists only those, Spec 16 row 24). */
export function harnessBadge(row: HarnessRow): { label: string; tone: HarnessTone } {
  if (!row.detected) {
    return { label: "Not found", tone: "muted" };
  }
  return row.enabled ? { label: "Ready", tone: "success" } : { label: "Disabled", tone: "warning" };
}

export function argsText(row: HarnessRow): string {
  return row.extra_args.length === 0 ? "None" : row.extra_args.join(" ");
}

/** A value the person fills in a command they copy. */
const slot = (name: string) => `<${name}>`;

/** The command that sets the two values this page only shows (Spec 29 section 3 rule 5). */
export function setCommand(row: HarnessRow): string {
  return `vth chat harnesses set ${row.name} --path ${slot("path")} --arg ${slot("argument")}`;
}

export function turnText(turn: HarnessTurn | null, now: Date): string {
  if (!turn) {
    return "No turn yet";
  }
  const when = formatAgo(turn.at, now);
  return turn.ok ? `Worked ${when}` : `Failed ${when}${turn.message ? `: ${turn.message}` : turn.code ? `: ${turn.code}` : ""}`;
}

/** The models a Select offers: the harness's own list, and the stored default when it is not in it. */
export function modelOptions(row: HarnessRow): { value: string; label: string }[] {
  const names = row.default_model && !row.models.includes(row.default_model) ? [row.default_model, ...row.models] : row.models;
  return [{ value: "", label: "The harness's own default" }, ...names.map((name) => ({ value: name, label: name }))];
}

/** The model can be changed when there is a choice: a list the harness gave, or a stored default to give back to it,
 * whether or not the harness is found or answered `chat models`. */
export function canChooseModel(row: HarnessRow): boolean {
  return row.models.length > 0 || Boolean(row.default_model);
}

// ------------------------------------------------------------------------------------------------ address

export type SettingsTab = "general" | "theme" | "language" | "harnesses" | "examples";

export const TABS: { id: SettingsTab; label: string }[] = [
  { id: "general", label: "General" },
  { id: "theme", label: "Theme" },
  { id: "language", label: "Language" },
  { id: "harnesses", label: "Harnesses" },
  { id: "examples", label: "Examples" },
];

/** What the address keeps: the tab that is open and the harness that is open in it. */
export interface SettingsAddress {
  tab: SettingsTab;
  harness: string | null;
}

export const NO_ADDRESS: SettingsAddress = { tab: "general", harness: null };

export function isTab(value: string | null): value is SettingsTab {
  return TABS.some((tab) => tab.id === value);
}

/** `/settings?tab=theme`; a harness named without a tab opens the Harnesses tab. */
export function readSettingsAddress(query: URLSearchParams): SettingsAddress {
  const tab = query.get("tab");
  const harness = query.get("harness") || null;
  return { tab: isTab(tab) ? tab : harness ? "harnesses" : "general", harness };
}

export function writeSettingsAddress(address: SettingsAddress): string {
  const query = new URLSearchParams();
  if (address.tab !== "general") {
    query.set("tab", address.tab);
  }
  if (address.harness) {
    query.set("harness", address.harness);
  }
  const text = query.toString();
  return text ? `/settings?${text}` : "/settings";
}

/** The Data tab is gone: the data cache settings are the Storage panel of the datasets page. Its old address lands
 * there; any other address stays. */
export function movedAddress(query: URLSearchParams): string | null {
  return query.get("tab") === "data" || query.get("section") === "data" ? "/research/datasets?panel=storage" : null;
}

// ------------------------------------------------------------------------------------------------ reducer

export type Dialog = "install";

export interface SettingsUi {
  update: UpdateFlow;
  dialog: Dialog | null;
  /** What was copied last: "harness:<name>:set" or "harness:<name>:login". */
  copied: string | null;
  /** The harnesses with a change in flight: one change at a time per harness. */
  busy: readonly string[];
  /** What failed and why, by place: "harness:<name>". Shown where the person pressed. */
  problems: Readonly<Record<string, string>>;
}

export const initialSettingsUi: SettingsUi = { update: { step: "idle" }, dialog: null, copied: null, busy: [], problems: {} };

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
  | { type: "copied"; id: string }
  | { type: "change"; key: string }
  | { type: "changed"; key: string }
  | { type: "change-failed"; key: string; message: string }
  | { type: "dismiss"; key: string };

function without(record: Readonly<Record<string, string>>, key: string): Record<string, string> {
  return Object.fromEntries(Object.entries(record).filter(([name]) => name !== key));
}

export const harnessKey = (name: string) => `harness:${name}`;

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
    case "copied":
      return { ...ui, copied: action.id };
    case "change":
      return ui.busy.includes(action.key) ? ui : { ...ui, busy: [...ui.busy, action.key], problems: without(ui.problems, action.key) };
    case "changed":
      return { ...ui, busy: ui.busy.filter((key) => key !== action.key) };
    case "change-failed":
      return { ...ui, busy: ui.busy.filter((key) => key !== action.key), problems: { ...ui.problems, [action.key]: action.message } };
    case "dismiss":
      return { ...ui, problems: without(ui.problems, action.key) };
  }
}
