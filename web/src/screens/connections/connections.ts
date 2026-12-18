import { cancelCommand as cancelOrder } from "../../api/exportAct";
import type {
  ActingCall,
  ConnectionsView,
  CreatedKey,
  ExportKeyRow,
  ExportTopic,
  GrantRow,
  GrantsRevoked,
  GrantState,
  KeyState,
  NewKey,
  ProposalRow,
  ProposalState,
  RestingOrder,
} from "../../design/contract/connections";

// The words and the rules of Connections (S-28) that the view draws and the container drives. Everything
// here is pure: what a form needs to be valid, what a command reads, and the reducer of what is open.

/** The five topics in the order of Spec 38 section 2.2, each with what it sends (Spec 38 section 3.1). */
export const TOPICS: { id: ExportTopic; title: string; detail: string }[] = [
  { id: "orders", title: "Orders", detail: "Orders submitted and cancelled on your accounts, and their result" },
  { id: "accounts", title: "Accounts", detail: "Account state, limits and whether it is halted; no balances or positions" },
  { id: "executions", title: "Executions", detail: "Execution runs: the slices sent, skipped or failed" },
  { id: "paper", title: "Paper trading", detail: "Paper sessions, fills, equity and events" },
  { id: "runs", title: "Runs", detail: "Each run's kind, state and duration" },
];

export const TOPIC_TITLE: Record<ExportTopic, string> = {
  orders: "Orders",
  accounts: "Accounts",
  executions: "Executions",
  paper: "Paper trading",
  runs: "Runs",
};

/** The page of a list: how many rows one "Show more" adds (large sets are paged). */
export const KEYS_PAGE = 10;
export const HISTORY_PAGE = 10;
export const LOG_PAGE = 25;

/** The page asks again this often while it is open, so a proposal shows up while it can still be decided. */
export const POLL_MS = 10_000;

// ------------------------------------------------------------------------------------------------- the words

export const KEY_STATE: Record<KeyState, { label: string; tone: "success" | "muted" | "warning" }> = {
  active: { label: "Active", tone: "success" },
  revoked: { label: "Revoked", tone: "muted" },
  expired: { label: "Expired", tone: "warning" },
};

export const GRANT_STATE: Record<GrantState, { label: string; tone: "success" | "muted" | "warning" }> = {
  active: { label: "Active", tone: "success" },
  expired: { label: "Expired", tone: "warning" },
  revoked: { label: "Revoked", tone: "muted" },
  key_inactive: { label: "Its key is not active", tone: "warning" },
};

export const PROPOSAL_STATE: Record<ProposalState, { label: string; tone: "info" | "success" | "danger" | "warning" | "muted" }> = {
  PENDING: { label: "Waiting for you", tone: "info" },
  CONFIRMED: { label: "Sending", tone: "info" },
  CHECKED: { label: "Dry run passed", tone: "success" },
  SENT: { label: "Sent", tone: "success" },
  FAILED: { label: "Failed", tone: "danger" },
  UNKNOWN: { label: "Unknown", tone: "warning" },
  WITHDRAWN: { label: "Withdrawn", tone: "muted" },
  DENIED: { label: "Denied", tone: "muted" },
  EXPIRED: { label: "Expired", tone: "muted" },
  VOIDED: { label: "Voided", tone: "muted" },
};

export const MODE_TEXT = { "dry-run": "Dry run", send: "Send" } as const;

export const KEY_SHOWN_ONCE = "Shown once. The app keeps only its hash, so it cannot show this key again.";

/** A value the person fills in a command they copy. */
const slot = (name: string) => `<${name}>`;

/** The command a person types to give a key a grant: no page, key or route can make one (Spec 38 section 7.4.1). */
export const GRANT_COMMAND =
  `vth export act grant ${slot("key")} ${slot("account")} --symbol ${slot("SYMBOL=MAX_QTY")} --max-order-value ${slot("N")} --max-orders-per-day ${slot("N")} --max-notional-per-day ${slot("N")}`;

// A copied command is pasted into a shell, and every value in it comes from the server. Each is checked against the format
// the store itself enforces (`api/exportAct.ts`): a value that fails gets no command, so a copied line never holds more
// than it shows.
export { confirmCommand, fillsCommand, openOrdersCommand } from "../../api/exportAct";
export const cancelCommand = (order: RestingOrder): string | null => cancelOrder(order.account, order.client_order_id);

/** Counts by state, for the subtitle and the tab. */
export function keyCounts(keys: readonly ExportKeyRow[]): Record<KeyState, number> {
  const counts: Record<KeyState, number> = { active: 0, revoked: 0, expired: 0 };
  for (const key of keys) {
    counts[key.state] += 1;
  }
  return counts;
}

export function activeGrants(grants: readonly GrantRow[]): GrantRow[] {
  return grants.filter((grant) => grant.state === "active");
}

export function grantsOfKey(grants: readonly GrantRow[], keyId: string): GrantRow[] {
  return grants.filter((grant) => grant.key_id === keyId);
}

export const pending = (proposals: readonly ProposalRow[]): ProposalRow[] => proposals.filter((proposal) => proposal.state === "PENDING");
export const decided = (proposals: readonly ProposalRow[]): ProposalRow[] => proposals.filter((proposal) => proposal.state !== "PENDING");

/** No key at all: the first state of a new install (Spec 16 section 18.27: "No export keys."). */
export function isEmptyConnections(view: ConnectionsView): boolean {
  return view.keys.length === 0;
}

/** Seconds left to decide a proposal, never below zero. */
export function secondsLeft(proposal: Pick<ProposalRow, "expires_at">, now: Date): number {
  return Math.max(0, Math.round((new Date(proposal.expires_at).getTime() - now.getTime()) / 1000));
}

/** 3:12, as a countdown reads. */
export function clock(seconds: number): string {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

/** "in 6 days", "in 40 min", or "2 days ago" for a time that has passed: when a key or a grant ends. */
export function untilText(iso: string | null, now: Date): string {
  if (!iso) {
    return "Never";
  }
  const seconds = Math.round((new Date(iso).getTime() - now.getTime()) / 1000);
  const abs = Math.abs(seconds);
  const unit =
    abs < 3600
      ? `${Math.max(1, Math.round(abs / 60))} min`
      : abs < 48 * 3600
        ? `${Math.round(abs / 3600)} h`
        : `${Math.round(abs / 86400)} days`;
  return seconds >= 0 ? `in ${unit}` : `${unit} ago`;
}

export function orderSummary(proposal: ProposalRow): string {
  if (proposal.action === "cancel") {
    return `Cancel the order of proposal ${proposal.target ?? "?"}`;
  }
  return `Buy limit ${proposal.qty ?? "?"} ${proposal.symbol ?? "?"} at ${proposal.limit_price ?? "?"}, ${proposal.tif ?? "?"}`;
}

export function valueText(proposal: ProposalRow): string {
  return proposal.order_value === null ? "-" : `${proposal.order_value} ${proposal.quote}`;
}

/** A used share of a limit, 0 to 1, for a bar. Decimal strings are read as numbers: this draws a bar only. */
export function share(used: string | number, limit: string | number): number {
  const total = Number(limit);
  const value = Number(used);
  return !Number.isFinite(total) || total <= 0 || !Number.isFinite(value) ? 0 : Math.min(1, Math.max(0, value / total));
}

export function resultTone(result: string): "success" | "danger" {
  return result === "ok" ? "success" : "danger";
}

/** The rows of the log of one key, or all of them. */
export function logOf(log: readonly ActingCall[], keyId: string): ActingCall[] {
  return keyId === "" ? [...log] : log.filter((entry) => entry.key_id === keyId);
}

/** What the end of a grant left behind: `maybe_open` orders may still rest at the venue. */
export function leftBehind(result: GrantsRevoked): { accounts: string[]; orders: RestingOrder[] } {
  return { accounts: [...new Set(result.maybe_open.map((order) => order.account))], orders: result.maybe_open };
}

// ------------------------------------------------------------------------------------------------ the form

export interface KeyForm {
  name: string;
  topics: ExportTopic[];
  /** Origins as typed: separated by commas, spaces or new lines. */
  origins: string;
  /** Days as a number, or "" for a key that does not expire. */
  expires: string;
  /** Create was pressed once: the problems are shown from now on. */
  tried: boolean;
}

export const EXPIRY_OPTIONS = [
  { value: "", label: "Never expires" },
  { value: "1", label: "1 day" },
  { value: "7", label: "7 days" },
  { value: "30", label: "30 days" },
  { value: "90", label: "90 days" },
  { value: "365", label: "1 year" },
  { value: "3650", label: "10 years" },
];

export const initialForm: KeyForm = { name: "", topics: TOPICS.map((topic) => topic.id), origins: "", expires: "", tried: false };

const NAME_RE = /^[A-Za-z0-9][A-Za-z0-9 ._-]{0,63}$/;

export function splitOrigins(text: string): string[] {
  return [...new Set(text.split(/[\s,]+/).filter((part) => part !== ""))];
}

/** The entry rule of `--allow-origin` (Spec 38 section 2.2): a scheme, a host and an optional port; no path,
 * no wildcard, never `null`. Returns what is wrong, or null. */
export function originProblem(origin: string): string | null {
  if (origin.toLowerCase() === "null") {
    return `"null" is never allowed`;
  }
  if (origin.includes("*")) {
    return `${origin}: a wildcard is not allowed`;
  }
  const at = origin.indexOf("://");
  if (at === -1) {
    return `${origin}: write the scheme, host and port, as scheme://host:port`;
  }
  const scheme = origin.slice(0, at).toLowerCase();
  if (scheme !== "http" && scheme !== "https") {
    return `${origin}: the scheme is http or https`;
  }
  const rest = origin.slice(at + 3);
  if (/[/?#@]/.test(rest)) {
    return `${origin}: no path, query or login, only scheme://host:port`;
  }
  const match = /^(?:[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?|\[[0-9A-Fa-f:]+\])(?::(\d{1,5}))?$/.exec(rest);
  if (!match || (match[1] !== undefined && Number(match[1]) > 65535)) {
    return `${origin}: the host or the port is not valid`;
  }
  return null;
}

export interface FormProblems {
  name?: string;
  topics?: string;
  origins?: string;
}

/** What is wrong with the form. `taken` is the names of the keys that are not revoked. */
export function formProblems(form: KeyForm, taken: readonly string[]): FormProblems {
  const problems: FormProblems = {};
  const name = form.name.trim();
  if (name === "") {
    problems.name = "Give the key a name.";
  } else if (!NAME_RE.test(name)) {
    problems.name = "Use 1 to 64 letters, digits, spaces, dots, dashes or underscores, starting with a letter or digit.";
  } else if (taken.includes(name)) {
    problems.name = `A key named ${name} is already active. Choose another name, or revoke that key first.`;
  }
  if (form.topics.length === 0) {
    problems.topics = "Choose at least one topic.";
  }
  const bad = splitOrigins(form.origins)
    .map(originProblem)
    .find((problem) => problem !== null);
  if (bad) {
    problems.origins = bad;
  }
  return problems;
}

export const hasProblems = (problems: FormProblems) => Object.keys(problems).length > 0;

/** The call a valid form makes. */
export function newKeyOf(form: KeyForm): NewKey {
  return {
    name: form.name.trim(),
    topics: TOPICS.map((topic) => topic.id).filter((id) => form.topics.includes(id)),
    origins: splitOrigins(form.origins),
    expires_days: form.expires === "" ? null : Number(form.expires),
  };
}

/** The names of the keys that block a new key: the ones that are not revoked. */
export const takenNames = (keys: readonly ExportKeyRow[]): string[] => keys.filter((key) => key.state !== "revoked").map((key) => key.name);

// ----------------------------------------------------------------------------------------------- the reducer

export type Tab = "keys" | "acting" | "activity";

export type Dialog =
  | { kind: "create"; form: KeyForm; busy: boolean; problem: string | null }
  | { kind: "revoke-key"; id: string; busy: boolean }
  | { kind: "revoke-keys"; busy: boolean }
  /** `failed`: what the PC said when it could not read the clients of the key. */
  | { kind: "clients"; id: string; failed: string | null }
  | { kind: "revoke-grant"; id: string; busy: boolean }
  | { kind: "revoke-grants"; busy: boolean };

/** The key a create returned, kept here and nowhere else, until the person has copied it or let it go. */
export interface CreatedUi {
  key: CreatedKey;
  /** What was copied: "key", "curl", "mcp". */
  copied: readonly string[];
  /** Done was pressed before the key was copied: the page warns once. */
  closing: boolean;
}

export interface ConnectionsUi {
  tab: Tab;
  dialog: Dialog | null;
  created: CreatedUi | null;
  /** What the end of the grants left behind, to read and copy from. */
  stopped: GrantsRevoked | null;
  /** A change the PC refused, verbatim. */
  problem: string | null;
  copied: string | null;
  /** Ids that arrived with the last refresh. */
  fresh: readonly string[];
  shown: { keys: number; history: number; log: number };
  /** The key whose calls the log shows; "" is all. */
  logKey: string;
  denying: readonly string[];
}

/** The open tab in the address: /live/connectors?view=export&tab=acting. */
export function connectionsTabOf(query: URLSearchParams): ConnectionsUi["tab"] {
  const asked = query.get("tab");
  return asked === "acting" || asked === "activity" ? asked : "keys";
}

export function connectionsAddressOf(tab: ConnectionsUi["tab"]): string {
  return tab === "keys" ? "/live/connectors?view=export" : `/live/connectors?view=export&tab=${tab}`;
}

export const initialConnectionsUi: ConnectionsUi = {
  tab: "keys",
  dialog: null,
  created: null,
  stopped: null,
  problem: null,
  copied: null,
  fresh: [],
  shown: { keys: KEYS_PAGE, history: HISTORY_PAGE, log: LOG_PAGE },
  logKey: "",
  denying: [],
};

export type ConnectionsAction =
  | { type: "tab"; tab: Tab }
  | { type: "open-create" }
  | { type: "form"; change: Partial<KeyForm> }
  | { type: "toggle-topic"; topic: ExportTopic }
  | { type: "submit"; taken: readonly string[] }
  | { type: "created"; key: CreatedKey }
  | { type: "create-failed"; message: string }
  | { type: "ask"; dialog: Exclude<Dialog, { kind: "create" }> }
  | { type: "confirm" }
  | { type: "close-dialog" }
  | { type: "revoked" }
  | { type: "stopped"; result: GrantsRevoked }
  | { type: "failed"; message: string }
  | { type: "copy-created"; id: string }
  | { type: "done-created" }
  | { type: "back-created" }
  | { type: "close-created" }
  | { type: "copied"; id: string }
  | { type: "dismiss-problem" }
  | { type: "dismiss-stopped" }
  | { type: "polled"; ids: readonly string[] }
  | { type: "more"; list: "keys" | "history" | "log" }
  | { type: "log-key"; id: string }
  | { type: "deny"; id: string }
  | { type: "denied"; id: string }
  | { type: "deny-failed"; id: string; message: string }
  | { type: "clients-failed"; id: string; message: string };

const PAGE = { keys: KEYS_PAGE, history: HISTORY_PAGE, log: LOG_PAGE } as const;

export function connectionsUi(ui: ConnectionsUi, action: ConnectionsAction): ConnectionsUi {
  const { dialog } = ui;
  switch (action.type) {
    case "tab":
      return { ...ui, tab: action.tab };
    case "open-create":
      return { ...ui, dialog: { kind: "create", form: initialForm, busy: false, problem: null } };
    case "form":
      return dialog?.kind === "create" && !dialog.busy
        ? { ...ui, dialog: { ...dialog, form: { ...dialog.form, ...action.change }, problem: null } }
        : ui;
    case "toggle-topic":
      return dialog?.kind === "create" && !dialog.busy
        ? {
            ...ui,
            dialog: {
              ...dialog,
              form: {
                ...dialog.form,
                topics: dialog.form.topics.includes(action.topic)
                  ? dialog.form.topics.filter((topic) => topic !== action.topic)
                  : [...dialog.form.topics, action.topic],
              },
            },
          }
        : ui;
    case "submit": {
      if (dialog?.kind !== "create" || dialog.busy) {
        return ui;
      }
      const tried = { ...dialog.form, tried: true };
      return hasProblems(formProblems(tried, action.taken))
        ? { ...ui, dialog: { ...dialog, form: tried } }
        : { ...ui, dialog: { ...dialog, form: tried, busy: true, problem: null } };
    }
    case "created":
      return { ...ui, dialog: null, created: { key: action.key, copied: [], closing: false }, tab: "keys" };
    case "create-failed":
      return dialog?.kind === "create" ? { ...ui, dialog: { ...dialog, busy: false, problem: action.message } } : ui;
    case "ask":
      return { ...ui, dialog: action.dialog };
    case "confirm":
      return dialog && "busy" in dialog && dialog.kind !== "create" ? { ...ui, dialog: { ...dialog, busy: true } } : ui;
    case "close-dialog":
      return dialog && "busy" in dialog && dialog.busy ? ui : { ...ui, dialog: null };
    case "revoked":
      return { ...ui, dialog: null };
    case "stopped":
      return { ...ui, dialog: null, stopped: action.result, tab: "acting" };
    case "failed":
      return { ...ui, dialog: null, problem: action.message };
    case "copy-created":
      return ui.created && !ui.created.copied.includes(action.id)
        ? { ...ui, created: { ...ui.created, copied: [...ui.created.copied, action.id], closing: false } }
        : ui;
    case "done-created":
      if (!ui.created) {
        return ui;
      }
      return ui.created.copied.includes("key") ? { ...ui, created: null } : { ...ui, created: { ...ui.created, closing: true } };
    case "back-created":
      return ui.created ? { ...ui, created: { ...ui.created, closing: false } } : ui;
    case "close-created":
      return { ...ui, created: null };
    case "copied":
      return { ...ui, copied: action.id };
    case "dismiss-problem":
      return { ...ui, problem: null };
    case "dismiss-stopped":
      return { ...ui, stopped: null };
    case "polled":
      return { ...ui, fresh: action.ids };
    case "more":
      return { ...ui, shown: { ...ui.shown, [action.list]: ui.shown[action.list] + PAGE[action.list] } };
    case "log-key":
      return { ...ui, logKey: action.id, shown: { ...ui.shown, log: LOG_PAGE } };
    case "deny":
      return ui.denying.includes(action.id) ? ui : { ...ui, denying: [...ui.denying, action.id], problem: null };
    case "denied":
      return { ...ui, denying: ui.denying.filter((id) => id !== action.id) };
    case "clients-failed":
      return dialog?.kind === "clients" && dialog.id === action.id ? { ...ui, dialog: { ...dialog, failed: action.message } } : ui;
    case "deny-failed":
      return { ...ui, denying: ui.denying.filter((id) => id !== action.id), problem: action.message };
  }
}

/** The ids a refresh added, so the page can mark them: new proposals and new calls. */
export function arrivals(before: ConnectionsView | null, after: ConnectionsView): string[] {
  if (!before) {
    return [];
  }
  const known = new Set([...before.proposals.map((proposal) => proposal.id), ...before.log.map((entry) => `call:${entry.seq}`)]);
  return [...after.proposals.map((proposal) => proposal.id), ...after.log.map((entry) => `call:${entry.seq}`)].filter(
    (id) => !known.has(id),
  );
}
