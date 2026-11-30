import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { Instrument, OrderResult, Risk } from "../../api/connectors";
import { setTransport, type Envelope, type Transport } from "../../api/transport";
import { I18nProvider, LOCALE_KEY, type Locale } from "../../lib/i18n";
import { en } from "../../locales/en";
import { vi as viMessages } from "../../locales/vi";
import { OrderTicket } from "./OrderTicket";

const BTC: Instrument = {
  symbol: "BTCUSDT", base: "BTC", quote: "USDT", kind: "spot", market: "spot",
  tick_size: "0.01", step_size: "0.001", min_qty: "0.001", max_qty: "1000", min_notional: "10",
};
const ETH: Instrument = { ...BTC, symbol: "ETHUSDT", base: "ETH", step_size: "0.01", min_qty: "0.01" };

interface Call { argv: string[]; stdin?: string; resolve: (e: Envelope) => void }
let calls: Call[] = [];
const transport: Transport = {
  run(argv, stdin) {
    if (argv[1] === "instruments") return Promise.resolve({ ok: true, schema: "x", data: { instruments: [BTC, ETH] } });
    return new Promise<Envelope>((resolve) => { calls.push({ argv, stdin, resolve }); });
  },
  stream() { throw new Error("no streams here"); },
};

const check = (name: string, ok: boolean, detail = "") => ({ name, ok, detail });
const RISK: Risk = {
  ok: true, cap: "1000", currency: "USDT", order_value: "310.0005", price: "31000.05", price_source: "ask",
  quote: { bid: "30999.95", ask: "31000.05", at: "2026-11-30T00:00:00Z" },
  checks: [check("halt", true), check("valuation", true, "valued at 31000.05 (ask)")],
};
const result = (order: unknown, risk: Partial<Risk> = {}, over: Partial<OrderResult> = {}): Envelope => ({
  ok: true, schema: "vt.connectors.order.v1",
  data: {
    key: "fake:a", environment: "SANDBOX", dry_run: true, would_submit: risk.ok ?? true, request: order,
    risk: { ...RISK, ...risk }, problems: [], ack: null, duplicate: false, ...over,
  },
});
const failed = (message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code: "CONNECTOR_CONFIG", message } });

function mount(locale: Locale = "en", accountKey = "fake:a") {
  localStorage.setItem(LOCALE_KEY, locale);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const ui = (key: string) => (
    <QueryClientProvider client={qc}><I18nProvider><OrderTicket accountKey={key} account="a" orderTypes={["MARKET", "LIMIT"]} /></I18nProvider></QueryClientProvider>
  );
  const view = render(ui(accountKey));
  return { ...view, switchTo: (key: string) => view.rerender(ui(key)) };
}

const ticket = () => screen.getByRole("region", { name: en["connectors.orderTicket"] });
const sendButton = () => within(ticket()).getByRole("button", { name: en["connectors.sendLiveMore"] });

async function fill(symbol = "BTCUSDT", qty = "0.01") {
  await screen.findByRole("option", { name: symbol });
  fireEvent.change(screen.getByLabelText(en["connectors.symbol"]), { target: { value: symbol } });
  fireEvent.change(screen.getByLabelText(en["connectors.quantity"]), { target: { value: qty } });
}

/** Clicks Dry run and returns the call it made. */
async function dryRun(): Promise<Call> {
  const before = calls.length;
  fireEvent.click(within(ticket()).getByRole("button", { name: en["connectors.dryRun"] }));
  await act(async () => {});
  expect(calls).toHaveLength(before + 1);
  return calls.at(-1)!;
}
const answer = async (call: Call, envelope: Envelope) => act(async () => call.resolve(envelope));

describe("order ticket: the service's valuation", () => {
  beforeEach(() => { calls = []; setTransport(transport); });
  afterEach(() => { localStorage.clear(); setTransport(null); });

  it("asks for no reference price and sends none", async () => {
    mount();
    await fill();
    expect(screen.queryByLabelText(/reference price/i)).toBeNull();
    const call = await dryRun();
    expect(call.argv).toEqual(["connectors", "submit", "fake:a", "--order", "-", "--json"]);
    expect(JSON.parse(call.stdin!)).not.toHaveProperty("reference_price");
  });

  it("shows value, price, source, currency, cap and touch exactly as the service wrote them", async () => {
    mount();
    await fill();
    const call = await dryRun();
    await answer(call, result(JSON.parse(call.stdin!), { order_value: "310.000500000000000000001", price: "31000.0500000000000000001" }));
    expect(screen.getByTestId("order-value")).toHaveTextContent("310.000500000000000000001 USDT");
    expect(screen.getByTestId("order-price")).toHaveTextContent("31000.0500000000000000001 USDT");
    expect(screen.getByTestId("price-source")).toHaveTextContent(en["connectors.source.ask"]);
    expect(screen.getByTestId("risk-currency")).toHaveTextContent("USDT");
    expect(screen.getByTestId("risk-cap")).toHaveTextContent("1000 USDT");
    expect(screen.getByTestId("risk-quote")).toHaveTextContent("bid 30999.95 · ask 31000.05 · at 2026-11-30T00:00:00Z");
    expect(sendButton()).toBeEnabled();
  });

  it("shows nothing it was not given: null or missing keys read as none, and no currency is guessed", async () => {
    mount();
    await fill();
    const call = await dryRun();
    const bare = { ok: false, checks: [check("caps_currency", false, "no caps_currency is set")] } as Risk;
    await act(async () => call.resolve({ ok: true, schema: "x", data: { ...(result(JSON.parse(call.stdin!)).data as object), would_submit: false, risk: bare } }));
    expect(screen.getByTestId("order-value")).toHaveTextContent(en["connectors.valueNone"]);
    expect(screen.getByTestId("order-price")).toHaveTextContent(en["connectors.valueNone"]);
    expect(screen.getByTestId("price-source")).toHaveTextContent(en["connectors.valueNone"]);
    expect(screen.getByTestId("risk-currency")).toHaveTextContent(en["connectors.capsCurrencyNone"]);
    expect(screen.queryByTestId("risk-quote")).toBeNull();
    expect(within(ticket()).getByLabelText(en["connectors.valuationLabel"])).not.toHaveTextContent("USDT");
    expect(screen.getByTestId("caps-currency-reason")).toHaveTextContent(en["connectors.capsCurrencyMissing"]);
    expect(sendButton()).toBeDisabled();
  });

  it.each(["unsupported", "missing", "symbol", "inverted", "stale", "inexact"] as const)("names valuation reason %s", async (reason) => {
    mount();
    await fill();
    const call = await dryRun();
    await answer(call, result(JSON.parse(call.stdin!), {
      ok: false, order_value: null, price: null, price_source: null,
      checks: [check("valuation", false, `no trusted price: ${reason}`)],
    }));
    expect(screen.getByTestId("valuation-reason")).toHaveTextContent(en[`connectors.valuation.${reason}`]);
    expect(screen.getByTestId("order-value")).toHaveTextContent(en["connectors.valueNone"]);
    expect(sendButton()).toBeDisabled();
  });

  it("shows an unknown valuation detail as the service wrote it", async () => {
    mount();
    await fill();
    const call = await dryRun();
    await answer(call, result(JSON.parse(call.stdin!), { ok: false, checks: [check("valuation", false, "no trusted price: inexact (a cap sum would need rounding)")] }));
    expect(screen.getByTestId("valuation-reason")).toHaveTextContent(en["connectors.valuation.inexact"]);
    const other = await (async () => {
      fireEvent.change(screen.getByLabelText(en["connectors.quantity"]), { target: { value: "0.02" } });
      return dryRun();
    })();
    await answer(other, result(JSON.parse(other.stdin!), { ok: false, checks: [check("valuation", false, "something new")] }));
    expect(screen.getByTestId("valuation-reason")).toHaveTextContent("something new");
  });

  it("explains a symbol quoted in another currency than the caps", async () => {
    mount();
    await fill();
    const call = await dryRun();
    await answer(call, result(JSON.parse(call.stdin!), { ok: false, currency: "USD", checks: [check("caps_currency", false, "BTCUSDT is quoted in USDT; the caps are in USD")] }));
    expect(screen.getByTestId("caps-currency-reason")).toHaveTextContent(en["connectors.capsCurrencyOther"].replace("{currency}", "USD"));
    expect(screen.getByTestId("order-value")).toHaveTextContent("310.0005 USD");
    expect(sendButton()).toBeDisabled();
  });

  it("does not value a MARKET or LIMIT order locally: the min notional is the service's check", async () => {
    mount();
    await fill("BTCUSDT", "0.001");
    expect(ticket()).not.toHaveTextContent(/minimum notional/);
    fireEvent.change(screen.getByLabelText(en["connectors.type"]), { target: { value: "LIMIT" } });
    fireEvent.change(screen.getByLabelText(en["connectors.limitPrice"]), { target: { value: "1" } });
    expect(ticket()).not.toHaveTextContent(/minimum notional/);
    const call = await dryRun();
    expect(JSON.parse(call.stdin!)).toMatchObject({ type: "LIMIT", limit_price: "1", qty: "0.001" });
  });
});

describe("order ticket: no stale result", () => {
  beforeEach(() => { calls = []; setTransport(transport); });
  afterEach(() => { localStorage.clear(); setTransport(null); });

  it.each([
    ["symbol", () => fireEvent.change(screen.getByLabelText(en["connectors.symbol"]), { target: { value: "ETHUSDT" } })],
    ["side", () => fireEvent.change(screen.getByLabelText(en["connectors.side"]), { target: { value: "SELL" } })],
    ["type", () => fireEvent.change(screen.getByLabelText(en["connectors.type"]), { target: { value: "LIMIT" } })],
    ["qty", () => fireEvent.change(screen.getByLabelText(en["connectors.quantity"]), { target: { value: "0.02" } })],
  ])("drops the result when the %s changes", async (_name, edit) => {
    mount();
    await fill();
    const call = await dryRun();
    await answer(call, result(JSON.parse(call.stdin!)));
    expect(screen.getByTestId("order-value")).toBeInTheDocument();
    edit();
    expect(screen.queryByTestId("order-value")).toBeNull();
    expect(sendButton()).toBeDisabled();
  });

  it("drops the result when the limit price changes", async () => {
    mount();
    await fill();
    fireEvent.change(screen.getByLabelText(en["connectors.type"]), { target: { value: "LIMIT" } });
    fireEvent.change(screen.getByLabelText(en["connectors.limitPrice"]), { target: { value: "30000" } });
    const call = await dryRun();
    await answer(call, result(JSON.parse(call.stdin!), { price_source: "limit" }));
    expect(screen.getByTestId("price-source")).toHaveTextContent(en["connectors.source.limit"]);
    fireEvent.change(screen.getByLabelText(en["connectors.limitPrice"]), { target: { value: "30001" } });
    expect(screen.queryByTestId("order-value")).toBeNull();
    expect(sendButton()).toBeDisabled();
  });

  it("ignores an answer that arrives after the ticket changed", async () => {
    mount();
    await fill();
    const slow = await dryRun();
    fireEvent.change(screen.getByLabelText(en["connectors.quantity"]), { target: { value: "0.02" } });
    await answer(slow, result(JSON.parse(slow.stdin!)));
    expect(screen.queryByTestId("order-value")).toBeNull();
    expect(sendButton()).toBeDisabled();
  });

  it("ignores a slower earlier answer after a later failed one", async () => {
    mount();
    await fill();
    const first = await dryRun();
    fireEvent.change(screen.getByLabelText(en["connectors.quantity"]), { target: { value: "0.02" } });
    const second = await dryRun();
    await answer(second, failed("the venue is down"));
    expect(await screen.findByText("the venue is down")).toBeInTheDocument();
    await answer(first, result(JSON.parse(first.stdin!)));
    expect(screen.queryByTestId("order-value")).toBeNull();
    expect(sendButton()).toBeDisabled();
  });

  it("ignores a slower earlier answer for the same ticket after a later failed one", async () => {
    mount();
    await fill();
    const first = await dryRun();
    fireEvent.change(screen.getByLabelText(en["connectors.quantity"]), { target: { value: "0.02" } });
    fireEvent.change(screen.getByLabelText(en["connectors.quantity"]), { target: { value: "0.01" } });
    const second = await dryRun();
    expect(second.stdin).toBe(first.stdin);
    await answer(second, failed("the venue is down"));
    await answer(first, result(JSON.parse(first.stdin!)));
    expect(screen.queryByTestId("order-value")).toBeNull();
    expect(sendButton()).toBeDisabled();
  });

  it("ignores an answer for a ticket that was edited away and back", async () => {
    mount();
    await fill();
    const slow = await dryRun();
    fireEvent.change(screen.getByLabelText(en["connectors.quantity"]), { target: { value: "0.02" } });
    fireEvent.change(screen.getByLabelText(en["connectors.quantity"]), { target: { value: "0.01" } });
    await answer(slow, result(JSON.parse(slow.stdin!)));
    expect(screen.queryByTestId("order-value")).toBeNull();
    expect(sendButton()).toBeDisabled();
  });

  it("clears an earlier result when a new dry run of the same ticket fails", async () => {
    mount();
    await fill();
    const ok = await dryRun();
    await answer(ok, result(JSON.parse(ok.stdin!)));
    const bad = await dryRun();
    expect(screen.queryByTestId("order-value")).toBeNull();
    await answer(bad, failed("boom"));
    expect(screen.queryByTestId("order-value")).toBeNull();
    expect(sendButton()).toBeDisabled();
  });

  it("starts clean for another account", async () => {
    const view = mount();
    await fill();
    const call = await dryRun();
    await answer(call, result(JSON.parse(call.stdin!)));
    view.switchTo("fake:b");
    expect(screen.queryByTestId("order-value")).toBeNull();
    expect(sendButton()).toBeDisabled();
  });

  it("sends live exactly the order the dry run checked, once", async () => {
    mount();
    await fill();
    const call = await dryRun();
    const order = JSON.parse(call.stdin!);
    await answer(call, result(order));
    fireEvent.click(sendButton());
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByTestId("order-value")).toHaveTextContent("310.0005 USDT");
    const send = within(dialog).getByRole("button", { name: en["connectors.sendLive"] });
    expect(send).toBeDisabled();
    fireEvent.change(within(dialog).getByLabelText(en["connectors.accountName"]), { target: { value: "a" } });
    fireEvent.click(send);
    await act(async () => {});
    const live = calls.at(-1)!;
    expect(live.argv).toEqual(["connectors", "submit", "fake:a", "--order", "-", "--live", "--json"]);
    expect(live.stdin).toBe(call.stdin);
    expect(send).toBeDisabled();
    await answer(live, result(order, {}, { dry_run: false, ack: { client_order_id: order.client_order_id, status: "FILLED", submitted_at: "t", warnings: [], duplicate: false } }));
    expect(screen.getByText("FILLED")).toBeInTheDocument();
    expect(sendButton()).toBeDisabled();
    expect(calls).toHaveLength(2);
  });
});

describe("order ticket: Vietnamese", () => {
  beforeEach(() => { calls = []; setTransport(transport); });
  afterEach(() => { localStorage.clear(); setTransport(null); });

  it("names the valuation and its reason in Vietnamese", async () => {
    mount("vi");
    await screen.findByRole("option", { name: "BTCUSDT" });
    fireEvent.change(screen.getByLabelText(viMessages["connectors.symbol"]), { target: { value: "BTCUSDT" } });
    fireEvent.change(screen.getByLabelText(viMessages["connectors.quantity"]), { target: { value: "0.01" } });
    fireEvent.click(screen.getByRole("button", { name: viMessages["connectors.dryRun"] }));
    await act(async () => {});
    const call = calls.at(-1)!;
    await answer(call, result(JSON.parse(call.stdin!), { ok: false, checks: [check("valuation", false, "no trusted price: stale")] }));
    expect(screen.getByText(viMessages["connectors.orderValue"])).toBeInTheDocument();
    expect(screen.getByTestId("valuation-reason")).toHaveTextContent(viMessages["connectors.valuation.stale"]);
    expect(screen.getByTestId("price-source")).toHaveTextContent(viMessages["connectors.source.ask"]);
  });
});
