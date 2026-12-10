import { DATA_SETTINGS, type CacheEntry, type CacheProcess, type DataSettingKey, type DataSettingsView } from "../../design/contract/settings";
import { formatCount, plural } from "../shared/format";

// The rules and the words of the data section (Spec 16 section 18.35), all pure: how a process and a period
// read, what a person is typing, and what the section is doing.

export const BYTES_PER_MB = 1_000_000;
export const ENTRIES_PAGE = 10;

/** Whole megabytes, as the section writes them: 388718400 is "389 MB". */
export function wholeMb(bytes: number): string {
  return `${formatCount(Math.round(bytes / BYTES_PER_MB))} MB`;
}

export function headline(view: DataSettingsView): string {
  return `Data in memory: ${wholeMb(view.status.total_bytes)} of ${wholeMb(view.status.budget_bytes)} per process`;
}

export function processName(item: Pick<CacheProcess, "kind" | "pid">): string {
  switch (item.kind) {
    case "server":
      return "Server";
    case "worker":
      return `App, pid ${item.pid}`;
    case "cli":
      return `Terminal, pid ${item.pid}`;
    case "paper":
      return `Paper session, pid ${item.pid}`;
  }
}

/** "Server 243 MB", "Terminal, pid 43170: 146 MB". */
export function processLine(item: CacheProcess): string {
  return item.kind === "server" ? `Server ${wholeMb(item.used_bytes)}` : `${processName(item)}: ${wholeMb(item.used_bytes)}`;
}

export function countersLine(item: CacheProcess): string {
  const counts = [plural(item.hits, "hit"), plural(item.misses, "miss", "misses"), plural(item.evictions, "eviction")];
  return `${processName(item)}, which answered: ${counts.join(", ")}, ${formatCount(item.too_large)} too large.`;
}

/** The order the entries would be removed in: the served list is the most recently used first. */
export function evictionOrder(entries: readonly CacheEntry[]): CacheEntry[] {
  return [...entries].reverse();
}

export const hasEntries = (view: DataSettingsView): boolean => view.status.processes.some((item) => item.entries.length > 0);

/** The viewer's own time with its zone: "2026-12-07 16:41 ICT". The PC's clock and zone are the browser's. */
export function localTime(iso: string): string {
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) {
    return iso;
  }
  const two = (value: number) => String(value).padStart(2, "0");
  const day = `${at.getFullYear()}-${two(at.getMonth() + 1)}-${two(at.getDate())}`;
  const zone = new Intl.DateTimeFormat("en-US", { timeZoneName: "short" }).formatToParts(at).find((part) => part.type === "timeZoneName")?.value ?? "";
  return `${day} ${two(at.getHours())}:${two(at.getMinutes())} ${zone}`.trim();
}

export function periodOf(entry: Pick<CacheEntry, "first" | "last">): string {
  return `${entry.first.slice(0, 10)} to ${entry.last.slice(0, 10)}`;
}

/** A whole number as people type it: "2,000", "2 000". */
export function parseWhole(text: string): number | null {
  const plain = text.replace(/[\s,_]/g, "");
  return /^\d{1,12}$/.test(plain) ? Number(plain) : null;
}

/** Above half of the machine's memory the value is kept, with a warning (Spec 27 section 12.5). A value out of
 * range is not kept, so it gets no such warning. */
export function aboveHalf(mb: number, machineBytes: number | null): boolean {
  return machineBytes !== null && mb <= DATA_SETTINGS.cache_budget_mb.max && mb * BYTES_PER_MB > machineBytes / 2;
}

export function rangeHint(key: DataSettingKey): string {
  const { min, max, fallback } = DATA_SETTINGS[key];
  const range = `${formatCount(min)} to ${formatCount(max)}; default ${formatCount(fallback)}.`;
  return key === "cache_budget_mb" ? `${range} 0 turns the cache off.` : range;
}

export const setByText = (key: DataSettingKey): string => `Set by ${DATA_SETTINGS[key].env}`;

/** The setting an option of `data cache set` names, or null. */
export function keyOfOption(option: string): DataSettingKey | null {
  return (Object.keys(DATA_SETTINGS) as DataSettingKey[]).find((key) => DATA_SETTINGS[key].option === option) ?? null;
}

// ----------------------------------------------------------------------------------------------- what is typed

export type Box = "budget" | "sql";

export const BOX_KEYS: Record<Box, readonly DataSettingKey[]> = {
  budget: ["cache_budget_mb"],
  sql: ["sql_timeout_s", "sql_memory_mb"],
};

export interface DataUi {
  /** What is typed and not saved. */
  typed: Partial<Record<DataSettingKey, string>>;
  /** The server's refusal of a value, said under its field. */
  refusals: Partial<Record<DataSettingKey, string>>;
  /** The box whose Save is running. */
  saving: Box | null;
  saved: Box | null;
  /** A save that failed for another reason than a value. */
  failure: { box: Box; message: string } | null;
  clearing: boolean;
  clearFailure: string | null;
  /** How many entries of a process are drawn. */
  shown: number;
}

export const initialDataUi: DataUi = {
  typed: {},
  refusals: {},
  saving: null,
  saved: null,
  failure: null,
  clearing: false,
  clearFailure: null,
  shown: ENTRIES_PAGE,
};

export interface FieldState {
  text: string;
  /** Under the field: what is not a number, or the server's refusal. */
  error: string | null;
  /** The value Save would send, when it differs from the saved one. */
  change: number | null;
  readOnly: boolean;
}

export function fieldOf(ui: DataUi, view: DataSettingsView, key: DataSettingKey): FieldState {
  const saved = view.settings[key];
  const readOnly = view.from[key] === "env";
  const typed = readOnly ? undefined : ui.typed[key];
  if (typed === undefined) {
    return { text: String(saved), error: null, change: null, readOnly };
  }
  const value = parseWhole(typed);
  const error = value === null ? "Enter a whole number." : (ui.refusals[key] ?? null);
  return { text: typed, error, change: value === null || value === saved ? null : value, readOnly };
}

/** What the Save of a box would send; null when there is nothing to send or a field is not a number. */
export function changeOf(ui: DataUi, view: DataSettingsView, box: Box): Partial<Record<DataSettingKey, number>> | null {
  const fields = BOX_KEYS[box].map((key) => [key, fieldOf(ui, view, key)] as const);
  if (fields.some(([key, field]) => ui.typed[key] !== undefined && !field.readOnly && parseWhole(field.text) === null)) {
    return null;
  }
  const change = Object.fromEntries(fields.flatMap(([key, field]) => (field.change === null ? [] : [[key, field.change]])));
  return Object.keys(change).length > 0 ? change : null;
}

export type DataAction =
  | { type: "data-type"; key: DataSettingKey; text: string }
  | { type: "data-saving"; box: Box }
  | { type: "data-saved"; box: Box }
  | { type: "data-refused"; box: Box; key: DataSettingKey; message: string }
  | { type: "data-save-failed"; box: Box; message: string }
  | { type: "data-clearing" }
  | { type: "data-cleared" }
  | { type: "data-clear-failed"; message: string }
  | { type: "data-more" };

function without<T>(record: Partial<Record<DataSettingKey, T>>, keys: readonly DataSettingKey[]): Partial<Record<DataSettingKey, T>> {
  return Object.fromEntries(Object.entries(record).filter(([key]) => !keys.includes(key as DataSettingKey)));
}

export function dataReducer(ui: DataUi, action: DataAction): DataUi {
  switch (action.type) {
    case "data-type":
      return ui.saving
        ? ui
        : { ...ui, typed: { ...ui.typed, [action.key]: action.text }, refusals: without(ui.refusals, [action.key]), saved: null, failure: null };
    case "data-saving":
      return ui.saving ? ui : { ...ui, saving: action.box, saved: null, failure: null, refusals: without(ui.refusals, BOX_KEYS[action.box]) };
    case "data-saved":
      return { ...ui, saving: null, saved: action.box, typed: without(ui.typed, BOX_KEYS[action.box]) };
    case "data-refused":
      return { ...ui, saving: null, refusals: { ...ui.refusals, [action.key]: action.message } };
    case "data-save-failed":
      return { ...ui, saving: null, failure: { box: action.box, message: action.message } };
    case "data-clearing":
      return { ...ui, clearing: true, clearFailure: null };
    case "data-cleared":
      return { ...ui, clearing: false };
    case "data-clear-failed":
      return { ...ui, clearing: false, clearFailure: action.message };
    case "data-more":
      return { ...ui, shown: ui.shown + ENTRIES_PAGE };
  }
}
