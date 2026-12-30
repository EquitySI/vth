import { act, cleanup, configure, fireEvent, render, screen, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ordersApi } from "../src/api/connectors";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import type { ErrorView } from "../src/design/contract/common";
import type { OpenOrder } from "../src/design/contract/connectors";
import type { AuditLine, DryRunAnswer, OrderDraft } from "../src/design/contract/orders";
import { UpdatingMark } from "../src/design/primitives";
import { translate } from "../src/i18n/translate";
import { firstOrderId } from "../src/pages/Connectors";
import { OrderTicket } from "../src/screens/order-ticket/OrderTicket";
import { createOpenOrders } from "../src/screens/order-ticket/openOrders";
import { initialTicket, ticketReducer, toDraft, type TicketAction, type TicketUi } from "../src/screens/order-ticket/ticket";

// The order ticket shows what became of an order (FINAL-7303). Every id, order and figure is made up, and nothing
// reaches a venue.

vi.setConfig({ testTimeout: 30_000 });
configure({ asyncUtilTimeout: 5_000 });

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
/** Every way a send can end, and whether "New order" then gives the next number: when the order was taken, or when the
 * service says that the id belongs to another order. */
const ENDS: [way: string, end: (id: string) => TicketAction, next: boolean][] = [
  ["the venue took it", answered(false), true],
  ["the service knew it already", answered(true), true],
  ["the connection was lost", () => refusal("NETWORK"), false],
  ["it took too long", () => refusal("TIMEOUT"), false],
  ["its result is unknown", () => refusal("ORDER_UNKNOWN"), false],
  ["a check of the service refused it", () => refusal("ORDER_CONSTRAINT"), false],
  ["the venue refused it", () => refusal("ORDER_REJECTED"), false],
  ["the id was used for another order", () => refusal("ORDER_DUPLICATE"), true],
];

describe("TKT-R1 one id for one order", () => {
  it("1,000 tickets that open in the same moment have 1,000 ids, each with the UTC day and the number 1", () => {
    const at = "2026-12-30T10:00:00.000Z";
    const ids = Array.from({ length: 1_000 }, () => firstOrderId(at));
    expect(new Set(ids).size).toBe(1_000);
    expect(ids.filter((id) => !/^ui-20261230-[0-9a-f]{12}-1$/.test(id))).toEqual([]);
  });

  it.each(ENDS)("when %s, the same order goes out again under the same id", (_way, end, next) => {
    const id = firstOrderId("2026-12-30T10:00:00.000Z");
    const first = send(initialTicket({ ...ORDER, client_order_id: id }));
    expect(first.id).toBe(id);
    const ended = ticketReducer(first.ui, end(id));
    expect(send(ended).id).toBe(id);
    // A person asks for another order: the ticket itself never takes a new id.
    const another = ticketReducer(ended, { type: "another" });
    expect(another.clientOrderId).toBe(next ? id.replace(/-1$/, "-2") : id);
  });
});

// -- TKT-R2: an old read is dropped ----------------------------------------------------------------------------------

const row = (id: string, over: Partial<OpenOrder> = {}): OpenOrder => ({
  client_order_id: id, venue_order_id: null, symbol: "AAA", side: "SELL", type: "LIMIT", qty: "100", filled_qty: "0", limit_price: "10.00", status: "NEW", updated_at: "2026-12-30T09:00:00Z", ...over,
});
const without = (id: string) => (list: OpenOrder[]) => list.filter((order) => order.client_order_id !== id);
const nothing = (list: OpenOrder[]) => list;

/** What happens to the open orders, in order: `ends` settles the read that began first of those still on their way, and
 * `newest ends` the one that began last. */
type Step = "begins" | "ends" | "newest ends" | "breaks" | "cancelled" | "sent" | "refused";
const ORDERS_OF_EVENTS: [what: string, steps: Step[], rows: string[], missed: boolean][] = [
  ["a read that ends before the cancel is answered changes the rows, and the cancel takes its row", ["begins", "ends", "cancelled"], ["b"], false],
  ["a read from before the answer to a cancel does not bring the row back", ["begins", "cancelled", "ends"], ["b"], false],
  ["a read from before the answer to a send does not take the new row away", ["begins", "sent", "ends"], ["new", "a", "b"], false],
  ["a read from before a refusal or a lost answer is dropped too", ["begins", "refused", "ends"], ["a", "b"], false],
  ["a read between two answers is dropped", ["sent", "begins", "cancelled", "ends"], ["new", "b"], false],
  ["a read that began after the last answer is taken", ["cancelled", "begins", "ends"], ["read"], false],
  ["the old read ends after the new one: the new one stays", ["begins", "cancelled", "begins", "newest ends", "ends"], ["read"], false],
  ["an old read that fails says nothing", ["begins", "cancelled", "breaks"], ["b"], false],
  ["a new read that fails keeps the rows and says so", ["cancelled", "begins", "breaks"], ["b"], true],
];

describe("TKT-R2 an old read is dropped", () => {
  beforeEach(() => void vi.useFakeTimers({ now: new Date("2026-12-30T10:00:00.000Z") }));
  afterEach(() => void vi.useRealTimers());
  const tick = (ms = 0) => vi.advanceTimersByTimeAsync(ms);

  it.each(ORDERS_OF_EVENTS)("%s", async (_what, steps, rows, missed) => {
    const reads: { answers: number; settle: (orders: OpenOrder[]) => void; fail: (error: Error) => void }[] = [];
    let answers = 0;
    const load = () => new Promise<OpenOrder[]>((settle, fail) => void reads.push({ answers, settle, fail }));
    const store = createOpenOrders({ load, now: () => new Date().toISOString() });
    store.start();
    reads.shift()?.settle([row("a"), row("b")]);
    await tick();
    for (const step of steps) {
      const read = step === "newest ends" ? reads.pop() : step === "ends" || step === "breaks" ? reads.shift() : undefined;
      if (step === "begins") {
        const before = reads.length;
        await tick(60_000);
        expect(reads.length).toBe(before + 1);
      } else if (step === "ends" || step === "newest ends") {
        // What the venue listed as the read began: the rows of before, or one row that only the newest read has.
        read?.settle(read.answers === answers && answers > 0 ? [row("read")] : [row("a"), row("b")]);
      } else if (step === "breaks") {
        read?.fail(new Error("made up"));
      } else {
        answers += 1;
        store.answered(step === "cancelled" ? without("a") : step === "sent" ? (list) => [row("new"), ...list] : nothing);
      }
      await tick();
    }
    expect(store.view().state.data?.map((order) => order.client_order_id)).toEqual(rows);
    expect(store.view().missed).toBe(missed);
    store.stop();
  });
});

// -- the ticket on a fake PC and a test clock ------------------------------------------------------------------------

const KEY = "fake:main";
const ID = "ui-20261230-0123456789ab-1";
const START = "2026-12-30T10:00:05.000Z";
const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });
const INSTRUMENT = { symbol: "BTCUSDT", base: "BTC", quote: "USDT", kind: "spot", market: "spot", tick_size: "0.01", step_size: "0.00001", min_qty: "0.00001", max_qty: "9000", min_notional: "5" };
const ACCOUNT = {
  key: KEY, connector: "fake", account: "main", environment: "SANDBOX", version: 1, fields: [], session: { present: true, expires_at: null }, pending: null, authenticated_at: "2026-12-30T08:00:00Z",
  live_enabled: false, max_order_value: "50", max_orders_per_day: 20, max_notional_per_day: "500", caps_currency: "USDT", created_at: "2026-12-30T08:00:00Z", updated_at: "2026-12-30T08:00:00Z", halted: false, strategy: null,
};
const result = (live: boolean, over: Record<string, unknown> = {}) => ({
  key: KEY, environment: "SANDBOX", dry_run: !live, would_submit: true, request: {}, duplicate: false, problems: [],
  risk: { ok: true, cap: "50", currency: "USDT", order_value: "48.00", price: "96000.00", price_source: "limit", quote: null, checks: [{ name: "order_id", ok: true, detail: "made up" }] },
  ack: live ? { client_order_id: "ui", venue_order_id: "V-1", status: "NEW", submitted_at: START, warnings: [], duplicate: false } : null, ...over,
});
const acknowledged = (status: string) => ok(result(true, { ack: { client_order_id: "ui", venue_order_id: "V-1", status, submitted_at: START, warnings: [], duplicate: false } }));
/** The dry run of an order whose id the service has used: the check `order_id` fails with this. */
const usedId = (code: string) =>
  ok(result(false, { would_submit: false, risk: { ...result(false).risk, ok: false, checks: [{ name: "order_id", ok: false, detail: `${code}: made up` }] } }));

interface Pc {
  calls: { at: number; argv: string[]; stdin: string | undefined }[];
  account: typeof ACCOUNT & Record<string, unknown>;
  orders: () => Envelope | Promise<Envelope>;
  instruments: () => Envelope;
  dry: () => Envelope;
  send: () => Envelope | Promise<Envelope>;
  cancel: () => Envelope;
}
let pc: Pc;
const words = (argv: string[]) => argv.slice(0, 2).join(" ");
const calls = (command: string, since = 0) => pc.calls.slice(since).filter((call) => words(call.argv) === command);
const sends = () => pc.calls.filter((call) => call.argv.includes("--live") || words(call.argv) === "connectors cancel");
const idOf = (call: { stdin: string | undefined } | undefined) => (JSON.parse(call?.stdin ?? "{}") as { client_order_id?: string }).client_order_id;
const transport: Transport = {
  async run(argv, stdin) {
    pc.calls.push({ at: Date.now(), argv, stdin });
    switch (words(argv)) {
      case "connectors list":
        return ok({ connectors: [{ id: "fake", name: "Fake venue", version: "1", description: "", fields: [], auth_steps: [], capabilities: { environments: ["SANDBOX"], order_types: ["MARKET", "LIMIT"] } }], venues: [] });
      case "connectors accounts":
        return ok({ accounts: [pc.account] });
      case "connectors orders":
        return pc.orders();
      case "connectors instruments":
        return pc.instruments();
      case "connectors submit":
        return argv.includes("--live") ? pc.send() : pc.dry();
      case "connectors cancel":
        return pc.cancel();
      default:
        return fail("UNEXPECTED", argv.join(" "));
    }
  },
  stream: () => ({ done: new Promise<Envelope>(() => undefined), cancel: () => undefined }),
};
const lists = (...orders: OpenOrder[]) => () => ok({ key: KEY, open_orders: orders, history: [] });

const run = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));
function show(visibility: "visible" | "hidden") {
  Object.defineProperty(document, "visibilityState", { configurable: true, get: () => visibility });
  act(() => void document.dispatchEvent(new Event("visibilitychange")));
}
async function open(partial: Partial<Pc> = {}) {
  pc = {
    calls: [], account: ACCOUNT, orders: lists(row("o-1")), instruments: () => ok({ instruments: [INSTRUMENT] }), dry: () => ok(result(false)), send: () => ok(result(true)),
    cancel: () => ok({ action: "cancel", key: KEY, canceled: true, client_order_id: "o-1" }), ...partial,
  };
  render(
    <MemoryRouter>
      <UpdatingMark />
      <OrderTicket api={ordersApi} accountKey={KEY} now={() => new Date().toISOString()} initial={{ ...ORDER, symbol: "BTCUSDT", qty: "0.0005", limit_price: "96000.00", client_order_id: ID }} />
    </MemoryRouter>,
  );
  await run(10);
}
const press = async (name: string | RegExp) => {
  fireEvent.click(screen.getByRole("button", { name }));
  await run(0);
};
const type = async (label: string, value: string) => {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
  await run(0);
};
const theId = () => (screen.getByLabelText("Client order id") as HTMLInputElement).value;
const dryRun = () => press("Run dry run");
async function submit() {
  await dryRun();
  await press("Submit order");
  fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Send test order" }));
  await run(0);
}
async function cancel(id = "o-1") {
  await press(new RegExp(`^Cancel .*${id}`));
  fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Cancel order" }));
  await run(0);
}
/** The seconds after `at` at which the open orders were read. */
const readAt = (since: number, at: number) => calls("connectors orders", since).map((call) => (call.at - at) / 1000);
const table = () => within(screen.getByRole("table", { name: "Open orders" }));

beforeEach(() => {
  vi.useFakeTimers({ now: new Date(START) });
  setTransport(transport);
  show("visible");
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("the open orders are read again", () => {
  const ways: [string, Partial<Pc>, () => Promise<void>][] = [
    ["a send that was taken", {}, submit],
    ["a send that was refused", { send: () => fail("ORDER_REJECTED", "made up") }, submit],
    ["a send whose answer did not arrive", { send: () => Promise.reject(new Error("made up")) }, submit],
    ["a cancel", {}, cancel],
    ["a cancel that was refused", { cancel: () => fail("ORDER_UNKNOWN", "made up") }, cancel],
  ];
  it.each(ways)("2, 5 and 10 s after the answer to %s, then every 60 s", async (_way, partial, act_) => {
    await open(partial);
    await run(20_000);
    await act_();
    const [since, at] = [pc.calls.length, Date.now()];
    await run(185_000);
    expect(readAt(since, at)).toEqual([2, 5, 10, 60, 120, 180]);
  });

  it("every 60 s before anything was sent, and the ticket sends nothing by itself", async () => {
    await open();
    const at = Date.parse(START);
    expect(readAt(0, at)).toEqual([0]);
    await run(600_000);
    expect(readAt(0, at)).toEqual([0, 60, 120, 180, 240, 300, 360, 420, 480, 540, 600]);
    expect(sends()).toEqual([]);
  });

  it("a send or a cancel without an answer is not sent again, however long the ticket is open", async () => {
    await open({ send: () => Promise.reject(new Error("made up")) });
    await submit();
    await run(600_000);
    expect(sends()).toHaveLength(1);
  });

  it("not while the page is hidden, and at once when it is visible again and one was due", async () => {
    await open();
    await submit();
    const [since, at] = [pc.calls.length, Date.now()];
    show("hidden");
    await run(30_000);
    expect(readAt(since, at)).toEqual([]);
    show("visible");
    await run(0);
    expect(readAt(since, at)).toEqual([30]);
    show("hidden");
    await run(10_000);
    show("visible");
    await run(0);
    expect(readAt(since, at)).toEqual([30]);
    await run(21_000);
    expect(readAt(since, at)).toEqual([30, 60]);
  });

  it("not for an account without a session", async () => {
    await open({ account: { ...ACCOUNT, session: { present: false, expires_at: null } } });
    const since = pc.calls.length;
    await run(300_000);
    expect(calls("connectors orders", since)).toEqual([]);
  });

  it("one at a time, and the rows stay until the new ones are in", async () => {
    await open();
    let answer: (envelope: Envelope) => void = () => undefined;
    pc.orders = () => new Promise((resolve) => (answer = resolve));
    const since = pc.calls.length;
    await run(130_000);
    expect(calls("connectors orders", since)).toHaveLength(1);
    expect(table().getByText("o-1")).toBeInTheDocument();
    expect(screen.queryByText("Updating")).toBeNull();
    pc.orders = lists(row("o-2"));
    answer(ok({ key: KEY, open_orders: [row("o-2")], history: [] }));
    await run(0);
    expect(table().getByText("o-2")).toBeInTheDocument();
    expect(table().queryByText("o-1")).toBeNull();
  });

  it("a read that fails keeps the rows and says so with the time of the last good one, read out once", async () => {
    await open();
    pc.orders = () => fail("NETWORK", "made up");
    await run(125_000);
    expect(table().getByText("o-1")).toBeInTheDocument();
    expect(screen.getByText("Could not update. Showing 10:00:05 UTC").closest("[role=status]")).not.toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
    pc.orders = lists(row("o-1"));
    await run(60_000);
    expect(screen.queryByText(/Could not update/)).toBeNull();
  });

  it("a first read that failed offers Try again, and a later read fills the card by itself", async () => {
    await open({ orders: () => fail("NETWORK", "made up") });
    expect(screen.getByText("The open orders did not load")).toBeInTheDocument();
    pc.orders = lists(row("o-1"));
    await run(60_000);
    expect(table().getByText("o-1")).toBeInTheDocument();
  });

  it("the question before a cancel stays open while the rows change", async () => {
    await open();
    await press(/^Cancel .*o-1/);
    pc.orders = lists();
    await run(61_000);
    expect(within(screen.getByRole("dialog")).getByText("o-1")).toBeInTheDocument();
    expect(sends()).toEqual([]);
  });
});

describe("the card of a sent order follows the open orders", () => {
  const link = () => screen.getByRole("link", { name: "See Orders for the result." });
  const status = () => within(screen.getByText("Test order sent").parentElement?.parentElement as HTMLElement);

  it("shows how much is filled while the order is open, and then only that it is not", async () => {
    await open();
    pc.orders = lists(row(ID, { symbol: "BTCUSDT", qty: "0.0005", filled_qty: "0.0002", status: "PARTIALLY_FILLED" }));
    await submit();
    await run(2_000);
    expect(status().getByText("Partly filled")).toBeInTheDocument();
    expect(status().getByText("0.0002 of 0.0005")).toBeInTheDocument();
    expect(screen.queryByText("No longer open.")).toBeNull();
    pc.orders = lists();
    await run(3_000);
    expect(screen.getByText("No longer open.")).toBeInTheDocument();
    expect(link()).toHaveAttribute("href", `/trading/orders?account=${encodeURIComponent(KEY)}&symbol=${ID}`);
    expect(screen.queryByText(/^Filled$/)).toBeNull();
  });

  it("never says Filled from the acknowledgement of the venue, and nothing about the result while no read came", async () => {
    await open({ send: () => acknowledged("FILLED") });
    pc.orders = () => fail("NETWORK", "made up");
    await submit();
    await run(30_000);
    expect(status().getByText("Sent")).toBeInTheDocument();
    expect(screen.queryByText("No longer open.")).toBeNull();
    pc.orders = lists();
    await run(31_000);
    expect(screen.getByText("No longer open.")).toBeInTheDocument();
    expect(screen.queryByText(/^Filled$/)).toBeNull();
  });
});

describe("the symbol search ends", () => {
  const NO_LIST = "This venue gives no list of symbols. Type the whole symbol; the dry run checks it.";

  it("a venue without a list says so and is not asked again, and the dry run works", async () => {
    await open({ instruments: () => fail("CONNECTOR_CONFIG", "made up") });
    expect(screen.getByText(NO_LIST)).toBeInTheDocument();
    expect(screen.queryByText("Searching...")).toBeNull();
    const since = pc.calls.length;
    await type("Symbol", "ETHUSDT");
    await run(5_000);
    expect(calls("connectors instruments", since)).toEqual([]);
    expect(screen.getByText(NO_LIST)).toBeInTheDocument();
    await dryRun();
    expect(screen.getByText("It passed for exactly these values. Nothing was sent.")).toBeInTheDocument();
  });

  it("any other error shows its text and Try again, and the dry run works", async () => {
    await open({ instruments: () => fail("VENUE_UNAVAILABLE", "the venue did not answer") });
    expect(screen.getByText("the venue did not answer")).toBeInTheDocument();
    expect(screen.queryByText("Searching...")).toBeNull();
    await dryRun();
    expect(screen.getByText("It passed for exactly these values. Nothing was sent.")).toBeInTheDocument();
    pc.instruments = () => ok({ instruments: [INSTRUMENT] });
    await press("Try again");
    expect(screen.queryByText("the venue did not answer")).toBeNull();
    expect(screen.queryByText("Searching...")).toBeNull();
  });

  it("a lost connection ends the search too", async () => {
    await open({
      instruments: () => {
        throw new Error("made up");
      },
    });
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(screen.queryByText("Searching...")).toBeNull();
  });
});

describe("the id of the next order", () => {
  const NEXT = ID.replace(/-1$/, "-2");

  it("New order takes the next number, and so does an edit after the order was taken", async () => {
    await open();
    await submit();
    expect(idOf(sends()[0])).toBe(ID);
    await type("Quantity", "0.0006");
    expect(theId()).toBe(NEXT);
    await submit();
    expect(idOf(sends()[1])).toBe(NEXT);
    await press("New order");
    expect(theId()).toBe(ID.replace(/-1$/, "-3"));
  });

  it("an edit after a cancel that followed a taken order starts a new order too", async () => {
    await open();
    await submit();
    await cancel();
    await type("Quantity", "0.0006");
    expect(theId()).toBe(NEXT);
  });

  it.each([
    ["a refusal", () => fail("ORDER_REJECTED", "made up"), "ORDER_DUPLICATE", false],
    ["a lost answer", () => Promise.reject(new Error("made up")), "ORDER_DUPLICATE", true],
    ["a result nobody knows", () => fail("ORDER_UNKNOWN", "made up"), "ORDER_UNKNOWN", true],
  ])("after %s an edit keeps the id, and once the service says it is used the ticket offers New order", async (_way, send, code, lost) => {
    await open({ send });
    await submit();
    await type("Quantity", "0.0006");
    expect(theId()).toBe(ID);
    expect(screen.queryByText("This order id is already used")).toBeNull();
    pc.dry = () => usedId(code);
    await dryRun();
    expect(theId()).toBe(ID);
    const notice = within(screen.getByText("This order id is already used").closest("[role=status]") as HTMLElement);
    expect(notice.queryByText(/Look at Orders first/) !== null).toBe(lost);
    pc.dry = () => ok(result(false));
    fireEvent.click(notice.getByRole("button", { name: "New order" }));
    await run(0);
    expect(theId()).toBe(NEXT);
    expect(screen.queryByText("This order id is already used")).toBeNull();
  });

  it("the same order after a lost answer is never offered a new id", async () => {
    await open({ send: () => Promise.reject(new Error("made up")) });
    await submit();
    pc.dry = () => usedId("ORDER_UNKNOWN");
    await dryRun();
    expect(screen.queryByRole("button", { name: "New order" })).toBeNull();
    expect(theId()).toBe(ID);
  });
});

// -- a lost answer is not a refusal (FINAL-7409) -----------------------------------------------------------------------

/** Every code that ends a send or a cancel, and whether it is a definite refusal (`NOT_PLACED`, rule SEND-R9). */
const CODES: [code: string, refused: boolean][] = [
  ...["ORDER_REJECTED", "ORDER_CONSTRAINT"].map((code): [string, boolean] => [code, true]),
  ...[
    // A connector can raise each of these after its request has left (tests/logic/test_before_send_rules.py, SEND-R5).
    "CONNECTOR_ERROR", "CONNECTOR_NOT_FOUND", "CONNECTOR_ENVIRONMENT_UNAVAILABLE", "CONNECTOR_CONFIG", "CONNECTOR_AUTH_REQUIRED", "CONNECTOR_AUTH_FAILED",
    "CONNECTOR_CHALLENGE_EXPIRED", "CONNECTOR_RATE_LIMITED", "CONNECTOR_HALTED", "ORDER_DUPLICATE", "ORDER_UNKNOWN", "VENUE_UNAVAILABLE", "CANCELLED",
    // Not proved to come only before the send; then those of the command line and of the page; then ones that nobody knows.
    "CONNECTOR_SEND_JOURNAL_MISSING", "LIVE_SESSION_DEMO_ONLY", "CONFIG_ERROR", "INTERNAL", "TIMEOUT", "NETWORK", "ERROR", "ORDER_REJECTED_LATER", "order_rejected", "",
  ].map((code): [string, boolean] => [code, false]),
];
const UNKNOWN_SEND = ["Result unknown", "The order may be at the venue. Look at Orders before you send again."] as const;
const UNKNOWN_CANCEL = ["The result of the cancel is not known", "The order may still be open at the venue."] as const;

describe("only a definite answer is called a refusal", () => {
  /** The notice with this title, and that it is a warning and not an error. */
  const warning = (title: string) => {
    const notice = screen.getByText(title).closest("[data-tone]") as HTMLElement;
    expect(notice.dataset.tone).toBe("warning");
    expect(notice).toHaveAttribute("role", "status");
    return within(notice);
  };

  it("a send whose connection ends shows Result unknown and not refused", async () => {
    await open({ send: () => Promise.reject(new Error("made up")) });
    await submit();
    expect(warning("Result unknown").getByText("The order may be at the venue. Look at Orders before you send again.")).toBeInTheDocument();
    expect(screen.queryByText(/refused/i)).toBeNull();
  });

  it("the table has every code of the service, and the definite ones are its own", () => {
    const connectors = join(__dirname, "../../vector_trading/connectors");
    const source = ["errors.py", "send_journal.py"].map((file) => readFileSync(join(connectors, file), "utf-8")).join("\n");
    const codes = [...source.matchAll(/^ {4}code(?:: ClassVar\[str\])? = "(\w+)"/gm)].map((match) => match[1]);
    expect(codes).toHaveLength(16);
    expect(codes.filter((code) => !CODES.some(([known]) => known === code))).toEqual([]);
    const definite = /^NOT_PLACED: Final = frozenset\(\{(.*)\}\)/m.exec(source)?.[1] ?? "";
    expect(definite.match(/\w+/g)?.sort()).toEqual(CODES.filter(([, refused]) => refused).map(([code]) => code).sort());
  });

  /** The card of a code: an error that says refused, or a warning that never does. Nothing goes out a second time. */
  const judge = (refusedTitle: string, [title, text]: readonly [string, string], refused: boolean) => {
    if (refused) {
      expect(screen.getByText(refusedTitle).closest("[role=alert]")).not.toBeNull();
      expect(screen.queryByText(title)).toBeNull();
    } else {
      expect(warning(title).getByText(text)).toBeInTheDocument();
      expect(screen.queryByText(/refused|not cancelled/i)).toBeNull();
      expect(screen.queryByRole("alert")).toBeNull();
    }
    expect(sends()).toHaveLength(1);
  };

  it.each(CODES)("a send that ends with '%s': refused is %s, and the id stays", async (code, refused) => {
    await open({ send: () => fail(code, "made up words") });
    await submit();
    judge(`The order was refused: ${code}`, UNKNOWN_SEND, refused);
    expect(theId()).toBe(ID);
    const link = screen.queryByRole("link", { name: "Open it in Orders" });
    expect(link?.getAttribute("href")).toBe(refused ? undefined : `/trading/orders?account=${encodeURIComponent(KEY)}&symbol=${ID}`);
    expect(screen.queryByText("made up words") !== null).toBe(code !== "NETWORK");
  });

  it.each(CODES)("a cancel that ends with '%s': refused is %s", async (code, refused) => {
    await open({ cancel: () => fail(code, "made up words") });
    await cancel();
    judge(`The order was not cancelled: ${code}`, UNKNOWN_CANCEL, refused);
  });

  it.each<[string, () => Envelope | Promise<Envelope>]>([
    ["nothing", () => ({ ok: true, schema: "vt.ok.v1" })],
    ["no acknowledgement", () => ok(result(true, { ack: null }))],
    ["another document", () => ok({ made: "up" })],
    ["an error without a code", () => ({ ok: false, schema: "vt.error.v1" })],
    ["no document at all", () => Promise.reject(new SyntaxError("Unexpected token '<'"))],
  ])("an answer to a send that holds %s cannot be read: Result unknown", async (_what, send) => {
    await open({ send });
    await submit();
    judge("", UNKNOWN_SEND, false);
  });

  it("after a lost cancel the state of the order is the one read after it, and nothing is cancelled again", async () => {
    await open({ cancel: () => fail("VENUE_UNAVAILABLE", "made up") });
    await cancel();
    const card = () => warning(UNKNOWN_CANCEL[0]);
    expect(card().queryByText("Status")).toBeNull();
    await run(2_000);
    expect(card().getByText("Open")).toBeInTheDocument();
    expect(card().getByText("0 of 100")).toBeInTheDocument();
    pc.orders = lists();
    await run(3_000);
    expect(card().getByText("No longer open.")).toBeInTheDocument();
    expect(card().getByRole("link", { name: "See Orders for the result." })).toHaveAttribute("href", `/trading/orders?account=${encodeURIComponent(KEY)}&symbol=o-1`);
    await run(600_000);
    expect(sends()).toHaveLength(1);
  });

  it("a failed dry run is not a send: it never says Result unknown", async () => {
    await open({ dry: () => fail("VENUE_UNAVAILABLE", "made up") });
    await dryRun();
    expect(screen.queryByText(UNKNOWN_SEND[0])).toBeNull();
    expect(sends()).toEqual([]);
  });

  it.each([...UNKNOWN_SEND, ...UNKNOWN_CANCEL])("'%s' has its Vietnamese", (words) => {
    expect(translate(words, "vi")).not.toBe(words);
    expect(translate(words, "vi")).not.toMatch(/từ chối/);
  });
});
