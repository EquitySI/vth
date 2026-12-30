import type { LogEntry, LogNames, LogRowKind } from "../../design/contract/trading";
import { EMPTY, formatDateTime } from "../shared/format";
import { withCurrency } from "../trading-shared/words";

// The words of the Logs view (Spec 16 section 18.43): the kind, who did it and the line, made from the fields of a row. A
// row shows no file name and no line number: the PC's files are not on the screen.

/** What a row is shown as. Two rows read other than the PC's own kind: a cancel that came back with an error was refused,
 * and an order "refused" with no error is an order id sent a second time, which the PC answered with the first order. */
export type ShownKind = LogRowKind | "repeat";

export function shownKind(row: Pick<LogEntry, "kind" | "error">): ShownKind {
  if (row.kind === "cancel" && row.error !== null) {
    return "refused";
  }
  return row.kind === "refused" && row.error === null ? "repeat" : row.kind;
}

/** The kinds in the order of the filter. */
export const LOG_KINDS: readonly ShownKind[] = ["sent", "dry_run", "refused", "repeat", "cancel", "halt", "resume", "enable", "disable", "sign_in", "switch"];

export const KIND_WORD: Record<ShownKind, string> = {
  sent: "Order sent",
  dry_run: "Dry run",
  refused: "Refused",
  repeat: "Repeated",
  cancel: "Cancel",
  halt: "Halt",
  resume: "Resume",
  enable: "Enabled",
  disable: "Disabled",
  sign_in: "Sign-in",
  switch: "Version switch",
};

/** What a price source says in a line: "at the ask". */
export const SOURCE_WORD: Record<NonNullable<LogEntry["price_source"]>, string> = {
  limit: "limit price",
  bid: "bid",
  ask: "ask",
  reference_price: "reference price",
};

/** What a price source is called in a row's details. */
export const PRICE_WORD: Record<NonNullable<LogEntry["price_source"]>, string> = {
  limit: "Limit price",
  bid: "Bid",
  ask: "Ask",
  reference_price: "Reference price",
};

/** Who did it: "You" for the person at the PC, the bot's name, the device's name from Devices, "Live session", "Export",
 * and "-" for a row written before the trail kept its actor. A bot or a device that is no longer listed shows as such. */
export function whoOf(actor: string | null, names: LogNames): string {
  if (actor === null) {
    return EMPTY;
  }
  if (actor === "user") {
    return "You";
  }
  if (actor === "live") {
    return "Live session";
  }
  if (actor === "export") {
    return "Export";
  }
  if (actor.startsWith("bot:")) {
    const id = actor.slice("bot:".length);
    return names.bots[id] ?? (id === "unknown" ? "Unknown agent" : id);
  }
  if (actor.startsWith("device:")) {
    return names.devices[actor.slice("device:".length)] ?? "Unknown device";
  }
  return actor;
}

/** The line in words: "Buy BTCUSDT, 116.82 USDT at the ask", "Halted: drift alert". The error code of a refused row
 * is not in it (the row shows it beside the line). */
export function lineOf(row: LogEntry): string {
  const shown = shownKind(row);
  switch (row.kind) {
    case "sent":
    case "dry_run":
    case "refused": {
      if (!row.side || !row.symbol) {
        return shown === "sent" ? "Order sent" : shown === "dry_run" ? "Dry run" : shown === "repeat" ? "Already sent: not sent again" : "Order refused";
      }
      const head = `${row.side === "BUY" ? "Buy" : "Sell"} ${row.symbol}`;
      if (shown === "repeat") {
        return `${head}, already sent: not sent again`;
      }
      if (!row.order_value) {
        return head;
      }
      const value = `${head}, ${withCurrency(row.order_value, row.currency)}`;
      return row.price_source ? `${value} at the ${SOURCE_WORD[row.price_source]}` : value;
    }
    case "cancel":
      if (shown === "refused") {
        const what = row.client_order_id ? `Order ${row.client_order_id} was not cancelled` : "The order was not cancelled";
        return row.error === "ORDER_REJECTED" ? `${what}: the venue refused, as it does for an order that has filled or ended` : what;
      }
      return row.client_order_id ? `Cancelled order ${row.client_order_id}` : "Cancelled an order";
    case "halt":
      return row.reason ? `Halted: ${row.reason}` : "Halted";
    case "resume":
      return "Resumed";
    case "enable":
      return "Trading turned on";
    case "disable":
      return "Trading turned off";
    case "sign_in":
      return "Signed in to the venue";
    case "switch": {
      const change = row.change;
      if (!change || change.action === "unassign" || !change.strategy || change.version === null) {
        return "No version from now on";
      }
      const from = `${formatDateTime(change.effective_from)} UTC`;
      return change.action === "rollback" ? `Rolled back to ${change.strategy}@${change.version} from ${from}` : `${change.strategy}@${change.version} from ${from}`;
    }
  }
}
