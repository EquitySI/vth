import type {
  BotChanges,
  BotProfile,
  BotSession,
  BotView,
  HarnessOption,
  ProfileFile,
  ProfileFileName,
  SaveResult,
} from "../../design/contract/bots";
import { FILE_LIMITS, utf8Length } from "./format";

// The state of a bot's page that is not data: the tab, how many rows each list shows, the memory file and the
// folder that are open, and the settings popup with what is typed in it. Pure, so the gallery builds a state with
// it and a test checks it.

/** The rows shown first, and added by each "Show more" (Spec 16 section 17.4). */
export const PAGE = 50;

/** The agent's page (UX-08j): Home, Sessions, Schedules, Skills and Settings; and its Advanced page (Overview, the profile
 * files, the memory and the files), each its own address so a link opens it. */
export type BotTab = "home" | "sessions" | "schedules" | "skills" | "settings" | "overview" | "profile" | "memory" | "files";
/** The tabs of the agent's page. */
export const MAIN_TABS = ["home", "sessions", "schedules", "skills", "settings"] as const;
export type MainTab = (typeof MAIN_TABS)[number];
/** The tabs of the Advanced page, a page of its own. */
export const ADVANCED_TABS = ["overview", "profile", "memory", "files"] as const;
export type AdvancedTab = (typeof ADVANCED_TABS)[number];
export const advancedTabOf = (tab: BotTab): AdvancedTab | null => ADVANCED_TABS.find((one) => one === tab) ?? null;
export type Listing = "sessions" | "skills" | "memory" | "files";

export const SETTINGS_TABS = ["general", "AGENTS.md", "SOUL.md", "MEMORY.md", "skills"] as const;
export type SettingsTab = (typeof SETTINGS_TABS)[number];
export const FILES: readonly ProfileFileName[] = ["AGENTS.md", "SOUL.md", "MEMORY.md"];

export interface GeneralForm {
  name: string;
  description: string;
  /** "" is the chat default. */
  harness: string;
  model: string;
  reasoning: string;
}

export interface SettingsUi {
  tab: SettingsTab;
  /** The chief's general fields are fixed. */
  father: boolean;
  general: GeneralForm;
  /** The form as it was loaded: Save sends a field only when it differs. */
  initial: GeneralForm;
  /** What each file was when it was loaded, with the digest `--if-match` takes. */
  loaded: Record<ProfileFileName, { text: string; sha256: string }>;
  /** The text typed in a file; a file that is not here is unchanged. */
  drafts: Partial<Record<ProfileFileName, string>>;
  /** Files that changed on disk since they were loaded (`BOT_CONFLICT`): a banner on their tab. */
  conflicts: ProfileFileName[];
  /** Null while `bots harnesses` loads. */
  harnesses: HarnessOption[] | null;
  sending: boolean;
  /** A refusal, word for word. */
  refusal: string | null;
  /** What the last Save wrote, in words. */
  saved: string[];
}

export interface BotDetailUi {
  tab: BotTab;
  /** The session open in the Sessions tab; null is the agent's Home. */
  session: string | null;
  limits: Record<Listing, number>;
  /** The memory file that is open; null is the first. */
  memoryFile: string | null;
  /** The folder of the files tab: "" is the bot's files/ folder. */
  folder: string;
  settings: SettingsUi | null;
}

export const initialBotDetailUi: BotDetailUi = {
  tab: "home",
  session: null,
  limits: { sessions: PAGE, skills: PAGE, memory: PAGE, files: PAGE },
  memoryFile: null,
  folder: "",
  settings: null,
};

export type SettingsAction =
  | { type: "tab"; tab: SettingsTab }
  | { type: "general"; change: Partial<GeneralForm> }
  | { type: "draft"; file: ProfileFileName; text: string }
  | { type: "harnesses"; harnesses: HarnessOption[] }
  | { type: "sending" }
  | { type: "saved"; result: SaveResult }
  | { type: "rebase"; names: readonly string[]; profile: BotProfile }
  | { type: "reloaded"; file: ProfileFileName; loaded: ProfileFile }
  | { type: "refused"; message: string };

export type BotDetailAction =
  | { type: "tab"; tab: BotTab }
  | { type: "place"; place: BotPlace }
  | { type: "more"; listing: Listing }
  | { type: "memory"; file: string }
  | { type: "folder"; path: string }
  | { type: "openSettings"; bot: BotView["bot"]; profile: BotProfile; tab?: SettingsTab }
  | { type: "closeSettings" }
  | { type: "settings"; action: SettingsAction };

export function generalOf(bot: BotView["bot"]): GeneralForm {
  return {
    name: bot.name,
    description: bot.description,
    harness: bot.harness.name ?? "",
    model: bot.harness.model ?? "",
    reasoning: bot.harness.reasoning ?? "",
  };
}

export function openSettings(bot: BotView["bot"], profile: BotProfile, tab: SettingsTab = "general"): SettingsUi {
  const general = generalOf(bot);
  const loaded = Object.fromEntries(FILES.map((file) => [file, { text: profile.files[file].text, sha256: profile.files[file].sha256 }])) as SettingsUi["loaded"];
  return { tab, father: bot.kind === "father", general, initial: general, loaded, drafts: {}, conflicts: [], harnesses: null, sending: false, refusal: null, saved: [] };
}

/** The text a file shows in the editor: what was typed, else what was loaded. */
export function textOf(settings: SettingsUi, file: ProfileFileName): string {
  return settings.drafts[file] ?? settings.loaded[file].text;
}

export function fileChanged(settings: SettingsUi, file: ProfileFileName): boolean {
  const draft = settings.drafts[file];
  return draft !== undefined && draft !== settings.loaded[file].text;
}

export function generalChanged(settings: SettingsUi): boolean {
  return !settings.father && (Object.keys(settings.general) as (keyof GeneralForm)[]).some((key) => settings.general[key] !== settings.initial[key]);
}

export interface SettingsProblem {
  tab: SettingsTab;
  message: string;
}

/** What stops Save: a name that is empty, a file over its limit in bytes. */
export function settingsProblems(settings: SettingsUi): SettingsProblem[] {
  const problems: SettingsProblem[] = [];
  if (!settings.father && settings.general.name.trim() === "") {
    problems.push({ tab: "general", message: "Give the agent a name." });
  }
  for (const file of FILES) {
    const bytes = utf8Length(textOf(settings, file));
    if (bytes > FILE_LIMITS[file]) {
      problems.push({ tab: file, message: `${file} is ${bytes.toLocaleString("en-US")} bytes; the most is ${FILE_LIMITS[file].toLocaleString("en-US")}.` });
    }
  }
  return problems;
}

/** What Save sends: only what changed, each file with the digest it was loaded with. A file in conflict waits for a click. */
export function changesOf(settings: SettingsUi): BotChanges | null {
  const changes: BotChanges = {};
  if (generalChanged(settings)) {
    const { general, initial } = settings;
    changes.general = {
      ...(general.name !== initial.name ? { name: general.name.trim() } : {}),
      ...(general.description !== initial.description ? { description: general.description } : {}),
      ...(general.harness !== initial.harness ? { harness: general.harness === "" ? null : general.harness } : {}),
      ...(general.model !== initial.model ? { model: general.model === "" ? null : general.model } : {}),
      ...(general.reasoning !== initial.reasoning ? { reasoning: general.reasoning === "" ? null : general.reasoning } : {}),
    };
  }
  const files = FILES.filter((file) => fileChanged(settings, file) && !settings.conflicts.includes(file));
  if (files.length > 0) {
    changes.files = Object.fromEntries(files.map((file) => [file, { text: textOf(settings, file), sha256: settings.loaded[file].sha256 }]));
  }
  return changes.general || changes.files ? changes : null;
}

/** Overwrite: the typed text is written without `--if-match`. */
export function overwriteChanges(settings: SettingsUi, file: ProfileFileName): BotChanges {
  return { files: { [file]: { text: textOf(settings, file), sha256: settings.loaded[file].sha256, overwrite: true } } };
}

export function canSave(settings: SettingsUi): boolean {
  return !settings.sending && changesOf(settings) !== null && settingsProblems(settings).length === 0;
}

type Drafts = Partial<Record<ProfileFileName, string>>;

/** The drafts without the given files. */
function withoutFiles(drafts: Drafts, files: readonly ProfileFileName[]): Drafts {
  return Object.fromEntries(Object.entries(drafts).filter(([name]) => !(files as readonly string[]).includes(name)));
}

export function settingsReducer(settings: SettingsUi, action: SettingsAction): SettingsUi {
  switch (action.type) {
    case "tab":
      return { ...settings, tab: action.tab };
    case "general":
      return { ...settings, general: { ...settings.general, ...action.change }, refusal: null, saved: [] };
    case "draft": {
      const others = withoutFiles(settings.drafts, [action.file]);
      return { ...settings, drafts: action.text === settings.loaded[action.file].text ? others : { ...others, [action.file]: action.text }, refusal: null, saved: [] };
    }
    case "harnesses":
      return { ...settings, harnesses: action.harnesses };
    case "sending":
      return { ...settings, sending: true, refusal: null };
    case "saved": {
      const written = action.result.saved.filter((name): name is ProfileFileName => (FILES as readonly string[]).includes(name));
      const drafts = withoutFiles(settings.drafts, written);
      const loaded = { ...settings.loaded };
      for (const file of written) {
        loaded[file] = { text: textOf(settings, file), sha256: settings.loaded[file].sha256 };
      }
      const conflicts = [...new Set([...settings.conflicts.filter((file) => !written.includes(file)), ...action.result.conflicts])];
      return {
        ...settings,
        sending: false,
        refusal: null,
        drafts,
        loaded,
        conflicts,
        initial: action.result.saved.includes("General") ? settings.general : settings.initial,
        saved: action.result.saved,
      };
    }
    case "rebase": {
      const loaded = { ...settings.loaded };
      for (const file of FILES.filter((name) => action.names.includes(name))) {
        loaded[file] = { text: action.profile.files[file].text, sha256: action.profile.files[file].sha256 };
      }
      return { ...settings, loaded };
    }
    case "reloaded": {
      return {
        ...settings,
        loaded: { ...settings.loaded, [action.file]: { text: action.loaded.text, sha256: action.loaded.sha256 } },
        drafts: withoutFiles(settings.drafts, [action.file]),
        conflicts: settings.conflicts.filter((file) => file !== action.file),
        saved: [],
      };
    }
    case "refused":
      return { ...settings, sending: false, refusal: action.message };
  }
}

export function botDetailReducer(ui: BotDetailUi, action: BotDetailAction): BotDetailUi {
  switch (action.type) {
    case "tab":
      return { ...ui, tab: action.tab, session: null };
    case "place":
      return { ...ui, ...action.place };
    case "more":
      return { ...ui, limits: { ...ui.limits, [action.listing]: ui.limits[action.listing] + PAGE } };
    case "memory":
      return { ...ui, memoryFile: action.file };
    case "folder":
      return { ...ui, folder: action.path, limits: { ...ui.limits, files: PAGE } };
    case "openSettings":
      return { ...ui, settings: openSettings(action.bot, action.profile, action.tab) };
    case "closeSettings":
      return { ...ui, settings: null };
    case "settings":
      return ui.settings ? { ...ui, settings: settingsReducer(ui.settings, action.action) } : ui;
  }
}

const BOT_TABS: readonly BotTab[] = [...MAIN_TABS, ...ADVANCED_TABS];

/** The view of an agent's page in its address: /agents/trader?tab=memory&file=notes.md. */
export type BotPlace = Pick<BotDetailUi, "tab" | "session" | "memoryFile" | "folder">;

export function botPlaceOf(query: URLSearchParams): BotPlace {
  const tab = BOT_TABS.find((one) => one === query.get("tab")) ?? "home";
  return {
    tab,
    session: tab === "sessions" ? query.get("session") : null,
    memoryFile: tab === "memory" ? query.get("file") : null,
    folder: tab === "files" ? (query.get("folder") ?? "") : "",
  };
}

export function botAddressOf(id: string, { tab, session, memoryFile, folder }: BotPlace): string {
  const query = new URLSearchParams();
  if (tab !== "home") {
    query.set("tab", tab);
  }
  if (tab === "sessions" && session) {
    query.set("session", session);
  }
  if (tab === "memory" && memoryFile) {
    query.set("file", memoryFile);
  }
  if (tab === "files" && folder) {
    query.set("folder", folder);
  }
  const text = query.toString();
  const path = `/agents/${encodeURIComponent(id)}`;
  return text ? `${path}?${text}` : path;
}

/** The folders above `path`, from the files/ folder down: [["files", ""], ["reports", "reports"], ["weekly", "reports/weekly"]]. */
export function crumbsOf(path: string): { name: string; path: string }[] {
  const parts = path.split("/").filter(Boolean);
  return [{ name: "files", path: "" }, ...parts.map((name, at) => ({ name, path: parts.slice(0, at + 1).join("/") }))];
}

/** The sessions the page shows, Home first (it is always kept), then the newest. */
export function sessionsOf(sessions: readonly BotSession[]): BotSession[] {
  return [...sessions].sort((a, b) => Number(b.home) - Number(a.home) || Date.parse(b.updated_at) - Date.parse(a.updated_at));
}

/** A bot just made from a template: nothing to show yet but the Home chat it will get. */
export function isNewBot(view: BotView): boolean {
  return view.sessions.length === 0 && view.stats.skills === 0 && view.stats.files === 0 && view.stats.memory_files <= 1;
}
