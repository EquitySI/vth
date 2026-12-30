import { describe, expect, it } from "vitest";
import type { ErrorView } from "../src/design/contract/common";
import type { AuditLine, DryRunAnswer, OrderDraft } from "../src/design/contract/orders";
import { firstOrderId } from "../src/pages/Connectors";
import { initialTicket, ticketReducer, toDraft, type TicketAction, type TicketUi } from "../src/screens/order-ticket/ticket";

// The order ticket shows what became of an order (FINAL-7303). Every id, order and figure is made up, and nothing
// reaches a venue.

// -- TKT-R1: one id for one order ------------------------------------------------------------------------------------

const ORDER: Omit<OrderDraft, "client_order_id"> = { symbol: "AAA", side: "SELL", type: "LIMIT", qty: "100", limit_price: "10.00" };
const auditOf = (id: string, dryRun: boolean): AuditLine => ({
  action: "submit", client_order_id: id, at: "2026-12-30T10:00:00Z", dry_run: dryRun, sent: !dryRun, order_value: "1000", currency: "USDT", price_source: "limit", file: "connectors/fake-main.orders.jsonl",
});
const passed = (id: string): DryRunAnswer => ({
  dry_run: { would_submit: true, problems: [], risk: { ok: true, currency: "USDT", cap: "5000", order_value: "1000", price_source: "limit", checks: [] } },
  audit: auditOf(id, true),
});
const refusal = (code: string): TicketAction => ({
  type: "refused",
  error: { code, message: "made up", problems: [], retryable: false, command: "connectors submit" } satisfies ErrorView,
});

/** Runs the dry run of what is written, asks and confirms: the id that goes out, and the ticket while it waits. */
function send(ui: TicketUi): { id: string; ui: TicketUi } {
  let next = ticketReducer(ui, { type: "dryRun" });
  next = ticketReducer(next, { type: "dryRunDone", request: next.dry.request, answer: passed(next.clientOrderId) });
  next = ticketReducer(ticketReducer(next, { type: "ask" }), { type: "send" });
  expect(next.sending).toEqual({ kind: "submit" });
  return { id: toDraft(next).client_order_id, ui: next };
}

const answered = (duplicate: boolean) => (id: string): TicketAction => ({
  type: "sent",
  answer: { result: { status: "NEW", duplicate, venue_order_id: "V-1" }, audit: auditOf(id, false) },
});
/** Every way a send can end. Only the first two are an answer of the venue to this order. */
const ENDS: [way: string, end: (id: string) => TicketAction, taken: boolean][] = [
  ["the venue took it", answered(false), true],
  ["the service knew it already", answered(true), true],
  ["the connection was lost", () => refusal("NETWORK"), false],
  ["it took too long", () => refusal("TIMEOUT"), false],
  ["its result is unknown", () => refusal("ORDER_UNKNOWN"), false],
  ["a check of the service refused it", () => refusal("ORDER_CONSTRAINT"), false],
  ["the venue refused it", () => refusal("ORDER_REJECTED"), false],
  ["the id was used for another order", () => refusal("ORDER_DUPLICATE"), false],
];

describe("TKT-R1 one id for one order", () => {
  it("1,000 tickets that open in the same moment have 1,000 ids, each with the UTC day and the number 1", () => {
    const at = "2026-12-30T10:00:00.000Z";
    const ids = Array.from({ length: 1_000 }, () => firstOrderId(at));
    expect(new Set(ids).size).toBe(1_000);
    expect(ids.filter((id) => !/^ui-20261230-[0-9a-f]{12}-1$/.test(id))).toEqual([]);
  });

  it.each(ENDS)("when %s, the same order goes out again under the same id", (_way, end, taken) => {
    const id = firstOrderId("2026-12-30T10:00:00.000Z");
    const first = send(initialTicket({ ...ORDER, client_order_id: id }));
    expect(first.id).toBe(id);
    const ended = ticketReducer(first.ui, end(id));
    expect(send(ended).id).toBe(id);
    // "New order" gives the next number once the order was taken, and nothing before that.
    const another = ticketReducer(ended, { type: "another" });
    expect(another.clientOrderId).toBe(taken ? id.replace(/-1$/, "-2") : id);
  });
});
