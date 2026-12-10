import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { checkOrder, driftOf, enableAccount, haltAccount, haltApi, type Instrument, submitOrder, watchAccounts } from "./connectors";
import { setTransport, type Envelope, type Transport } from "./transport";

let calls: { argv: string[]; stdin?: string }[] = [];
const transport: Transport = {
  async run(argv, stdin): Promise<Envelope> {
    calls.push({ argv, stdin });
    return { ok: true, schema: "x", data: {} };
  },
  stream() { throw new Error("no streams here"); },
};

const BTC: Instrument = {
  symbol: "BTCUSDT", base: "BTC", quote: "USDT", kind: "spot", market: "spot",
  tick_size: "0.01", step_size: "0.001", min_qty: "0.001", max_qty: "1000", min_notional: "10",
};

describe("connectors api", () => {
  beforeEach(() => { calls = []; setTransport(transport); });
  afterEach(() => setTransport(null));

  it("checkOrder values no order: MARKET and LIMIT below the min notional pass locally", () => {
    expect(checkOrder(BTC, "MARKET", "0.001", "")).toEqual([]);
    expect(checkOrder(BTC, "LIMIT", "0.001", "1")).toEqual([]);
  });

  it("checkOrder keeps the checks that need no price", () => {
    expect(checkOrder(BTC, "MARKET", "0.0015", "").map((p) => p.message)).toEqual(["quantity must be a multiple of 0.001"]);
    expect(checkOrder(BTC, "LIMIT", "0.001", "1.001").map((p) => p.message)).toEqual(["price must be a multiple of 0.01"]);
    expect(checkOrder(BTC, "LIMIT", "0.001", "").map((p) => p.message)).toEqual(["a limit order needs a positive price"]);
    expect(checkOrder(BTC, "MARKET", "2000", "").map((p) => p.message)).toEqual(["quantity is above the maximum 1000"]);
  });

  it("submitOrder passes no price of its own", async () => {
    const order = { client_order_id: "c", symbol: "BTCUSDT", side: "BUY" as const, type: "MARKET" as const, qty: "0.01" };
    await submitOrder("fake:a", order, false);
    await submitOrder("fake:a", order, true);
    expect(calls.map((c) => c.argv)).toEqual([
      ["connectors", "submit", "fake:a", "--order", "-", "--json"],
      ["connectors", "submit", "fake:a", "--order", "-", "--live", "--json"],
    ]);
    expect(calls[0]!.stdin).toBe(JSON.stringify(order));
  });

  it("enableAccount sends each value as one --name=value argument", async () => {
    await enableAccount("fake:a", "1000.10", "USDT", false);
    await enableAccount("fake:a", "7", "VND", true);
    expect(calls.map((c) => c.argv)).toEqual([
      ["connectors", "enable", "fake:a", "--max-order-value=1000.10", "--caps-currency=USDT", "--json"],
      ["connectors", "enable", "fake:a", "--max-order-value=7", "--caps-currency=VND", "--live", "--i-understand-live-risk", "--json"],
    ]);
  });

  it("enableAccount refuses a value that is not a decimal or a currency, before any call", () => {
    for (const cap of ["", "-1", "1e3", "--live", "1,5", " 1"]) expect(() => enableAccount("fake:a", cap, "USDT", false)).toThrow();
    for (const currency of ["", "usdt", "U", "--live", "USD T", "ABCDEFGHIJK", "US-D"]) expect(() => enableAccount("fake:a", "1", currency, false)).toThrow();
    expect(calls).toEqual([]);
  });

  it("haltAccount keeps a typed reason in one argument", async () => {
    await haltAccount("fake:a", "--yes --live");
    await haltAccount("fake:a");
    expect(calls.map((c) => c.argv)).toEqual([
      ["connectors", "halt", "fake:a", "--reason=--yes --live", "--json"],
      ["connectors", "halt", "fake:a", "--json"],
    ]);
  });

  it("driftOf leaves what it does not know as null with its reason, never 0", () => {
    expect(driftOf({ audit_found: false })).toBeNull();
    expect(driftOf({ audit_found: true, alert: { state: "ok" }, summary: { orders: 3, sent: 2, arrival_slippage_bps: { weighted_bps: 1.5 } }, fills: { fill_rate: 0.5 } })).toEqual({
      alert: "ok", weighted_bps: 1.5, fill_rate: 0.5, orders: 3, sent: 2, reason: null,
    });
    const unknown = driftOf({ audit_found: true, summary: { orders: 1, sent: 0 }, fills: { fill_rate: null, reason: "no fills yet" } });
    expect(unknown).toMatchObject({ alert: "unknown", weighted_bps: null, fill_rate: null, reason: "no fills yet" });
  });

  it("haltApi.halt makes exactly one halt call, with the key as one argument and no --live", async () => {
    const answers: Transport = {
      async run(argv, stdin): Promise<Envelope> {
        calls.push({ argv, stdin });
        if (argv[1] === "halt") return { ok: true, schema: "x", data: { action: "halt", key: "fake:a", account: null } };
        if (argv[1] === "list") return { ok: true, schema: "x", data: { connectors: [], venues: [] } };
        return { ok: true, schema: "x", data: { accounts: [] } };
      },
      stream() { throw new Error("no streams here"); },
    };
    setTransport(answers);
    await haltApi.halt("fake:a").catch(() => undefined);
    const halts = calls.filter((c) => c.argv[1] === "halt");
    expect(halts.map((c) => c.argv.filter((word) => word !== "--json"))).toEqual([["connectors", "halt", "fake:a"]]);
    expect(calls.some((c) => c.argv.includes("--live") || c.argv[1] === "resume")).toBe(false);
  });

  it("watchAccounts reads the PC's account list only, and stops when told", async () => {
    let now = 0;
    const seen: string[] = [];
    const watching: Transport = {
      async run(argv): Promise<Envelope> {
        calls.push({ argv });
        return { ok: true, schema: "x", data: { accounts: [] } };
      },
      stream() { throw new Error("no streams here"); },
    };
    setTransport(watching);
    const stop = watchAccounts((row) => seen.push(row.key), 5);
    await new Promise((resolve) => setTimeout(resolve, 40));
    stop();
    now = calls.length;
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(calls.length).toBe(now);
    expect(calls.every((c) => c.argv[0] === "connectors" && c.argv[1] === "accounts")).toBe(true);
    expect(seen).toEqual([]);
  });
});
