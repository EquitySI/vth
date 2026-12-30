import { afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  accountReads,
  answerOf,
  announceHalted,
  lastOrderOf,
  onHaltedAnswer,
  ordersOf,
  sumByCurrency,
  sumDecimals,
  tradingApi,
  type AuditRow,
} from "../src/api/trading";
import type { Fill, OrderState, UnknownOrder } from "../src/api/connectors";
import { setTransport, type Envelope, type Transport } from "../src/api/transport";
import type { AccountHead } from "../src/design/contract/connectors";
import { NOT_GIVEN, pnlTone, reasonWords, signed, wholeSums } from "../src/screens/trading-shared/words";

// Live trading's reads and the money path under them, on recorded answers only: nothing reaches a venue, and the only
// connectors named are the bundled `fake` and `fake-otp`.

describe("sumDecimals", () => {
  it("adds decimal strings exactly: 0.1 and 0.2 are 0.3", () => {
    expect(sumDecimals(["0.1", "0.2"])).toBe("0.3");
    expect(sumDecimals(["0.1", "0.7", "0.2"])).toBe("1.0");
  });

  it("keeps the largest scale of its inputs", () => {
    expect(sumDecimals(["1", "2"])).toBe("3");
    expect(sumDecimals(["1.50", "2.5"])).toBe("4.00");
    expect(sumDecimals(["529.32", "0.001"])).toBe("529.321");
  });

  it("is exact past what a float holds", () => {
    expect(sumDecimals(["9007199254740993", "1"])).toBe("9007199254740994");
    expect(sumDecimals(["0.000000000000000001", "0.000000000000000002"])).toBe("0.000000000000000003");
    expect(sumDecimals(["120000000", "0.5"])).toBe("120000000.5");
  });

  it("handles signs, and a zero has no sign", () => {
    expect(sumDecimals(["-0.5", "0.25"])).toBe("-0.25");
    expect(sumDecimals(["-1.5", "1.5"])).toBe("0.0");
    expect(sumDecimals(["-2", "1"])).toBe("-1");
  });

  it("is zero for no values, and refuses a value that is not a decimal", () => {
    expect(sumDecimals([])).toBe("0");
    for (const bad of ["", "1e3", "1,5", "abc", " 1", "1.", ".5", "--1"]) {
      expect(() => sumDecimals(["1", bad])).toThrow(RangeError);
    }
  });
});

describe("sumByCurrency", () => {
  const rows = [
    { equity: "529.32", currency: "USDT" },
    { equity: "120000000", currency: "VND" },
    { equity: "0.1", currency: "USDT" },
    { equity: null, currency: "USDT" },
    { equity: "5", currency: null },
  ];

  it("gives one figure per currency and never adds two currencies", () => {
    expect(
      sumByCurrency(rows, (row) => row.equity, (row) => row.currency),
    ).toEqual([
      { currency: "USDT", total: "529.42" },
      { currency: "VND", total: "120000000" },
    ]);
  });

  it("is empty when no row has both a value and a currency", () => {
    expect(sumByCurrency([{ v: null, c: "USDT" }], (row) => row.v, (row) => row.c)).toEqual([]);
  });
});

// -- the order audit and the fills of one account ---------------------------------------------------------------------

const KEY = "fake:main";
const HEAD: AccountHead = {
  key: KEY,
  connector: "fake",
  account: "main",
  environment: "SANDBOX",
  status: "live",
  live_enabled: true,
  halted: false,
  caps_currency: "USD",
  max_order_value: "1000",
  max_orders_per_day: 10,
  max_notional_per_day: "5000",
  session: { present: true, expires_at: null },
  authenticated_at: null,
  updated_at: "2026-12-08T06:00:00Z",
  strategy: null,
  can_halt: true,
  connector_name: "Fake",
};

const request = (id: string, extra: Partial<NonNullable<AuditRow["request"]>> = {}): NonNullable<AuditRow["request"]> => ({
  client_order_id: id,
  symbol: "BTCUSDT",
  side: "BUY",
  type: "MARKET",
  qty: "0.3",
  limit_price: null,
  ...extra,
});
const submit = (id: string, at: string, over: Partial<AuditRow> = {}): AuditRow => ({
  at,
  action: "submit",
  client_order_id: id,
  dry_run: false,
  sent: true,
  request: request(id),
  result: { client_order_id: id, status: "NEW", submitted_at: at },
  ...over,
});
const cancelRow = (id: string, at: string, over: Partial<AuditRow> = {}): AuditRow => ({
  at,
  action: "cancel",
  client_order_id: id,
  dry_run: false,
  sent: true,
  request: null,
  result: { key: KEY, client_order_id: id, canceled: true },
  ...over,
});
const fill = (id: string, qty: string, at: string, price = "100"): Fill => ({
  fill_id: `${id}-${at}`,
  client_order_id: id,
  symbol: "BTCUSDT",
  side: "BUY",
  qty,
  price,
  fee: "0",
  fee_currency: "USDT",
  at,
});
const venueOrder = (id: string, over: Partial<OrderState> = {}): OrderState => ({
  client_order_id: id,
  symbol: "ETHUSDT",
  side: "SELL",
  type: "LIMIT",
  qty: "2",
  filled_qty: "0.5",
  limit_price: "3000",
  avg_fill_price: null,
  status: "PARTIALLY_FILLED",
  updated_at: "2026-12-08T07:00:00Z",
  ...over,
});

describe("the orders of an account", () => {
  const T1 = "2026-12-08T06:00:00Z";
  const T2 = "2026-12-08T06:10:00Z";
  const T3 = "2026-12-08T06:20:00Z";

  it("an order is FILLED when its fills add up to its quantity, with the fills' sum as its filled quantity", () => {
    const rows = ordersOf(KEY, [], [submit("a", T1)], [fill("a", "0.1", T2), fill("a", "0.2", T3, "101")]);
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ account: KEY, client_order_id: "a", status: "FILLED", filled_qty: "0.3", open: false, updated_at: T3 });
  });

  it("fills that do not add up to the quantity leave the audit's own status", () => {
    const [row] = ordersOf(KEY, [], [submit("a", T1)], [fill("a", "0.1", T2)]);
    expect(row).toMatchObject({ status: "NEW", filled_qty: "0.1", open: false });
  });

  it("an order is CANCELED when a sent cancel row names it", () => {
    const [row] = ordersOf(KEY, [], [submit("a", T1), cancelRow("a", T2)], []);
    expect(row).toMatchObject({ status: "CANCELED", updated_at: T2 });
  });

  it("a cancel that was not sent, or that failed, does not cancel an order", () => {
    const refused = cancelRow("a", T2, { sent: false, result: null, error: { code: "CONNECTOR_ACCOUNT_BUSY", message: "busy" } });
    const failed = cancelRow("a", T3, { result: null, error: { code: "CONNECTOR_UNAVAILABLE", message: "down" } });
    const [row] = ordersOf(KEY, [], [submit("a", T1), refused, failed], []);
    expect(row?.status).toBe("NEW");
  });

  it("FILLED wins over CANCELED: what filled stays filled", () => {
    const [row] = ordersOf(KEY, [], [submit("a", T1), cancelRow("a", T3)], [fill("a", "0.3", T2)]);
    expect(row?.status).toBe("FILLED");
  });

  it("UNKNOWN stays UNKNOWN, and a sent order with no answer is UNKNOWN, never a guess", () => {
    const unknown = submit("a", T1, { result: { client_order_id: "a", status: "UNKNOWN", submitted_at: T1 } });
    const silent = submit("b", T2, { result: null, error: { code: "CONNECTOR_INTERRUPTED", message: "interrupted" } });
    const rows = ordersOf(KEY, [], [unknown, silent], []);
    expect(rows.map((row) => [row.client_order_id, row.status])).toEqual([
      ["b", "UNKNOWN"],
      ["a", "UNKNOWN"],
    ]);
  });

  it("a dry run and a refused order are not orders", () => {
    const dry = submit("a", T1, { dry_run: true, sent: false, result: { would_submit: true } });
    const refused = submit("b", T2, { sent: false, result: null, error: { code: "CONNECTOR_RISK_REFUSED", message: "over the cap" } });
    expect(ordersOf(KEY, [], [dry, refused], [])).toEqual([]);
  });

  it("the open orders come first, then the past ones newest first; an open order is not listed twice", () => {
    const history = [submit("old", T1), submit("open1", T2), submit("new", T3)];
    const rows = ordersOf(KEY, [venueOrder("open1")], history, []);
    expect(rows.map((row) => [row.client_order_id, row.open])).toEqual([
      ["open1", true],
      ["new", false],
      ["old", false],
    ]);
    expect(rows[0]).toMatchObject({ symbol: "ETHUSDT", filled_qty: "0.5", status: "PARTIALLY_FILLED", price: "3000" });
  });

  it("the price is the average fill price, else the limit price, else the price of its only fill", () => {
    const both = venueOrder("o1", { avg_fill_price: "2999.5" });
    const limit = venueOrder("o2");
    const none = venueOrder("o3", { limit_price: null });
    const rows = ordersOf(KEY, [both, limit, none], [], []);
    expect(rows.map((row) => row.price)).toEqual(["2999.5", "3000", null]);
    const [past] = ordersOf(KEY, [], [submit("a", T1)], [fill("a", "0.3", T2, "101.5")]);
    expect(past?.price).toBe("101.5");
    const [limited] = ordersOf(KEY, [], [submit("b", T1, { request: request("b", { type: "LIMIT", limit_price: "99" }) })], []);
    expect(limited?.price).toBe("99");
    const [two] = ordersOf(KEY, [], [submit("c", T1)], [fill("c", "0.1", T2, "100"), fill("c", "0.2", T3, "102")]);
    expect(two?.price).toBeNull();
  });

  describe("the orders without a result (`unknown`)", () => {
    const entry = (state: UnknownOrder["state"], over: Partial<UnknownOrder> = {}): UnknownOrder => ({ at: T1, client_order_id: "u", state, symbol: "BTCUSDT", side: "SELL", type: "LIMIT", qty: "0.3", limit_price: "100", ...over });
    const silent = submit("u", T1, { result: null, error: { code: "ORDER_UNKNOWN", message: "made up" } });
    const states: [UnknownOrder["state"], string][] = [
      ["result unknown", "RESULT_UNKNOWN"],
      ["at_venue", "AT_VENUE"],
      ["not_at_venue", "NOT_AT_VENUE"],
      ["day_over", "DAY_OVER"],
      ["by_person", "BY_PERSON"],
    ];

    it.each(states)("%s is the state of its one row, with and without a row of the audit", (state, status) => {
      for (const history of [[], [silent]]) {
        const rows = ordersOf(KEY, [], history, [], [entry(state)]);
        expect(rows).toHaveLength(1);
        expect(rows[0]).toMatchObject({ client_order_id: "u", status, open: false, symbol: "BTCUSDT", qty: "0.3" });
      }
    });

    it.each(states)("%s: the open order wins, with how much is filled", (state) => {
      const rows = ordersOf(KEY, [venueOrder("u")], [silent], [fill("u", "0.5", T2)], [entry(state)]);
      expect(rows.map((row) => [row.client_order_id, row.open, row.status, row.filled_qty])).toEqual([["u", true, "PARTIALLY_FILLED", "0.5"]]);
    });

    it.each(states)("%s: fills that add up to the quantity are FILLED", (state) => {
      expect(ordersOf(KEY, [], [], [fill("u", "0.3", T2)], [entry(state)])[0]).toMatchObject({ status: "FILLED", filled_qty: "0.3", updated_at: T2 });
    });

    it("a part of the fills makes an order at the venue partly filled, and leaves an unknown one unknown", () => {
      const part = [fill("u", "0.1", T2)];
      expect(ordersOf(KEY, [], [], part, [entry("at_venue")])[0]).toMatchObject({ status: "PARTIALLY_FILLED", filled_qty: "0.1" });
      expect(ordersOf(KEY, [], [], part, [entry("result unknown")])[0]).toMatchObject({ status: "RESULT_UNKNOWN", filled_qty: "0.1" });
    });

    it("an order that was settled moves to the time it was settled", () => {
      expect(ordersOf(KEY, [], [silent], [], [entry("at_venue", { settled_at: T3 })])[0]?.updated_at).toBe(T3);
    });

    it("a line that holds only the id is a row that says so and guesses nothing", () => {
      const bare = entry("result unknown", { symbol: null, side: null, type: null, qty: null, limit_price: null });
      expect(ordersOf(KEY, [], [], [], [bare])[0]).toMatchObject({ client_order_id: "u", status: "RESULT_UNKNOWN", bare: true, price: null });
      expect(ordersOf(KEY, [], [], [], [entry("result unknown")])[0]?.bare).toBeUndefined();
    });

    it("a state this page does not know yet is not guessed", () => {
      expect(ordersOf(KEY, [], [], [], [entry("new_word" as UnknownOrder["state"])])[0]?.status).toBe("UNKNOWN");
    });
  });

  it("the last order is the newest sent submit row", () => {
    expect(lastOrderOf([])).toBeNull();
    const dry = submit("z", "2026-12-08T09:00:00Z", { dry_run: true, sent: false });
    expect(lastOrderOf([submit("a", T1), submit("b", T3, { request: request("b", { side: "SELL", symbol: "ETHUSDT" }) }), submit("c", T2), dry])).toEqual({
      at: T3,
      side: "SELL",
      symbol: "ETHUSDT",
    });
  });
});

// -- profit and loss --------------------------------------------------------------------------------------------------

describe("a profit", () => {
  it.each([
    ["500", "+500", "success"], ["1234567.5", "+1,234,567.5", "success"], ["0.000000000001", "+0.000000000001", "success"],
    ["-20.25", "-20.25", "danger"], ["-0.01", "-0.01", "danger"], ["-1000", "-1,000", "danger"], ["0", "0", undefined], ["0.00", "0", undefined], ["-0.0", "0", undefined],
  ])("%s reads %s", (value, text, tone) => {
    expect([signed(value), pnlTone(value)]).toEqual([text, tone]);
  });

  it("sums each currency by itself, and has no sum when a part is missing", () => {
    const sums = (...rows: [string | null, string][]) => wholeSums(rows, ([value]) => ({ value, why: value === null ? "no_mark" : undefined }), ([, unit]) => unit);
    expect(sums(["0.5", "USDT"], ["0.5", "USDT"], ["40000", "VND"])).toEqual([{ currency: "USDT", total: "1" }, { currency: "VND", total: "40000" }]);
    expect(sums(["700", "USDT"], [null, "USDT"], ["100", "VND"])).toEqual([{ currency: "USDT", total: null, why: "no_mark" }, { currency: "VND", total: "100" }]);
    expect(sums(["100", "USDT"], ["-100.0", "USDT"])).toEqual([{ currency: "USDT", total: "0" }]);
    expect(sums()).toEqual([]);
  });

  it("names a reason it does not know, or none at all, as a figure the PC did not give", () => {
    expect(["no_mark", "a_new_reason", "constructor", undefined].map(reasonWords)).toEqual(["The venue gave no price", NOT_GIVEN, NOT_GIVEN, NOT_GIVEN]);
  });
});

// -- the reads -------------------------------------------------------------------------------------------------------

const ok = (data: unknown): Envelope => ({ ok: true, schema: "x", data });
let calls: string[][] = [];
let answers: Record<string, () => Envelope> = {};
const transport: Transport = {
  async run(argv): Promise<Envelope> {
    calls.push(argv);
    const answer = answers[argv.slice(0, 3).join(" ")];
    if (!answer) throw new Error(`no answer for ${argv.join(" ")}`);
    return answer();
  },
  stream() {
    throw new Error("no streams here");
  },
};
const SNAPSHOT = {
  key: KEY,
  account_id: "main",
  environment: "SANDBOX",
  currency: "USD",
  cash: "100.10",
  equity: "250.20",
  buying_power: "100",
  positions: [{ symbol: "BTCUSDT", qty: "0.5", avg_price: "100", market_price: "110", market_value: "55" }],
  at: "2026-12-08T06:00:00Z",
};

describe("accountReads", () => {
  beforeEach(() => {
    calls = [];
    answers = {
      [`connectors account ${KEY}`]: () => ok(SNAPSHOT),
      [`connectors orders ${KEY}`]: () => ok({ open_orders: [venueOrder("o1")], history: [submit("a", "2026-12-08T06:00:00Z")] }),
      [`connectors fills ${KEY}`]: () => ok({ fills: [fill("a", "0.3", "2026-12-08T06:10:00Z")], cursor: null }),
    };
    setTransport(transport);
  });
  afterEach(() => setTransport(null));

  it("never reads an account in status needs_auth: no command goes out", async () => {
    const reads = await accountReads(KEY, undefined, "needs_auth");
    expect(reads).toEqual({ key: KEY, status: "needs_auth", snapshot: null, open_orders: null, history: null, unknown: [], fills: null });
    expect(calls).toEqual([]);
  });

  it("looks the status up from `connectors accounts` when it is not given, and still reads nothing of a needs_auth account", async () => {
    answers["connectors accounts --json"] = () => ok({ accounts: [{ ...HEAD, status: undefined, halted: false, session: { present: false }, version: 1, fields: [], live_enabled: false, created_at: "t", updated_at: "t" }] });
    const reads = await accountReads(KEY);
    expect(reads.status).toBe("needs_auth");
    expect(calls.map((argv) => argv[1])).toEqual(["accounts"]);
  });

  it("reads only the parts a view asks for", async () => {
    await accountReads(KEY, { snapshot: true, orders: false, fills: false }, "live");
    expect(calls.map((argv) => argv.slice(0, 3).join(" "))).toEqual([`connectors account ${KEY}`]);
    calls = [];
    await accountReads(KEY, { snapshot: false, orders: true, fills: true }, "ready");
    expect(calls.map((argv) => argv.slice(0, 3).join(" ")).sort()).toEqual([`connectors fills ${KEY}`, `connectors orders ${KEY}`]);
  });

  it("asks for the trading day only for the view that reads the snapshot and the orders", async () => {
    await accountReads(KEY, { snapshot: true, orders: true, fills: false }, "live");
    expect(calls).toContainEqual(["connectors", "account", KEY, "--day", "--json"]);
    calls = [];
    await accountReads(KEY, { snapshot: true, orders: false, fills: false }, "live");
    expect(calls).toEqual([["connectors", "account", KEY, "--json"]]);
  });

  it.each([
    ["an older vth that does not know the option", (): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code: "USAGE", message: "No such option: --day" } })],
    ["a paired computer that may not use it", (): Envelope => { throw new Error("the gateway failed (403)"); }],
  ])("reads the account without its day from %s, and asks that server once", async (_who, refuse) => {
    setTransport({ ...transport, run: async (argv) => (argv.includes("--day") ? (calls.push(argv), refuse()) : transport.run(argv)) });
    const parts = { snapshot: true, orders: true, fills: false };
    const first = await tradingApi.read(HEAD, parts);
    expect([first.equity, first.day]).toEqual(["250.20", null]);
    await tradingApi.read(HEAD, parts);
    expect(calls.filter((argv) => argv.includes("--day"))).toHaveLength(1);
    expect(calls.filter((argv) => argv[1] === "account")).toHaveLength(3);
  });

  it("a day read that fails for another reason fails, and is not tried without the day", async () => {
    answers[`connectors account ${KEY}`] = () => ({ ok: false, schema: "vt.error.v1", error: { code: "CONNECTOR_UNAVAILABLE", message: "the venue did not answer" } });
    await expect(tradingApi.read(HEAD, { snapshot: true, orders: true, fills: false })).rejects.toMatchObject({ view: { code: "CONNECTOR_UNAVAILABLE" } });
    expect(calls.filter((argv) => argv[1] === "account")).toHaveLength(1);
  });

  it("builds the account's figures, orders and positions from its reads", async () => {
    const reads = await accountReads(KEY, undefined, "live");
    const answer = answerOf(KEY, reads);
    expect(answer.currency).toBe("USD");
    expect(answer.equity).toBe("250.20");
    expect(answer.positions).toEqual([{ account: KEY, symbol: "BTCUSDT", qty: "0.5", avg_price: "100", market_price: "110", market_value: "55" }]);
    expect(answer.orders?.map((row) => [row.client_order_id, row.open, row.status])).toEqual([
      ["o1", true, "PARTIALLY_FILLED"],
      ["a", false, "FILLED"],
    ]);
    expect(answer.last_order).toEqual({ at: "2026-12-08T06:00:00Z", side: "BUY", symbol: "BTCUSDT" });
  });

  it("a read that fails rejects for this account only; another account reads on", async () => {
    answers[`connectors account fake:other`] = () => ok({ ...SNAPSHOT, key: "fake:other" });
    answers[`connectors account ${KEY}`] = () => ({ ok: false, schema: "vt.error.v1", error: { code: "CONNECTOR_UNAVAILABLE", message: "the venue did not answer" } });
    const other = { ...HEAD, key: "fake:other" };
    const results = await Promise.allSettled([
      tradingApi.read(HEAD, { snapshot: true, orders: false, fills: false }),
      tradingApi.read(other, { snapshot: true, orders: false, fills: false }),
    ]);
    expect(results[0]?.status).toBe("rejected");
    expect((results[0] as PromiseRejectedResult).reason.view).toMatchObject({ code: "CONNECTOR_UNAVAILABLE", message: "the venue did not answer" });
    expect(results[1]?.status).toBe("fulfilled");
  });

  it("tradingApi.read of a needs_auth account is empty and sends no command", async () => {
    const answer = await tradingApi.read({ ...HEAD, status: "needs_auth" }, { snapshot: true, orders: true, fills: true });
    expect(answer).toEqual({ currency: null, equity: null, day: null, positions: null, orders: null, last_order: null });
    expect(calls).toEqual([]);
  });

  it("cancel sends one `connectors cancel` with the order's client order id", async () => {
    answers[`connectors cancel ${KEY}`] = () => ok({ key: KEY, client_order_id: "o1", canceled: true });
    await tradingApi.cancel(KEY, "o1");
    expect(calls).toEqual([["connectors", "cancel", KEY, "--client-order-id=o1"]]);
  });
});

describe("a halt answered elsewhere", () => {
  it("reaches every listener once, and stops reaching one that left", () => {
    const heard: string[] = [];
    const stop = onHaltedAnswer((head) => heard.push(head.key));
    announceHalted({ ...HEAD, status: "halted", halted: true, can_halt: false });
    stop();
    announceHalted({ ...HEAD, key: "fake:two" });
    expect(heard).toEqual([KEY]);
  });
});
