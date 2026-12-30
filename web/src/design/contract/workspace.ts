import type { Severity } from "./alerts";
import type { IsoTime } from "./common";
import type { LiveAccount } from "./overview";
import type { ScheduleStatus } from "./schedules";

// The data of the workspace shell (Spec 16 section 18.1): the top bar, the sidebar's bots, the jobs
// list (18.25) and the Bot Dock (Spec 39 section 9.4). Field names and types are the schemas'.

export interface ShellView {
  server: { ok: boolean; version: string | null };
  /** `server.name` of `remote status`; null while the remote server is off, and then no name is shown. */
  server_name: string | null;
  jobs: { running: number; queued: number };
  paper: { state: "none" | "running" | "paused" | "stopped"; session_id: string | null };
  /** Counts of accounts by status. */
  live: { live: number; halted: number; needs_auth: number };
  /** Key, environment and status of each row of `connectors accounts`: the top bar halts a trading account from it. */
  accounts: LiveAccount[];
  remote: { running: boolean; devices_active: number; pending_codes: number };
  /** Spec 16 section 18.1: `alerts list --limit 0` (the top bar's bell and the app's badge). */
  alerts: { unread: number; worst: Severity | null; newest: string | null };
  update: { current: string; latest: string | null; available: boolean } | null;
  locale: "en" | "vi";
  theme: "auto" | "light" | "dark";
}

/** Which of the shell's sources failed, by key: its item says it is unknown and gives the reason. */
export type ShellFailures = Partial<Record<"server" | "jobs" | "paper" | "live" | "remote" | "alerts" | "update", string>>;

/** A chat of a bot in the sidebar: a row of `chat sessions list`. */
export interface SidebarChat {
  id: string;
  title: string;
  home: boolean;
  updated_at: IsoTime;
}

/** A schedule of a bot in the sidebar: a row of `bots schedules list`. */
export interface SidebarSchedule {
  id: string;
  name: string;
  status: ScheduleStatus;
  next_run_at: IsoTime | null;
}

/** A bot of the sidebar with what hangs under it (Spec 16 section 18.1). */
export interface SidebarBot {
  id: string;
  name: string;
  /** What the agent is for, in a line (`description` of `bots list`): the muted second line of its row. */
  description: string;
  enabled: boolean;
  /** The Home chat first, then the newest. */
  chats: SidebarChat[];
  schedules: SidebarSchedule[];
  /** This window streams a turn of this bot (Spec 39 section 9.4). No command says it: the client sets it. */
  busy: boolean;
  /** A turn of the agent runs on the PC (`replying` of `bots list`). */
  replying?: boolean | undefined;
  /** Its schedules are all paused (`paused` of `bots list`); worked out from the schedules when left out. */
  paused?: boolean | undefined;
  /** The time of its newest answer in the chat (`last_spoke_at` of `bots list`). */
  last_spoke_at?: string | null | undefined;
  /** Its mark (`avatar` of `bots list`): the style, the tint and the digest of its own picture when it has one. */
  avatar?: { style: number; tint: number | null; picture: { sha256: string } | null } | null | undefined;
  /** Its picture as a data address once it was read; until then, and when it cannot be read, the mark is drawn. */
  picture?: string | undefined;
}

/** `localStorage` "vt-workspace", version 3: ids only, never data (Spec 16 sections 14.7 and 18.1). */
export interface WorkspaceSession {
  version: 3;
  /** The palette's last entries, by id, newest first, at most 10. */
  recent: string[];
}

export interface JobRow {
  id: string;
  kind: string;
  label: string;
  state: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  /** 0 to 100. */
  progress: number;
  started: IsoTime;
  finished: IsoTime | null;
  error: { kind: string; message: string } | null;
  /** The address the result opens, such as /runs/r_67341871. */
  link: string | null;
}

export interface BotRow {
  id: string;
  name: string;
  enabled: boolean;
  harness: string | null;
  /** A turn runs: a dot beside the bot. */
  busy: boolean;
}

export interface DockMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  created_at: IsoTime;
  harness: string | null;
  context: {
    url: string;
    kind: string;
    summary: string[];
    bytes: number;
    truncated: boolean;
    redacted: number;
    sent_to: string | null;
  } | null;
}

export interface DockView {
  bot: { id: string; name: string; enabled: boolean; harness: string | null };
  sessions: { id: string; title: string; home: boolean; home_until: IsoTime | null; updated_at: IsoTime; message_count: number }[];
  active_session: string | null;
  messages: DockMessage[];
  turn: { state: "streaming" | "done" | "failed" | "cancelled"; text: string; error: string | null } | null;
  context_line: { on: boolean; url: string | null; sent_to: string | null };
  harness_ready: boolean;
}

/** What the shell asks the server at load: the top bar's sources and which of them failed. */
export interface ShellAnswer {
  shell: ShellView;
  failures: ShellFailures;
}

export interface ShellApi {
  shell(signal?: AbortSignal): Promise<ShellAnswer>;
  jobs(signal?: AbortSignal): Promise<JobRow[]>;
  dock(signal?: AbortSignal): Promise<DockView>;
  /** The sidebar's tree: `bots list`, `chat sessions list` and `bots schedules list`. */
  bots(signal?: AbortSignal): Promise<SidebarBot[]>;
  /** `connectors halt KEY`: the answer is the account, halted (D-111). The shell takes the account from it; a halt
   * made elsewhere arrives with the next read of `connectors accounts` (every 30 s). */
  halt(key: string, signal?: AbortSignal): Promise<LiveAccount>;
}
