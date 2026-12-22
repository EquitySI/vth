import type { IsoTime } from "./common";

// The data of the Settings screen (S-31, Spec 16 section 18.28, all platforms): the display choices of this
// device (theme, language), the PC's version and its update (`update check`, the streamed `update install`),
// on the phone the pairing data (Spec 30 section 6.10.10), and on the PC the harness configuration
// (`chat harnesses`, Spec 29 section 3 and Spec 16 row 27). The data section of the PC (the data cache and the
// SQL limits, Spec 16 section 18.35) is read and changed by its own calls.
//
// The theme is a choice of this device, kept by the app in its own storage (`src/app/theme.ts`), so it has no
// call here: the screen shows `theme` and says `onTheme`. Mock addresses are written without their scheme.

export type ThemePref = "auto" | "light" | "dark";
export type Locale = "en" | "vi";

/** `["version"]`: what this vth is. */
export interface VersionInfo {
  version: string;
  engine: string;
  python: string;
}

/** How this vth was installed: only a wheel installation is changed by `update install` (Spec 28). `desktop_app` is
 * the web app's addition for the desktop app: its check and its install are the app's own updater (Spec 16 section
 * 18.28, `appCheckUpdate` and `appInstallUpdate`), not the PC's commands. */
export type InstallMode = "pip_wheel" | "editable_git" | "frozen_sidecar" | "desktop_app";

/** `update check` (vt.update.check.v1). */
export interface UpdateInfo {
  current_version: string;
  /** Null when no release is published. */
  latest_version: string | null;
  update_available: boolean;
  install_mode: InstallMode;
  published_at: IsoTime | null;
  /** The release notes: plain text, may be long. */
  notes: string;
}

/** What the PC says about an install that is running or ran: the state survives a reload of the page. */
export interface InstallState {
  state: "idle" | "running" | "done" | "failed";
  message: string | null;
}

/** The address class the phone shows next to the server (Spec 30 section 5.2). */
export type AddressBadge = "loopback" | "vpn" | "lan" | "name" | "public" | "encrypted_not_pinned";

/** The phone's own pairing data. Null on the PC. */
export interface PairedDevice {
  id: string;
  name: string;
  scope: "mobile";
  paired_at: IsoTime;
  server_name: string;
  host: string;
  port: number;
  badge: AddressBadge;
  // GAP: Spec 30 section 6.10.10 lists the app version and Spec 16 section 18.28 has no field for it.
  app_version: string;
}

/** The newest turn of a harness (Spec 29 section 4.1). `message` is wording vth wrote, never CLI text. */
export interface HarnessTurn {
  ok: boolean;
  at: IsoTime;
  code: string | null;
  message: string | null;
}

/** One row of `chat harnesses` (vt.chat.harnesses.v1), the part Settings shows (Spec 29 sections 3 and 4). */
export interface HarnessRow {
  /** The driver: claude, codex, agy, omp, opencode, grok, qwen, devin. */
  name: string;
  detected: boolean;
  /** The program vth runs. Read-only here: only a person's own terminal sets it (Spec 29 section 3 rule 5). */
  path: string | null;
  version: string | null;
  enabled: boolean;
  default_model: string | null;
  /** Words added to the harness's command line. Read-only here, like `path`. */
  extra_args: string[];
  /** The command a person runs on the PC to sign in; shown and copied, never run by vth. */
  login_hint: string | null;
  last_turn: HarnessTurn | null;
  // GAP: the models are their own command (`chat models <harness>`, vt.chat.models.v1). One call per row
  // would be a request per harness, so the design reads them with the row.
  models: string[];
}

/** What a person may change on a harness from the web or the desktop: `--model` and `--enable/--disable`. */
export interface HarnessChange {
  enabled?: boolean | undefined;
  default_model?: string | undefined;
}

/** A line of the streamed `update install --ndjson`. */
export interface InstallEvent {
  // GAP: Spec 16 section 18.28 gives only `state` and `message`. The design assumes the stream also carries a
  // percent (0 to 100, or null when the step has no length), so the screen can draw a bar.
  percent: number | null;
  message: string;
}

/** The end of an install that worked. */
export interface InstallResult {
  version: string;
  /** The desktop app installed its own update: the app is restarted, not `vth` (web addition). */
  restart_app?: boolean | undefined;
  // GAP: the specs do not say whether the running vth keeps the old version until it is restarted. The design
  // assumes it does and says "Restart vth to run it".
  message: string;
}

/** The desktop app's own update (`app_check_update` in web/src/api/desktop.ts). Null in a browser and on the phone. */
export interface AppUpdate {
  version: string;
  latest_version: string | null;
  update_available: boolean;
}

// The data section (S-38, PC only: Spec 16 section 18.35): the data cache and the limits of the SQL box
// (Spec 27 sections 12.7 and 13.3). 1 MB is 1,000,000 bytes. No `data cache` command is in the phone's
// allow-list, so the tablet and the phone show none of it.

/** Where a value comes from: the environment wins over the file, the file over the default. */
export type SettingFrom = "env" | "file" | "default";

/** One panel a process holds. */
export interface CacheEntry {
  /** The dataset id. */
  dataset: string;
  fingerprint: string;
  /** How many symbols it holds. */
  symbols: number;
  rows: number;
  bytes: number;
  /** The period it holds, UTC. */
  first: IsoTime;
  last: IsoTime;
  hits: number;
  /** Shown only: the order of eviction is a counter. */
  last_used: IsoTime;
}

export interface CacheProcess {
  pid: number;
  kind: "server" | "worker" | "cli" | "paper";
  /** The process that ran this command. */
  answering: boolean;
  started: IsoTime;
  updated: IsoTime;
  budget_bytes: number;
  used_bytes: number;
  hits: number;
  misses: number;
  evictions: number;
  too_large: number;
  load_ms: number;
  /** The most recently used first. */
  entries: CacheEntry[];
}

/** `data cache status` (vt.data.cache.status.v1). */
export interface DataCacheStatus {
  budget_bytes: number;
  budget_from: SettingFrom;
  /** The machine's memory as the operating system reports it, else null. */
  machine_bytes: number | null;
  /** The sum over the processes. */
  total_bytes: number;
  /** The answering process first, then the others by pid. */
  processes: CacheProcess[];
}

/** The three values `data cache set` writes (data/settings.json). */
export interface DataSettings {
  cache_budget_mb: number;
  sql_memory_mb: number;
  sql_timeout_s: number;
}

export type DataSettingKey = keyof DataSettings;

/** The ranges and the options of `data cache set` (Spec 27 section 12.7). */
export const DATA_SETTINGS: Record<DataSettingKey, { option: string; env: string; min: number; max: number; fallback: number }> = {
  cache_budget_mb: { option: "--budget-mb", env: "VT_DATA_CACHE_MB", min: 0, max: 65_536, fallback: 500 },
  sql_memory_mb: { option: "--sql-memory-mb", env: "VT_SQL_MEMORY_MB", min: 64, max: 4096, fallback: 256 },
  sql_timeout_s: { option: "--sql-timeout-s", env: "VT_SQL_TIMEOUT_S", min: 1, max: 300, fallback: 10 },
};

export interface DataSettingsView {
  status: DataCacheStatus;
  settings: DataSettings;
  /** `config show`: where each value comes from. */
  from: Record<DataSettingKey, SettingFrom>;
  saving: boolean;
}

export interface SettingsView {
  theme: ThemePref;
  locale: Locale;
  version: VersionInfo;
  /** The last `update check`. Null: not checked on this load. */
  update: UpdateInfo | null;
  install: InstallState;
  /** The phone's pairing data (the app only). */
  device: PairedDevice | null;
  /** Every harness (the PC only: Spec 16 row 27). Null on the tablet and the phone, which never load it. */
  harnesses: HarnessRow[] | null;
  // GAP: Spec 16 section 18.28 says "on desktop also the app's own update status" and gives no shape. This is
  // the status only; installing the app's update and restarting it (`app_install_update`, `app_restart`) is not
  // designed here.
  app: AppUpdate | null;
}

export interface SettingsApi {
  /** The page's data: `["version"]`, the locale, the install state, and on the PC the harnesses. */
  settings(signal?: AbortSignal): Promise<SettingsView>;
  /** Keep the language of this device. */
  setLocale(locale: Locale, signal?: AbortSignal): Promise<Locale>;
  /** `update check --force`: asks for the newest published release. */
  checkUpdate(signal?: AbortSignal): Promise<UpdateInfo>;
  /** `update install --force --ndjson`: calls `onEvent` for each step and resolves when the install ends. A
   * refusal or a failed step rejects with the message of the PC. */
  installUpdate(onEvent: (event: InstallEvent) => void, signal?: AbortSignal): Promise<InstallResult>;
  /** `chat harnesses set <name> --model M` or `--enable` / `--disable`. */
  setHarness(name: string, change: HarnessChange, signal?: AbortSignal): Promise<HarnessRow>;
  /** The data section, PC only: `data cache status` and `config show`. Read again every 10 s while open. */
  dataSettings(signal?: AbortSignal): Promise<DataSettingsView>;
  /** `data cache set`: a lower budget evicts at once. A value out of range is refused with `CONFIG_ERROR`,
   * the problem's field being the option. */
  setDataSettings(change: Partial<DataSettings>, signal?: AbortSignal): Promise<DataSettingsView>;
  /** `data cache clear`: the whole cache of the process that answers. */
  clearDataCache(signal?: AbortSignal): Promise<DataSettingsView>;
  /** `POST /api/v1/remote/unpair`: the phone forgets this PC. */
  unpair(signal?: AbortSignal): Promise<void>;
}

// The Examples tab and the first-run welcome: the example fund of `vth examples list|status|setup|undo` (Spec 18
// sections 8.6 to 8.9). A credential is never here: an account's field says only whether it is set, and the constant
// mask the server sends with it is dropped by the client.

export type ExampleItemState = "waiting" | "done" | "skipped" | "needs_secret" | "needs_otp" | "not_available" | "failed";

export type ExampleItemKind = "department" | "agent" | "schedule" | "strategy" | "alpha" | "dataset" | "run" | "account" | "guide";

export interface ExampleError {
  code: string;
  message: string;
}

export interface ExampleItem {
  kind: ExampleItemKind;
  /** The manifest's id: "demo-cio", "binance-sandbox:demo", "backtest-demo_trend". */
  id: string;
  name: string;
  state: ExampleItemState;
  /** Why it was skipped, waits or is not available. */
  reason: string | null;
  error: ExampleError | null;
  /** The setup step (1 to 15) that makes it. */
  step: number;
  /** An undo would remove it: the setup made it and nobody changed it since. */
  owned: boolean;
  /** The id of the run a `run` item made, for its link. */
  ref: string | null;
}

export type ExampleStepState = "waiting" | "running" | "done" | "skipped" | "needs_secret" | "failed";

export interface ExampleStep {
  /** 1 to 15. */
  index: number;
  label: string;
  state: ExampleStepState;
  reason: string | null;
  error: ExampleError | null;
}

export type ExamplePhase = "not_set_up" | "running" | "set_up" | "partial" | "undoing" | "undone";

/** `fund` of `examples status`; a setup and an undo answer the same object. */
export interface ExampleStatus {
  phase: ExamplePhase;
  /** The job that runs or ran last; its id is the same after a reload. */
  job: { id: string; kind: "setup" | "undo"; started_at: IsoTime } | null;
  /** Always the 15 of the last job, or of a setup before the first one. */
  steps: ExampleStep[];
  items: ExampleItem[];
  total: number;
  /** Another examples command (`examples generate`) holds the home. */
  busy: boolean;
  finished_at: IsoTime | null;
}

export interface ExampleAccount {
  key: string;
  venue: string;
  kind: "fake" | "sandbox";
  /** The credentials it reads from this PC: whether each is set, never a value. */
  fields: { name: string; label: string; set: boolean }[];
  needs_otp: boolean;
  /** What the person types at the terminal, which asks for the secrets. */
  command: string | null;
}

/** `examples list`: what the example holds. */
export interface ExampleFund {
  steps: string[];
  undo_steps: string[];
  departments: { id: string; name: string; head: string | null }[];
  agents: { id: string; name: string; department: string; template: string | null; available: boolean; reason: string | null }[];
  schedules: { id: string; name: string; agent: string; cron: string; paused: boolean }[];
  strategy: { name: string; alphas: string[] };
  alphas: string[];
  datasets: string[];
  runs: string[];
  accounts: ExampleAccount[];
  guide: string;
}

/** One `vt.examples.fund_step.v1` line: the step as it is now and the items it changed. */
export interface ExampleEvent {
  job_id: string;
  step: ExampleStep;
  items: ExampleItem[];
}

export interface ExampleFundApi {
  status(): Promise<ExampleStatus>;
  list(): Promise<ExampleFund>;
  /** Streams its steps to `onEvent` and answers how the fund is at the end. Leaving the page does not stop it. */
  setup(onEvent: (event: ExampleEvent) => void): Promise<ExampleStatus>;
  undo(onEvent: (event: ExampleEvent) => void): Promise<ExampleStatus>;
}
