import type { ErrorView, ScreenState } from "../../design/contract/common";
import type {
  AccountEvent,
  AccountFill,
  AccountHead,
  AccountSnapshot,
  DoctorCheck,
  DriftReport,
  OpenOrder,
} from "../../design/contract/connectors";
import type { AssignmentRow, StrategyRow, VersionMember } from "../../design/contract/strategies";
import { codeReducer, startCode, type Challenge, type CodeAction, type CodeEntry } from "../connectors/otp";

// What Account detail holds besides its data: the six blocks (each its own ScreenState, because each
// loads and fails on its own), the halt flow (ask, confirm, send, fail), Connect with its code, the health check and what
// arrived live.

export type BlockName = "snapshot" | "orders" | "fills" | "doctor" | "drift" | "history" | "members" | "choices";

/** The members of one version, with the version they are of: after a switch the old ones are not shown. */
export interface RunningMembers {
  ref: string;
  members: VersionMember[];
}

/** The account's changes listed (`strategies history KEY --limit 10`). */
export const HISTORY_ROWS = 10;

export interface AccountBlocks {
  head: ScreenState<AccountHead>;
  snapshot: ScreenState<AccountSnapshot>;
  orders: ScreenState<OpenOrder[]>;
  fills: ScreenState<AccountFill[]>;
  doctor: ScreenState<DoctorCheck[]>;
  /** `report` is null for an account that has none yet: that is an answer, not a block still loading. */
  drift: ScreenState<{ report: DriftReport | null }>;
}

/** What the PC reads about the account's version; each loads and fails on its own. */
export interface VersionBlocks {
  history: ScreenState<AssignmentRow[]>;
  members: ScreenState<RunningMembers>;
  /** The strategies Switch version offers. */
  choices: ScreenState<StrategyRow[]>;
}

export type AccountAction = "halt" | "resume";

/** Fills a page. */
export const FILLS_PAGE = 100;

/** Logging in with the stored credentials: on its way, waiting for a code the venue asked for, or refused. */
export type ConnectUi = { phase: "connecting" } | { phase: "code"; entry: CodeEntry } | { phase: "failed"; error: ErrorView };

/** A health check (`connectors doctor KEY`): idle, running, or failed as a whole. */
export type HealthUi = { phase: "idle" } | { phase: "checking"; done: number; total: number } | { phase: "failed"; error: ErrorView };

export interface AccountUi {
  /** The sheet that asks before an action. */
  confirming: AccountAction | null;
  /** An action was sent and the PC has not answered yet. */
  sending: AccountAction | null;
  failure: { action: AccountAction; error: ErrorView } | null;
  /** How many rows "Show more" adds, and how many fills are asked for (`--limit`). */
  page: number;
  fillRows: number;
  connect: ConnectUi | null;
  /** The account just connected: said in words until the next Connect. */
  connected: boolean;
  health: HealthUi;
}

export type AccountUiAction =
  | { type: "ask"; action: AccountAction }
  | { type: "cancel" }
  | { type: "send" }
  | { type: "sent" }
  | { type: "failed"; error: ErrorView }
  | { type: "moreFills" }
  | { type: "connecting" }
  | { type: "asked"; challenge: Challenge }
  | { type: "code"; action: CodeAction }
  | { type: "connected" }
  | { type: "connectFailed"; error: ErrorView }
  | { type: "closeConnect" }
  | { type: "healthStart" }
  /** `k of n` checks are done. */
  | { type: "healthStep"; done: number; total: number }
  | { type: "healthDone" }
  | { type: "healthFailed"; error: ErrorView };

export function initialAccountUi(page = FILLS_PAGE): AccountUi {
  return { confirming: null, sending: null, failure: null, page, fillRows: page, connect: null, connected: false, health: { phase: "idle" } };
}

export function accountReducer(ui: AccountUi, action: AccountUiAction): AccountUi {
  switch (action.type) {
    case "ask":
      // One action at a time: while one is on its way, another cannot be asked.
      return ui.sending ? ui : { ...ui, confirming: action.action, failure: null };
    case "cancel":
      return { ...ui, confirming: null };
    case "send":
      return ui.confirming ? { ...ui, confirming: null, sending: ui.confirming, failure: null } : ui;
    case "sent":
      return { ...ui, sending: null };
    case "failed":
      return ui.sending ? { ...ui, sending: null, failure: { action: ui.sending, error: action.error } } : ui;
    case "moreFills":
      return { ...ui, fillRows: ui.fillRows + ui.page };
    case "connecting":
      return ui.connect?.phase === "connecting" ? ui : { ...ui, connect: { phase: "connecting" }, connected: false };
    case "asked":
      return { ...ui, connect: { phase: "code", entry: startCode(action.challenge) } };
    case "code":
      return ui.connect?.phase === "code" ? { ...ui, connect: { phase: "code", entry: codeReducer(ui.connect.entry, action.action) } } : ui;
    case "connected":
      return { ...ui, connect: null, connected: true };
    case "connectFailed":
      return { ...ui, connect: { phase: "failed", error: action.error } };
    case "closeConnect":
      // A code on its way cannot be taken back: the dialog stays until the venue answers.
      return ui.connect?.phase === "code" && ui.connect.entry.busy ? ui : { ...ui, connect: null };
    case "healthStart":
      return { ...ui, health: { phase: "checking", done: 0, total: 0 } };
    case "healthStep":
      return ui.health.phase === "checking" ? { ...ui, health: { phase: "checking", done: action.done, total: action.total } } : ui;
    case "healthDone":
      return { ...ui, health: { phase: "idle" } };
    case "healthFailed":
      return { ...ui, health: { phase: "failed", error: action.error } };
  }
}

/** Whether the account needs Connect: it has no session, or the session ended. */
export function needsConnect(head: Pick<AccountHead, "session">, now: Date): boolean {
  const { present, expires_at: ends } = head.session;
  return !present || (ends !== null && Date.parse(ends) <= now.getTime());
}

/** What arrived while the page was open: the fills to mark New, and a line in words for each order that filled. */
export interface Live {
  fresh: string[];
  notes: { order: string; fill: AccountFill }[];
}

export const NO_LIVE: Live = { fresh: [], notes: [] };

type Filled = Extract<AccountEvent, { type: "order_filled" }>;

/** The open orders after an order filled: it has left the book. */
export function ordersAfter(orders: readonly OpenOrder[], event: Filled): OpenOrder[] {
  return orders.filter((order) => order.client_order_id !== event.client_order_id);
}

/** The fills with the new one first; a fill that is already there (a refresh got it first) is not added twice. */
export function fillsAfter(fills: readonly AccountFill[], event: Filled): AccountFill[] {
  return fills.some((fill) => fill.fill_id === event.fill.fill_id) ? [...fills] : [event.fill, ...fills];
}

/** The fills a read found that the page had not seen: each is New, with its notice, like a fill the PC reported. */
export function liveWithFills(live: Live, fills: readonly AccountFill[]): Live {
  const added = fills.filter((fill) => !live.fresh.includes(fill.fill_id));
  return added.length === 0
    ? live
    : { fresh: [...live.fresh, ...added.map((fill) => fill.fill_id)], notes: [...live.notes, ...added.map((fill) => ({ order: fill.client_order_id, fill }))] };
}

export function liveAfter(live: Live, event: Filled): Live {
  return {
    fresh: live.fresh.includes(event.fill.fill_id) ? live.fresh : [...live.fresh, event.fill.fill_id],
    notes: [...live.notes, { order: event.client_order_id, fill: event.fill }],
  };
}

/** Whether "Show more" is offered: the last read returned as many fills as were asked for. */
export function hasMoreFills(fills: readonly AccountFill[], rows: number): boolean {
  return fills.length >= rows;
}
