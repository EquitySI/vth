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

// What Account detail holds besides its data: the six blocks (each its own ScreenState, because each
// loads and fails on its own), the halt flow (ask, confirm, send, fail) and what arrived live.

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
  drift: ScreenState<DriftReport | null>;
}

/** What the PC reads about the account's version; each loads and fails on its own. */
export interface VersionBlocks {
  history: ScreenState<AssignmentRow[]>;
  members: ScreenState<RunningMembers>;
  /** The strategies Switch version offers. */
  choices: ScreenState<StrategyRow[]>;
}

export type AccountAction = "halt" | "resume";

/** Fills a page: 100 on the PC, fewer on the app, where every row is a card. */
export const FILLS_PAGE = 100;
export const APP_FILLS_PAGE = 25;

export interface AccountUi {
  /** The sheet that asks before an action. */
  confirming: AccountAction | null;
  /** An action was sent and the PC has not answered yet. */
  sending: AccountAction | null;
  failure: { action: AccountAction; error: ErrorView } | null;
  /** How many rows "Show more" adds, and how many fills are asked for (`--limit`). */
  page: number;
  fillRows: number;
}

export type AccountUiAction =
  | { type: "ask"; action: AccountAction }
  | { type: "cancel" }
  | { type: "send" }
  | { type: "sent" }
  | { type: "failed"; error: ErrorView }
  | { type: "moreFills" };

export function initialAccountUi(page = FILLS_PAGE): AccountUi {
  return { confirming: null, sending: null, failure: null, page, fillRows: page };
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
  }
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
