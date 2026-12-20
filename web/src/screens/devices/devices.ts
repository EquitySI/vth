import type { IsoTime } from "../../design/contract/common";
import type { DevicesData, PairCodeResult, PairKind, RemoteDevice, RemoteScope, RemoteStatus } from "../../design/contract/devices";
import type { ViewedFrom } from "../../design/contract/workers";
import type { IconName } from "../../design/primitives";
import { formatDate } from "../shared/format";

// What the Devices screen does with its data (Spec 30 section 12.7), as pure functions: the screen's
// data from the two reads, a new code, a poll of the device list, a revoke and a rename; and the small
// reducer of what is open (a question, a copied link, a call that runs).

/** While a code is shown the device list is read this often, so a new phone appears at once. */
export const POLL_MS = 2000;
/** A device not seen for this long is revoked by the server (Spec 30 section 12.6). */
export const IDLE_LIMIT_DAYS = 90;
/** From this many days before that, the row says it will be revoked. */
export const IDLE_WARN_DAYS = 14;
export const NAME_MAX = 64;

type Code = NonNullable<DevicesData["code"]>;

const DAY_MS = 24 * 60 * 60 * 1000;

export function serverOf(status: RemoteStatus): DevicesData["server"] {
  return {
    running: status.running,
    name: status.server?.name ?? null,
    url: status.server?.url ?? null,
    network: status.server?.network ?? null,
    fp: status.server?.fp ?? null,
  };
}

export function dataOf(status: RemoteStatus, devices: readonly RemoteDevice[], viewed?: ViewedFrom): DevicesData {
  const data: DevicesData = { server: serverOf(status), code: null, devices: [...devices], just_paired: null };
  return viewed ? { ...data, viewed } : data;
}

/** A remote (a laptop, the desktop app) sees the list and never changes it: pairing and revoking are only at the main's
 * own console. */
export function readOnly(data: Pick<DevicesData, "viewed">): boolean {
  return data.viewed?.from === "remote";
}

export const ONLY_AT_MAIN = "Only at the main's own console.";

/** Nothing to list: remote mode is off, or no phone has ever paired. */
export function isEmptyData(data: DevicesData): boolean {
  return !data.server.running || data.devices.length === 0;
}

export function codeOf(result: PairCodeResult, now: Date): Code {
  return {
    code: result.code,
    link: result.link,
    app_link: result.app_link,
    expires: result.expires,
    seconds_left: Math.max(0, Math.ceil((new Date(result.expires).getTime() - now.getTime()) / 1000)),
    ttl_seconds: result.ttl_seconds,
    replaced: result.replaced,
    kind: result.kind ?? "phone",
  };
}

/** The highest life of a code the server accepts (Spec 30: 60 to 900 s). */
export const CODE_TTL_MAX = 900;
/** The last minute of a code is drawn as a warning. */
export const LAST_SECONDS = 60;

export type CodePhase = "waiting" | "last-minute" | "expired";

/** Where a shown code is in its life. */
export function codePhase(code: Pick<Code, "expires">, now: Date): CodePhase {
  const left = secondsLeft(code, now);
  return left === 0 ? "expired" : left <= LAST_SECONDS ? "last-minute" : "waiting";
}

/** Whole seconds until the pairing takes a code again, or 0 when it is not locked. */
export function lockLeft(until: IsoTime | null, now: Date): number {
  return until === null ? 0 : Math.max(0, Math.ceil((new Date(until).getTime() - now.getTime()) / 1000));
}

// ---- kinds, platforms and scopes ----

export const PAIR_KINDS: readonly PairKind[] = ["laptop", "phone", "desktop"];

export interface KindWords {
  /** "Laptop", "Phone", "Desktop app". */
  label: string;
  /** The word in a sentence: "laptop". */
  noun: string;
  icon: IconName;
  scope: RemoteScope;
  /** How it pairs, one line under the choice. */
  how: string;
}

export const KIND_WORDS: Readonly<Record<PairKind, KindWords>> = {
  laptop: {
    label: "Laptop",
    noun: "laptop",
    icon: "monitor",
    scope: "operator",
    how: "Opens this main's web address in its browser and types the code there.",
  },
  phone: {
    label: "Phone",
    noun: "phone",
    icon: "phone",
    scope: "mobile",
    how: "Opens the link or the app, then types the code.",
  },
  desktop: {
    label: "Desktop app",
    noun: "desktop app",
    icon: "monitor",
    scope: "operator",
    how: "The desktop app on another PC becomes a remote of this main: type the address and the code in it.",
  },
};

export interface PlatformWords {
  label: string;
  icon: IconName;
}

export const PLATFORM_WORDS: Readonly<Record<RemoteDevice["platform"], PlatformWords>> = {
  ios: { label: "iOS", icon: "phone" },
  android: { label: "Android", icon: "phone" },
  laptop: { label: "Laptop", icon: "monitor" },
  desktop: { label: "Desktop app", icon: "monitor" },
};

/** The scope of a row: a store from before DIST-02 writes none, and every device there is a phone. */
export function scopeOf(device: Pick<RemoteDevice, "scope" | "platform">): RemoteScope {
  return device.scope ?? (device.platform === "laptop" || device.platform === "desktop" ? "operator" : "mobile");
}

export interface ScopeWords {
  /** One short line: what it is for. */
  summary: string;
  may: readonly string[];
  never: readonly string[];
}

/** What each scope may do: `operator` by the plan's decision 7 and the CEO's answer 3, `mobile` by Spec 30's MOBILE and
 * REFUSED lists. */
export const SCOPE_WORDS: Readonly<Record<RemoteScope, ScopeWords>> = {
  operator: {
    summary: "Research and paper; never live, keys or devices",
    may: [
      "Run backtests and optimizations",
      "Download data that needs no broker login",
      "Start and stop paper trading",
      "Make and change schedules",
      "Halt an account (connectors halt)",
    ],
    never: ["Run live trading", "See or change accounts and keys", "Pair, revoke or manage devices and workers"],
  },
  mobile: {
    summary: "Watch and halt; starts nothing",
    may: ["Watch runs, paper trading and alerts", "Halt an account (connectors halt)"],
    never: ["Backtest, optimize or download data", "Start paper or run live", "Plugins, devices or workers"],
  },
};

/** Whole days until a device that stays idle from now on is revoked; null for a revoked one. */
export function idleExpiresIn(device: RemoteDevice, now: Date): number | null {
  if (device.revoked || !device.idle_expires) {
    return null;
  }
  return Math.max(0, Math.ceil((new Date(device.idle_expires).getTime() - now.getTime()) / DAY_MS));
}

/** The rows in use, the most recently seen first. */
export function activeDevices(data: DevicesData): RemoteDevice[] {
  return data.devices
    .filter((device) => !device.revoked)
    .sort((a, b) => new Date(b.last_seen).getTime() - new Date(a.last_seen).getTime());
}

/** The revoked rows, the most recently revoked first. */
export function revokedDevices(data: DevicesData): RemoteDevice[] {
  return data.devices
    .filter((device) => device.revoked)
    .sort((a, b) => new Date(b.revoked_at ?? b.last_seen).getTime() - new Date(a.revoked_at ?? a.last_seen).getTime());
}

export function secondsLeft(code: Pick<Code, "expires">, now: Date): number {
  return Math.max(0, Math.ceil((new Date(code.expires).getTime() - now.getTime()) / 1000));
}

export function codeExpired(code: Pick<Code, "expires">, now: Date): boolean {
  return secondsLeft(code, now) === 0;
}

export function withCode(data: DevicesData, code: Code): DevicesData {
  return { ...data, code, just_paired: null };
}

/** The ids in `next` that `previous` does not have. */
export function newDeviceIds(previous: readonly RemoteDevice[], next: readonly RemoteDevice[]): string[] {
  const known = new Set(previous.map((device) => device.id));
  return next.filter((device) => !known.has(device.id)).map((device) => device.id);
}

/** The device list was read again. A phone that is new while a code is shown has used the code: the code
 * is gone and the screen says who paired. */
export function polled(data: DevicesData, devices: readonly RemoteDevice[]): DevicesData {
  const added = newDeviceIds(data.devices, devices);
  const paired = data.code ? devices.find((device) => added.includes(device.id) && !device.revoked) : undefined;
  if (!paired) {
    return { ...data, devices: [...devices] };
  }
  return {
    ...data,
    devices: [...devices],
    code: null,
    just_paired: { id: paired.id, name: paired.name, last_ip: paired.last_ip },
  };
}

export function withRevoked(data: DevicesData, id: string, at: IsoTime): DevicesData {
  return {
    ...data,
    devices: data.devices.map((device) =>
      device.id === id ? { ...device, revoked: true, revoked_at: at, idle_expires: null } : device,
    ),
    just_paired: data.just_paired?.id === id ? null : data.just_paired,
  };
}

export function withRenamed(data: DevicesData, device: RemoteDevice): DevicesData {
  return {
    ...data,
    devices: data.devices.map((candidate) => (candidate.id === device.id ? device : candidate)),
    just_paired: data.just_paired?.id === device.id ? { ...data.just_paired, name: device.name } : data.just_paired,
  };
}

export function counts(data: DevicesData): { active: number; revoked: number } {
  const revoked = data.devices.filter((device) => device.revoked).length;
  return { active: data.devices.length - revoked, revoked };
}

/** What a revoked device is told when it dials in again with its old token (the server's words). */
export function refusedLine(device: Pick<RemoteDevice, "revoked_at">): string {
  return `This device was revoked on ${formatDate(device.revoked_at)}. Pair it again with a new code.`;
}

/** Whole days since the device last asked the server for anything. */
export function idleDays(device: RemoteDevice, now: Date): number {
  return Math.max(0, Math.floor((now.getTime() - new Date(device.last_seen).getTime()) / DAY_MS));
}

/** Whole days until the server revokes an idle device, or null when it is not near (or already revoked). */
export function idleDaysLeft(device: RemoteDevice, now: Date): number | null {
  if (device.revoked || !device.idle_expires) {
    return null;
  }
  const left = Math.ceil((new Date(device.idle_expires).getTime() - now.getTime()) / DAY_MS);
  return left <= IDLE_WARN_DAYS ? Math.max(0, left) : null;
}

function hasControlCharacter(text: string): boolean {
  return [...text].some((char) => {
    const code = char.codePointAt(0) ?? 32;
    return code < 32 || (code >= 127 && code < 160);
  });
}

/** The rule of Spec 30 section 3.4: 1 to 64 characters after trimming, no control character. */
export function nameProblem(name: string): string | null {
  const trimmed = name.trim();
  if (trimmed.length === 0) {
    return "Type a name for this device, so you know it in the list.";
  }
  if ([...trimmed].length > NAME_MAX) {
    return `Use at most ${NAME_MAX} characters; this name has ${[...trimmed].length}.`;
  }
  if (hasControlCharacter(trimmed)) {
    return "Remove the control characters from this name.";
  }
  return null;
}

// ---- what is open ----

export type Dialog =
  | { kind: "revoke"; id: string }
  | { kind: "rename"; id: string; name: string; problem: string | null }
  | { kind: "detail"; id: string };

export interface DevicesUi {
  dialog: Dialog | null;
  /** The link was copied just now. */
  copied: boolean;
  /** A call runs: the button that started it waits. */
  busy: "code" | "revoke" | "rename" | null;
  /** Devices that appeared while the screen was open: marked Just paired. */
  fresh: string[];
  /** A control failed: what happened, shown above the table. */
  problem: string | null;
  /** Pair a new device was pressed: the kind is chosen before a code is made. */
  choosing: boolean;
  /** The kind chosen, and the kind of the code shown. */
  kind: PairKind;
  /** The pairing is locked until this time (too many tries): no code is made before it. */
  locked_until: IsoTime | null;
}

export type DevicesAction =
  | { type: "ask-revoke"; id: string }
  | { type: "ask-rename"; id: string; name: string }
  | { type: "edit-name"; name: string }
  | { type: "close" }
  | { type: "busy"; what: NonNullable<DevicesUi["busy"]> }
  | { type: "done" }
  | { type: "failed"; message: string }
  | { type: "copied" }
  | { type: "code-started" }
  | { type: "fresh"; ids: string[] }
  | { type: "ask-detail"; id: string }
  | { type: "choose" }
  | { type: "choose-kind"; kind: PairKind }
  | { type: "choose-cancel" }
  | { type: "limited"; until: IsoTime };

export function initialUi(fresh: string[] = []): DevicesUi {
  return { dialog: null, copied: false, busy: null, fresh, problem: null, choosing: false, kind: "laptop", locked_until: null };
}

export function devicesUi(ui: DevicesUi, action: DevicesAction): DevicesUi {
  switch (action.type) {
    case "ask-revoke":
      return { ...ui, dialog: { kind: "revoke", id: action.id }, problem: null };
    case "ask-rename":
      return { ...ui, dialog: { kind: "rename", id: action.id, name: action.name, problem: null }, problem: null };
    case "edit-name":
      return ui.dialog?.kind === "rename" ? { ...ui, dialog: { ...ui.dialog, name: action.name, problem: null } } : ui;
    case "close":
      return { ...ui, dialog: null };
    case "busy":
      return { ...ui, busy: action.what, problem: null };
    case "done":
      return { ...ui, busy: null, dialog: null };
    case "failed":
      // A rename that fails keeps its question open, with the reason under the field.
      if (ui.dialog?.kind === "rename") {
        return { ...ui, busy: null, dialog: { ...ui.dialog, problem: action.message } };
      }
      return { ...ui, busy: null, dialog: null, problem: action.message };
    case "copied":
      return { ...ui, copied: true };
    case "code-started":
      return { ...ui, copied: false, busy: null, choosing: false, locked_until: null };
    case "ask-detail":
      return { ...ui, dialog: { kind: "detail", id: action.id }, problem: null };
    case "choose":
      return { ...ui, choosing: true, problem: null };
    case "choose-kind":
      return { ...ui, kind: action.kind };
    case "choose-cancel":
      return { ...ui, choosing: false };
    case "limited":
      return { ...ui, busy: null, locked_until: action.until };
    case "fresh":
      return { ...ui, fresh: [...new Set([...ui.fresh, ...action.ids])] };
  }
}

/** The kind of pairing a platform came from. */
export function kindOfPlatform(platform: RemoteDevice["platform"]): PairKind {
  return platform === "laptop" ? "laptop" : platform === "desktop" ? "desktop" : "phone";
}
