import type { ErrorView } from "../../design/contract/common";
import type { AccountFill, AccountHead, OpenOrder } from "../../design/contract/connectors";
import type {
  CancelAnswer,
  DryRunAnswer,
  Instrument,
  OrderDraft,
  OrderSide,
  OrderType,
  OrdersEvent,
  SubmitAnswer,
} from "../../design/contract/orders";

// What the Order ticket holds besides its data: the order being written, the dry run for exactly these values,
// the confirmations, what is on its way and what came back. The rule that matters is Spec 16 section 18.20: Submit
// is off until a dry run passed for exactly the values on the screen, and any change clears the dry run.

export interface Fields {
  symbol: string;
  side: OrderSide;
  type: OrderType;
  qty: string;
  /** Empty for a MARKET order. */
  limit_price: string;
}

export type FieldName = keyof Fields;

/** A cancel holds the order it was asked for: the rows may change while the question is open. */
export type Pending = { kind: "submit" } | { kind: "cancel"; order: OpenOrder };

export type DryPhase = "idle" | "running" | "done" | "failed";

export interface DryState {
  phase: DryPhase;
  /** Counts the dry runs, so the answer of an older one is not taken for the latest. */
  request: number;
  /** The values the dry run was made for. */
  fields: Fields | null;
  answer: DryRunAnswer | null;
  error: ErrorView | null;
}

/** `refused` and `cancel-refused` came back without an acknowledgement: `isRefusal` of their code says whether that is a
 * refusal or an answer nobody knows. */
export type Outcome =
  | { kind: "sent"; answer: SubmitAnswer; fields: Fields; clientOrderId: string }
  | { kind: "refused"; error: ErrorView }
  | { kind: "cancelled"; answer: CancelAnswer }
  | { kind: "cancel-refused"; id: string; error: ErrorView };

export interface TicketUi {
  fields: Fields;
  clientOrderId: string;
  /** The order of this id was taken: the next change of the form is another order, with the next id. */
  spent: boolean;
  /** The last send under this id that was refused, or has no answer (`lost`: the order may be at the venue). */
  tried: { fields: Fields; lost: boolean } | null;
  dry: DryState;
  confirming: Pending | null;
  sending: Pending | null;
  outcome: Outcome | null;
  /** How many open orders are drawn: 50, and "Show 50 more". */
  rows: number;
}

export const ORDER_ROWS = 50;

/** The id of the ticket's next order: "ui-20261206-9f2c41d07ab3-1" gives "ui-20261206-9f2c41d07ab3-2". */
export function nextOrderId(id: string): string {
  return id.replace(/\d+$/, (number) => String(Number(number) + 1));
}

/** "2026-12-06T10:00:00Z" is "20261206". */
export function dayOf(iso: string): string {
  return iso.slice(0, 10).replaceAll("-", "");
}

export function fieldsOf(draft: OrderDraft): Fields {
  return { symbol: draft.symbol, side: draft.side, type: draft.type, qty: draft.qty, limit_price: draft.limit_price ?? "" };
}

export function toDraft(ui: Pick<TicketUi, "fields" | "clientOrderId">): OrderDraft {
  const { fields } = ui;
  return {
    symbol: fields.symbol,
    side: fields.side,
    type: fields.type,
    qty: fields.qty,
    limit_price: fields.type === "LIMIT" ? fields.limit_price : null,
    client_order_id: ui.clientOrderId,
  };
}

const IDLE: DryState = { phase: "idle", request: 0, fields: null, answer: null, error: null };

export function initialTicket(draft: OrderDraft): TicketUi {
  return {
    fields: fieldsOf(draft),
    clientOrderId: draft.client_order_id,
    spent: false,
    tried: null,
    dry: IDLE,
    confirming: null,
    sending: null,
    outcome: null,
    rows: ORDER_ROWS,
  };
}

export type TicketAction =
  | { type: "edit"; field: FieldName; value: string }
  | { type: "dryRun" }
  | { type: "dryRunDone"; request: number; answer: DryRunAnswer }
  | { type: "dryRunFailed"; request: number; error: ErrorView }
  | { type: "ask" }
  | { type: "askCancel"; order: OpenOrder }
  | { type: "dismiss" }
  | { type: "send" }
  | { type: "sent"; answer: SubmitAnswer }
  | { type: "refused"; error: ErrorView }
  | { type: "cancelled"; answer: CancelAnswer }
  | { type: "cancelFailed"; id: string; error: ErrorView }
  | { type: "another" }
  | { type: "closeOutcome" }
  | { type: "moreRows" };

export function sameFields(a: Fields | null, b: Fields): boolean {
  return a !== null && a.symbol === b.symbol && a.side === b.side && a.type === b.type && a.qty === b.qty && (a.type === "MARKET" || a.limit_price === b.limit_price);
}

const DECIMAL = /^\d+(\.\d+)?$/;
const isPositive = (text: string) => DECIMAL.test(text) && /[1-9]/.test(text);

/** Whether the values can be sent to the service for a dry run: a symbol, a quantity above 0, and a price for a LIMIT. */
export function canDryRun(fields: Fields): boolean {
  return fields.symbol.trim() !== "" && isPositive(fields.qty) && (fields.type === "MARKET" || isPositive(fields.limit_price));
}

/** The words under a field whose text is not a number, or null. A blank field says nothing until the dry run is asked for. */
export function fieldError(field: "qty" | "limit_price", text: string): string | null {
  if (text === "" || DECIMAL.test(text)) {
    return null;
  }
  return field === "qty" ? "Use digits and a point, like 0.00050" : "Use digits and a point, like 96000.00";
}

/** The codes of a definite refusal of a send or a cancel, the same two as in the service (`NOT_PLACED`, rule SEND-R9 of
 * Spec 43). Any other code can also come after the request has left, or is not known here, and the page says that the result
 * is unknown. */
const DEFINITE: ReadonlySet<string> = new Set(["ORDER_REJECTED", "ORDER_CONSTRAINT"]);
export const isRefusal = (code: string): boolean => DEFINITE.has(code);

/** For the id only: after these codes the order sent under it is not taken for lost. What the card says is `isRefusal`. */
const REFUSED = /^ORDER_(REJECTED|CONSTRAINT|DUPLICATE|NOT_SENT)$/;

/** The service says that the id on the screen was used for another order: one refused or lost here, one that was taken, or
 * one of somebody else. Null when it does not, and for the same order after a lost answer, which never gets a new id.
 * Only a person takes the next id then (`another`). */
export function usedId(ui: TicketUi): { lost: boolean } | null {
  const check = dryIsCurrent(ui) ? ui.dry.answer?.dry_run.risk.checks.find((item) => item.name === "order_id" && !item.ok)?.detail : undefined;
  const said = check ?? (ui.outcome?.kind === "refused" ? ui.outcome.error.code : ui.dry.error?.code) ?? "";
  const other = said.startsWith("ORDER_DUPLICATE");
  const unknown = said.startsWith("ORDER_UNKNOWN");
  const changed = ui.tried !== null && !sameFields(ui.tried.fields, ui.fields);
  const used = other || (unknown && changed) || (check !== undefined && ui.spent);
  return used ? { lost: unknown || ui.tried?.lost === true } : null;
}

/** The ticket under the next id, with nothing of the order before it. */
const renewed = (ui: TicketUi): TicketUi => ({ ...ui, clientOrderId: nextOrderId(ui.clientOrderId), spent: false, tried: null, outcome: null, dry: { ...IDLE, request: ui.dry.request } });

export function ticketReducer(ui: TicketUi, action: TicketAction): TicketUi {
  switch (action.type) {
    case "edit": {
      const value = action.field === "symbol" ? action.value.toUpperCase() : action.value;
      if (ui.sending || value === ui.fields[action.field]) {
        return ui;
      }
      // Any change clears the dry run, and what the last send said about the old values.
      const next = ui.spent ? renewed(ui) : ui;
      return { ...next, fields: { ...ui.fields, [action.field]: value }, dry: { ...IDLE, request: ui.dry.request }, confirming: null, outcome: null };
    }
    case "dryRun":
      return canDryRun(ui.fields) && ui.dry.phase !== "running" && !ui.sending
        ? { ...ui, dry: { phase: "running", request: ui.dry.request + 1, fields: ui.fields, answer: null, error: null }, outcome: null }
        : ui;
    case "dryRunDone":
      return ui.dry.phase === "running" && ui.dry.request === action.request
        ? { ...ui, dry: { ...ui.dry, phase: "done", answer: action.answer, error: null } }
        : ui;
    case "dryRunFailed":
      return ui.dry.phase === "running" && ui.dry.request === action.request
        ? { ...ui, dry: { ...ui.dry, phase: "failed", answer: null, error: action.error } }
        : ui;
    case "ask":
      return dryIsCurrent(ui) && ui.dry.answer?.dry_run.would_submit && !ui.sending ? { ...ui, confirming: { kind: "submit" }, outcome: null } : ui;
    case "askCancel":
      return ui.sending ? ui : { ...ui, confirming: { kind: "cancel", order: action.order } };
    case "dismiss":
      return { ...ui, confirming: null };
    case "send":
      return ui.confirming ? { ...ui, confirming: null, sending: ui.confirming, outcome: null } : ui;
    case "sent":
      // The dry run and the id are used up: the next order is a new one, with a new id.
      return ui.sending?.kind === "submit"
        ? { ...ui, sending: null, spent: true, tried: null, dry: { ...IDLE, request: ui.dry.request }, outcome: { kind: "sent", answer: action.answer, fields: ui.fields, clientOrderId: ui.clientOrderId } }
        : ui;
    case "refused":
      return ui.sending?.kind === "submit"
        ? {
            ...ui,
            sending: null,
            tried: { fields: ui.fields, lost: ui.tried?.lost === true || !REFUSED.test(action.error.code) },
            dry: { ...IDLE, request: ui.dry.request },
            outcome: { kind: "refused", error: action.error },
          }
        : ui;
    case "cancelled":
      return ui.sending?.kind === "cancel" ? { ...ui, sending: null, outcome: { kind: "cancelled", answer: action.answer } } : ui;
    case "cancelFailed":
      return ui.sending?.kind === "cancel" ? { ...ui, sending: null, outcome: { kind: "cancel-refused", id: action.id, error: action.error } } : ui;
    case "another":
      return ui.spent || usedId(ui) !== null ? renewed(ui) : ui;
    case "closeOutcome":
      return { ...ui, outcome: null };
    case "moreRows":
      return { ...ui, rows: ui.rows + ORDER_ROWS };
  }
}

/** The dry run on the screen is for exactly the values on the screen. */
export function dryIsCurrent(ui: TicketUi): boolean {
  return ui.dry.phase === "done" && sameFields(ui.dry.fields, ui.fields);
}

/** Where the ticket is, in one word: `idle` (nothing to send: no dry run for these values, or a value changed), `dry_run_passed`
 * (the dry run passed for exactly the values on the screen: Send exists), `confirming` (the question before Send is open), `sent`
 * (the last send was answered) and `refused` (it ended with an error code: refused, or its result is unknown). */
export type TicketState = "idle" | "dry_run_passed" | "confirming" | "sent" | "refused";

export function ticketState(ui: TicketUi): TicketState {
  if (ui.confirming?.kind === "submit") {
    return "confirming";
  }
  if (ui.outcome?.kind === "sent") {
    return "sent";
  }
  if (ui.outcome?.kind === "refused") {
    return "refused";
  }
  return dryIsCurrent(ui) && ui.dry.answer?.dry_run.would_submit ? "dry_run_passed" : "idle";
}

export type Block = "halted" | "no-session";

/** Why the account takes no order at all: it is halted or has no session. The ticket then sends nothing, not even a dry run. */
export function blockOf(head: AccountHead | null): Block | null {
  if (!head) {
    return null;
  }
  if (head.status === "halted" || head.halted) {
    return "halted";
  }
  return head.session.present ? null : "no-session";
}

/** A live account whose trading is off: the dry run works and says so, a real send is refused. */
export function tradingOff(head: AccountHead | null): boolean {
  return head !== null && head.environment === "LIVE" && !head.live_enabled && blockOf(head) === null;
}

export interface SubmitGate {
  enabled: boolean;
  /** What to do, when it is off. */
  reason: string;
}

export function submitGate(ui: TicketUi, head: AccountHead | null): SubmitGate {
  const block = blockOf(head);
  if (block === "halted") {
    return { enabled: false, reason: "The account is halted, so Submit is off. Resume it at the PC first." };
  }
  if (block === "no-session") {
    return { enabled: false, reason: "The account has no session, so Submit is off. Sign in at the PC first." };
  }
  if (head === null) {
    return { enabled: false, reason: "Submit is off until the account has loaded." };
  }
  if (ui.sending) {
    return { enabled: false, reason: "Sending..." };
  }
  if (ui.dry.phase === "running") {
    return { enabled: false, reason: "The dry run is running." };
  }
  if (!dryIsCurrent(ui)) {
    return { enabled: false, reason: "Run the dry run first. Submit stays off until it passes for exactly these values." };
  }
  if (!ui.dry.answer?.dry_run.would_submit) {
    return { enabled: false, reason: "The dry run did not pass, so nothing would be sent. Fix what is marked Failed, then run it again." };
  }
  return { enabled: true, reason: "The dry run passed for these values. Submit asks you to confirm before anything is sent." };
}

/** The instrument a typed symbol names exactly, among the search results. */
export function exactMatch(found: readonly Instrument[], symbol: string): Instrument | null {
  const text = symbol.trim().toUpperCase();
  return found.find((instrument) => instrument.symbol === text) ?? null;
}

/** The open order a LIMIT order becomes once the venue has it; a MARKET order or a repeat adds nothing to the book, and
 * nor does one the venue already gave another state: the next read of the open orders says how it stands. */
export function openOrderOf(fields: Fields, clientOrderId: string, answer: SubmitAnswer): OpenOrder | null {
  if (fields.type !== "LIMIT" || answer.result.duplicate || !["NEW", "PENDING"].includes(answer.result.status)) {
    return null;
  }
  return {
    client_order_id: clientOrderId,
    venue_order_id: answer.result.venue_order_id,
    symbol: fields.symbol,
    side: fields.side,
    type: "LIMIT",
    qty: fields.qty,
    filled_qty: "0",
    limit_price: fields.limit_price,
    status: answer.result.status,
    updated_at: answer.audit.at,
  };
}

export function ordersAfterSend(orders: readonly OpenOrder[], added: OpenOrder | null): OpenOrder[] {
  return added && !orders.some((order) => order.client_order_id === added.client_order_id) ? [added, ...orders] : [...orders];
}

export function ordersAfterCancel(orders: readonly OpenOrder[], clientOrderId: string): OpenOrder[] {
  return orders.filter((order) => order.client_order_id !== clientOrderId);
}

/** What arrived while the ticket was open: the orders that filled, and whether the account was halted from elsewhere. */
export interface TicketLive {
  fills: AccountFill[];
  haltedFromElsewhere: boolean;
}

export const NO_LIVE: TicketLive = { fills: [], haltedFromElsewhere: false };

export function liveAfter(live: TicketLive, event: OrdersEvent): TicketLive {
  if (event.type === "order_filled") {
    return live.fills.some((fill) => fill.fill_id === event.fill.fill_id) ? live : { ...live, fills: [...live.fills, event.fill] };
  }
  return event.head.halted || event.head.status === "halted" ? { ...live, haltedFromElsewhere: true } : live;
}

export function ordersAfterEvent(orders: readonly OpenOrder[], event: OrdersEvent): OpenOrder[] {
  return event.type === "order_filled" ? ordersAfterCancel(orders, event.client_order_id) : [...orders];
}
