import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation, type RouteObject } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { Layout } from "../src/components/Layout";
import { DeviceProvider, type Device } from "../src/design/primitives";
import type { LiveAccount } from "../src/design/contract/overview";
import type { PaletteItem } from "../src/design/contract/palette";
import { I18nBridge } from "../src/i18n";
import { TERMS } from "../src/i18n/terms";
import { translate, traceTranslations } from "../src/i18n/translate";
import { I18nProvider } from "../src/lib/i18n";
import { areaRoutes } from "../src/routes";
import { tradingRoutes } from "../src/routes/trading";
import { tradingApi } from "../src/api/trading";
import { TradingLive } from "../src/screens/trading-live/TradingLive";
import { CommandPalette } from "../src/screens/command-palette/CommandPalette";
import { HaltAccountsContext } from "../src/screens/command-palette/haltAccounts";
import { haltItems } from "../src/screens/command-palette/palette";
import { LiveCard } from "../src/screens/overview/Cards";
import { orderKey } from "../src/screens/trading-orders/model";
import { plainDecimal } from "../src/screens/trading-positions/model";
import { FIXTURE_BOTS_LIST } from "./fixtures/bots";

// Live, Orders and Positions (S-43 to S-45) and Halt in the top bar, on Home and in the palette, on a fake PC that answers
// the `connectors` commands with recorded documents. Only the bundled `fake` and `fake-otp` connectors appear; nothing
// reaches a venue, and no real account, credential or key is read.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

// -- what the PC answers ---------------------------------------------------------------------------------------------

const account = (key: string, environment: "SANDBOX" | "LIVE", over: Record<string, unknown> = {}) => {
  const [connector = "", name = ""] = key.split(":");
  return {
    key, connector, account: name, environment, version: 1, fields: [], session: { present: true, expires_at: null }, pending: null,
    authenticated_at: "2026-12-10T08:00:00Z", live_enabled: true, max_order_value: "50", max_orders_per_day: 20, max_notional_per_day: "500",
    caps_currency: "USD", created_at: "2026-12-09T08:00:00Z", updated_at: "2026-12-10T08:00:00Z", halted: false, strategy: null, ...over,
  };
};

const snapshot = (key: string, currency: string, equity: string, positions: unknown[] = []) => ({
  key, account_id: key.split(":")[1], environment: "LIVE", currency, cash: "1", equity, buying_power: "1", at: "2026-12-10T09:00:00Z", positions,
});
const BTC_POSITION = { symbol: "BTCUSDT", qty: "0.00120", avg_price: "97100.00", market_price: "97350.10", market_value: "116.82" };
const ETH_POSITION = { symbol: "ETHUSDT", qty: "0.05000", avg_price: "3190.00", market_price: "3193.40", market_value: "159.67" };

// The figures of Spec 33 section 10.3, as the PC writes them.
const HELD = { mark_at: "2026-12-10T09:00:00Z", mark_source: "venue", average_source: "venue", unknown: {} };
const BTC_GAIN = { ...BTC_POSITION, ...HELD, notional: "116.82", unrealized_pnl: "0.30012" };
const ETH_LOSS = { ...ETH_POSITION, ...HELD, notional: "159.67", unrealized_pnl: "-20.5" };
const NO_COST = { ...BTC_POSITION, ...HELD, symbol: "VIC", avg_price: "0", notional: "116.82", average_source: null, unrealized_pnl: null, unknown: { unrealized_pnl: "no_average_price", average_source: "no_average_price" } };
const NO_PRICE = { ...BTC_POSITION, symbol: "FPT", market_price: null, market_value: null, average_source: "venue", notional: null, unrealized_pnl: null, mark_at: null, mark_source: null, unknown: { notional: "no_mark", unrealized_pnl: "no_mark", mark_at: "no_mark", mark_source: "no_mark" } };
const day = (total: string | null, why?: string) => ({
  date: "2026-12-10", timezone: "UTC", start: "2026-12-10T00:00:00Z", read_through: "2026-12-10T09:00:01Z", realized_pnl: "0", fees: "0", fees_included: true, total_pnl: total, symbols: [], unknown: why ? { total_pnl: why } : {},
});

const submitRow = (id: string, at: string, over: Record<string, unknown> = {}) => ({
  at, action: "submit", client_order_id: id, dry_run: false, sent: true,
  request: { client_order_id: id, symbol: "BTCUSDT", side: "BUY", type: "MARKET", qty: "0.3", limit_price: null },
  result: { client_order_id: id, status: "NEW", submitted_at: at }, ...over,
});
const cancelRow = (id: string, at: string) => ({
  at, action: "cancel", client_order_id: id, dry_run: false, sent: true, request: null, result: { key: "fake:a", client_order_id: id, canceled: true },
});
const OPEN = { client_order_id: "open-1", venue_order_id: "V1", symbol: "ETHUSDT", side: "SELL", type: "LIMIT", qty: "2", filled_qty: "0.5", limit_price: "3000", avg_fill_price: null, status: "PARTIALLY_FILLED", updated_at: "2026-12-10T09:30:00Z" };
const HISTORY = [
  submitRow("past-filled", "2026-12-10T07:00:00Z"),
  submitRow("past-cancelled", "2026-12-10T07:10:00Z", { request: { client_order_id: "past-cancelled", symbol: "SOLUSDT", side: "BUY", type: "LIMIT", qty: "4", limit_price: "150" } }),
  cancelRow("past-cancelled", "2026-12-10T07:20:00Z"),
  submitRow("past-unknown", "2026-12-10T07:30:00Z", { result: { client_order_id: "past-unknown", status: "UNKNOWN", submitted_at: "2026-12-10T07:30:00Z" } }),
  submitRow("open-1", "2026-12-10T09:00:00Z", { request: { client_order_id: "open-1", symbol: "ETHUSDT", side: "SELL", type: "LIMIT", qty: "2", limit_price: "3000" } }),
  { at: "2026-12-10T08:00:00Z", action: "submit", client_order_id: "dry-1", dry_run: true, sent: false, request: null, result: { would_submit: true } },
];
const FILLS = [
  { fill_id: "f1", client_order_id: "past-filled", symbol: "BTCUSDT", side: "BUY", qty: "0.1", price: "97000", fee: "0", fee_currency: "USD", at: "2026-12-10T07:01:00Z" },
  { fill_id: "f2", client_order_id: "past-filled", symbol: "BTCUSDT", side: "BUY", qty: "0.2", price: "97100", fee: "0", fee_currency: "USD", at: "2026-12-10T07:02:00Z" },
];

/** `connectors positions --by symbol` as the server sums it: BTCUSDT is held in USD by two accounts and in VND by one. */
const BY_SYMBOL = {
  by: "symbol",
  positions: [
    { symbol: "BTCUSDT", currency: "USD", qty: "0.00360", avg_price: "97100.00", market_value: "350.46", accounts: ["fake:a", "fake:c"] },
    { symbol: "BTCUSDT", currency: "VND", qty: "1", avg_price: "100", market_value: null, accounts: ["fake:stopped"] },
    { symbol: "ETHUSDT", currency: "USD", qty: "0.05000", avg_price: "3190.00", market_value: "159.67", accounts: ["fake:a"] },
  ],
  errors: [{ key: "fake:b", code: "CONNECTOR_UNAVAILABLE", message: "fake:b did not answer" }],
};

// -- the fake PC -------------------------------------------------------------------------------------------------------

interface Pc {
  calls: string[][];
  accounts: ReturnType<typeof account>[];
  snapshots: Record<string, () => Envelope>;
  orders: Record<string, () => Envelope>;
  fills: Record<string, () => Envelope>;
  hold: Record<string, () => Promise<void>>;
  cancel: () => Envelope;
  halt: (key: string) => Envelope;
  positions: () => Envelope;
}

const A = account("fake:a", "LIVE");
const B = account("fake:b", "LIVE");
const C = account("fake:c", "LIVE");
const SB = account("fake:sb", "SANDBOX", { live_enabled: false });
const NEEDS = account("fake-otp:desk", "SANDBOX", { session: { present: false, expires_at: null }, live_enabled: false, authenticated_at: null });
const HALTED = account("fake:stopped", "LIVE", { halted: true });

const freshPc = (over: Partial<Pc> = {}): Pc => ({
  calls: [],
  accounts: [A, B, C, SB, NEEDS, HALTED],
  snapshots: {
    "fake:a": () => ok(snapshot("fake:a", "USD", "0.1", [BTC_POSITION, ETH_POSITION])),
    "fake:b": () => ok(snapshot("fake:b", "USD", "0.2")),
    "fake:c": () => ok(snapshot("fake:c", "VND", "120000000", [{ ...BTC_POSITION, symbol: "VIC" }])),
    "fake:sb": () => ok(snapshot("fake:sb", "USD", "999")),
    "fake:stopped": () => ok(snapshot("fake:stopped", "USD", "0")),
  },
  orders: {
    "fake:a": () => ok({ key: "fake:a", open_orders: [OPEN], history: HISTORY }),
    "fake:b": () => ok({ key: "fake:b", open_orders: [], history: [] }),
    "fake:c": () => ok({ key: "fake:c", open_orders: [], history: [] }),
    "fake:sb": () => ok({ key: "fake:sb", open_orders: [], history: [] }),
    "fake:stopped": () => ok({ key: "fake:stopped", open_orders: [], history: [] }),
  },
  fills: {
    "fake:a": () => ok({ key: "fake:a", fills: FILLS, cursor: null }),
    "fake:b": () => ok({ key: "fake:b", fills: [], cursor: null }),
    "fake:c": () => ok({ key: "fake:c", fills: [], cursor: null }),
    "fake:sb": () => ok({ key: "fake:sb", fills: [], cursor: null }),
    "fake:stopped": () => ok({ key: "fake:stopped", fills: [], cursor: null }),
  },
  hold: {},
  cancel: () => ok({ action: "cancel", key: "fake:a", canceled: true, client_order_id: "open-1" }),
  halt: (key) => ok({ action: "halt", key, account: account(key, "LIVE", { halted: true }) }),
  positions: () => ok(BY_SYMBOL),
  ...over,
});

let pc: Pc;
const words = (argv: string[]) => argv.slice(0, 2).join(" ");
const count = (command: string) => pc.calls.filter((argv) => words(argv) === command).length;
const callsOn = (key: string) => pc.calls.filter((argv) => argv[2] === key).map(words);

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    await pc.hold[words(argv)]?.();
    const key = String(argv[2]);
    switch (words(argv)) {
      case "connectors accounts":
        return ok({ accounts: pc.accounts });
      case "connectors list":
        return ok({ connectors: [], venues: [] });
      case "connectors account":
        return pc.snapshots[key]?.() ?? fail("CONNECTOR_UNAVAILABLE", `no snapshot for ${key}`);
      case "connectors orders":
        return pc.orders[key]?.() ?? fail("CONNECTOR_UNAVAILABLE", `no orders for ${key}`);
      case "connectors fills":
        return pc.fills[key]?.() ?? fail("CONNECTOR_UNAVAILABLE", `no fills for ${key}`);
      case "connectors halt":
        return pc.halt(key);
      case "connectors cancel":
        return pc.cancel();
      case "connectors positions":
        return pc.positions();
      case "paper status":
        return fail("PAPER_STORE", "no paper state in this home");
      case "alerts list":
        return ok({ unread: 0, worst: null, newest: null, total: 0, next: null, items: [] });
      case "version":
        return ok({ version: "0.3.0", engine: "x", python: "3" });
      case "bots list":
        return ok(FIXTURE_BOTS_LIST);
      case "chat sessions":
        return argv[2] === "list" ? ok({ items: [] }) : fail("offline", "offline");
      case "bots schedules":
        return argv[2] === "list" ? ok({ items: [] }) : fail("offline", "offline");
      default:
        return fail("UNEXPECTED", argv.join(" "));
    }
  },
  stream() {
    return { cancel() {}, done: Promise.resolve(ok({})) };
  },
};

function Probe() {
  const here = useLocation();
  return (
    <>
      <output data-testid="address">{here.pathname + here.search}</output>
      <Outlet />
    </>
  );
}

const shell = (children: React.ReactNode) => (
  <I18nProvider>
    <I18nBridge>
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{children}</QueryClientProvider>
    </I18nBridge>
  </I18nProvider>
);

const PC: Device = { platform: "pc", widthClass: "tabletWide" };

function open(address: string, partial: Partial<Pc> = {}, device: Device = PC) {
  pc = freshPc(partial);
  setTransport(transport);
  const router = createMemoryRouter([{ element: <Probe />, children: tradingRoutes }], { initialEntries: [address] });
  return render(shell(<DeviceProvider value={device}>{<RouterProvider router={router} />}</DeviceProvider>));
}

const gateOf = () => {
  let release: () => void = () => undefined;
  const held = new Promise<void>((resolve) => (release = resolve));
  return { held: () => held, release };
};

beforeEach(() => {
  localStorage.clear();
  setTransport(transport);
});
afterEach(() => {
  cleanup();
  setTransport(null);
});

const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
// A row's header is its name and what pressing it opens: "fake:a. Open fake:a".
const headerOf = (key: string) => ({ name: new RegExp(`^${key.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\b`) });
const rowOf = (key: string) => screen.getByRole("rowheader", headerOf(key)).closest("tr") as HTMLElement;

// -- Live --------------------------------------------------------------------------------------------------------------

// On the PC `/live` is the Live summary: its Accounts card is the table of every account with its figures and Halt
// (web/tests/live-home.test.tsx has the strip and the other cards).
describe("Live", () => {
  it("draws the loading part with its name on the first read, then every account with its figures", async () => {
    const gate = gateOf();
    open("/live", { hold: { "connectors accounts": gate.held } });
    expect(await screen.findByRole("status", { name: "Loading accounts" })).toBeInTheDocument();
    gate.release();
    await screen.findByRole("rowheader", headerOf("fake:a"));
    expect(screen.queryByRole("status", { name: "Loading accounts" })).toBeNull();
    await waitFor(() => expect(within(rowOf("fake:a")).getByText("0.1 USD")).toBeInTheDocument());
    expect(within(rowOf("fake:c")).getByText("120,000,000 VND")).toBeInTheDocument();
    const accounts = within(screen.getByRole("table", { name: "Accounts" }));
    for (const header of ["Account", "Money", "State", "Equity", "Action"]) {
      expect(accounts.getByRole("columnheader", { name: new RegExp(`^${header}`) })).toBeInTheDocument();
    }
  });

  it("the kept gallery screen has one Real money figure for each currency, summed exactly over the live accounts, and Halt asks first", async () => {
    pc = freshPc();
    render(shell(<DeviceProvider value={PC}><TradingLive api={tradingApi} now={() => "2026-12-10T10:00:00Z"} navigate={() => undefined} onHalted={() => undefined} /></DeviceProvider>));
    const money = (await screen.findByText("Real money")).parentElement as HTMLElement;
    // 0.1 and 0.2 are 0.3, and the sandbox account (999 USD) is test money: it is not in the sum.
    await waitFor(() => expect(within(money).getByText("0.3 USD · 120,000,000 VND")).toBeInTheDocument());
    expect(within(money).queryByText(/999/)).toBeNull();
    fireEvent.click(within(rowOf("fake:a")).getByRole("button", { name: /^Halt/ }));
    expect(await screen.findByText("Halt fake:a?")).toBeInTheDocument();
    expect(count("connectors halt")).toBe(0);
  });

  const gallery = async (partial: Partial<Pc>) => {
    pc = freshPc(partial);
    render(shell(<DeviceProvider value={PC}><TradingLive api={tradingApi} now={() => "2026-12-10T10:00:00Z"} navigate={() => undefined} onHalted={() => undefined} /></DeviceProvider>));
    return within((await screen.findByText("Real profit today")).closest("li") as HTMLElement);
  };
  const dayOf = (key: string, currency: string, total: string | null, why?: string) => () => ok({ ...snapshot(key, currency, "1"), day: day(total, why) });

  it("the kept gallery screen has the day of every account, and the real profit of the day for each currency over the live accounts", async () => {
    const figure = await gallery({ accounts: [A, B, C, SB], snapshots: { "fake:a": dayOf("fake:a", "USD", "0.1"), "fake:b": dayOf("fake:b", "USD", "0.2"), "fake:c": dayOf("fake:c", "VND", "-4000"), "fake:sb": dayOf("fake:sb", "USD", "999") } });
    // The sandbox account is test money: it is not in the sum.
    expect(await figure.findByText("+0.3 USD · -4,000 VND")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /^Today/ })).toBeInTheDocument();
    expect(within(rowOf("fake:c")).getByRole("button", { name: "-4,000 VND" })).toHaveAccessibleDescription("Trading day 2026-12-10, UTC");
  });

  it("the real profit of the day has no number when a live account was not read, or a part of it is not known", async () => {
    const missing = await gallery({ accounts: [A, B], snapshots: { "fake:a": dayOf("fake:a", "USD", "0.1") } });
    expect(await missing.findByText("Not all accounts could be read")).toBeInTheDocument();
    expect(missing.getByText("-")).toBeInTheDocument();
    cleanup();
    const unknown = await gallery({ accounts: [A, B], snapshots: { "fake:a": dayOf("fake:a", "USD", "0.1"), "fake:b": dayOf("fake:b", "USD", null, "fills_not_complete") } });
    expect(await unknown.findByText("Not every fill of the day is known")).toBeInTheDocument();
    expect(unknown.getByText("- USD")).toBeInTheDocument();
  });

  it("reads a day the PC did not give as a dash on every account, and nothing sums across currencies", async () => {
    open("/live");
    await screen.findByRole("rowheader", headerOf("fake:a"));
    expect(screen.queryByText("Real profit today")).toBeNull();
    expect(screen.queryByText("Real money")).toBeNull();
    expect(screen.getByRole("columnheader", { name: "Equity" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /^Day P&L/ })).toBeInTheDocument();
    await waitFor(() => expect(within(rowOf("fake:c")).getByText("120,000,000 VND")).toBeInTheDocument());
    for (const key of ["fake:a", "fake:b", "fake:c", "fake:sb", "fake:stopped"]) {
      await waitFor(() => expect(within(rowOf(key)).getByRole("button", { name: "-" })).toHaveAccessibleDescription("The PC did not give this figure"));
    }
    expect(screen.queryByText("Not available yet")).toBeNull();
  });

  it("never reads an account in status needs_auth, and says to sign in on the PC", async () => {
    open("/live");
    await waitFor(() => expect(within(rowOf("fake:a")).getByText("0.1 USD")).toBeInTheDocument());
    expect(callsOn("fake-otp:desk")).toEqual([]);
    expect(within(rowOf("fake-otp:desk")).getByText("Sign in on the PC")).toBeInTheDocument();
    // The six accounts are listed by one read; five of them are read, one by one.
    expect(count("connectors accounts")).toBe(1);
    expect(count("connectors account")).toBe(5);
  });

  it("empties only the row of an account whose read failed, with its error and a Retry that reads only it", async () => {
    open("/live", { snapshots: { ...freshPc().snapshots, "fake:b": () => fail("CONNECTOR_UNAVAILABLE", "the venue did not answer") } });
    await waitFor(() => expect(within(rowOf("fake:a")).getByText("0.1 USD")).toBeInTheDocument());
    const row = rowOf("fake:b");
    await waitFor(() => expect(within(row).getByText("the venue did not answer")).toBeInTheDocument());
    expect(within(rowOf("fake:c")).getByText("120,000,000 VND")).toBeInTheDocument();
    pc.snapshots["fake:b"] = () => ok(snapshot("fake:b", "USD", "0.2"));
    const before = count("connectors account");
    fireEvent.click(within(row).getByRole("button", { name: "Retry fake:b" }));
    await waitFor(() => expect(within(rowOf("fake:b")).getByText("0.2 USD")).toBeInTheDocument());
    expect(count("connectors account")).toBe(before + 1);
  });

  it("offers Halt only on an account that is not halted, and says where an account is resumed", async () => {
    open("/live");
    await screen.findByRole("rowheader", headerOf("fake:a"));
    for (const key of ["fake:a", "fake:b", "fake:c", "fake:sb", "fake-otp:desk"]) {
      expect(within(rowOf(key)).getByRole("button", { name: `Halt ${key}` })).toBeInTheDocument();
    }
    expect(within(rowOf("fake:stopped")).queryByRole("button", { name: /^Halt/ })).toBeNull();
    expect(within(rowOf("fake:stopped")).getByText("Resume in the account, on the PC")).toBeInTheDocument();
  });

  it("asks first, sends one `connectors halt` per confirmation, shows Halting..., and then shows the row halted and in Needs attention", async () => {
    const gate = gateOf();
    open("/live", { hold: { "connectors halt": gate.held } });
    await waitFor(() => expect(within(rowOf("fake:a")).getByText("0.1 USD")).toBeInTheDocument());
    press("Halt fake:a");
    expect(await screen.findByText("Halt fake:a?")).toBeInTheDocument();
    expect(screen.getByText("New orders stop until someone resumes it on the PC.")).toBeInTheDocument();
    expect(count("connectors halt")).toBe(0);
    const confirm = within(screen.getByRole("dialog")).getByRole("button", { name: "Halt fake:a" });
    fireEvent.click(confirm);
    fireEvent.click(confirm);
    expect(await screen.findByRole("button", { name: "Halting..." })).toBeInTheDocument();
    gate.release();
    await waitFor(() => expect(within(rowOf("fake:a")).getByText("Halted")).toBeInTheDocument());
    const attention = within(screen.getByRole("list", { name: "Needs attention" }));
    expect(attention.getByText("fake:a")).toBeInTheDocument();
    expect(attention.getByRole("button", { name: "Resume at PC fake:a" })).toBeInTheDocument();
    expect(count("connectors halt")).toBe(1);
    expect(pc.calls.find((argv) => argv[1] === "halt")).toEqual(["connectors", "halt", "fake:a"]);
    expect(within(rowOf("fake:a")).queryByRole("button", { name: /^Halt/ })).toBeNull();
    expect(within(rowOf("fake:a")).getByText("Halted")).toBeInTheDocument();
    // Leaving the sheet sends nothing.
    press("Halt fake:b");
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    expect(count("connectors halt")).toBe(1);
  });

  it("opens an account from its row, and says when there is no account yet", async () => {
    open("/live");
    await screen.findByRole("rowheader", headerOf("fake:a"));
    fireEvent.click(within(rowOf("fake:a")).getAllByRole("button", { name: /Open fake:a/ })[0] as HTMLElement);
    expect(screen.getByTestId("address")).toHaveTextContent("/live/accounts?account=fake%3Aa");
    cleanup();
    open("/live", { accounts: [] });
    expect(await screen.findByText("No accounts yet.")).toBeInTheDocument();
  });
});

// -- Orders --------------------------------------------------------------------------------------------------------------

describe("Orders", () => {
  const table = () => within(screen.getByRole("table", { name: "Orders" }));
  const rowOfId = (id: string) => within(screen.getByText(id).closest("tr") as HTMLElement);

  it("lists the open orders first and the past orders newest first, each with its derived state", async () => {
    const gate = gateOf();
    open("/trading/orders", { hold: { "connectors accounts": gate.held } });
    expect(await screen.findByRole("status", { name: "Loading orders" })).toBeInTheDocument();
    gate.release();
    await screen.findByText("open-1");
    await screen.findByText("past-filled");
    const rows = table().getAllByRole("row").slice(1);
    const ids = rows.map((row) => within(row).getByText(/^(open-1|past-[a-z]+)$/).textContent);
    expect(ids).toEqual(["open-1", "past-unknown", "past-cancelled", "past-filled"]);
    expect(rowOfId("open-1").getByText("Partly filled")).toBeInTheDocument();
    expect(rowOfId("past-filled").getByText("Filled")).toBeInTheDocument();
    expect(rowOfId("past-cancelled").getByText("Canceled")).toBeInTheDocument();
    expect(rowOfId("past-unknown").getByText("Unknown")).toBeInTheDocument();
    // A dry run is not an order; a past order's fills are summed exactly.
    expect(screen.queryByText("dry-1")).toBeNull();
    expect(count("connectors fills")).toBe(5);
  });

  it("draws Filled and Target as two numeric columns, and Type as its own column", async () => {
    open("/trading/orders");
    await screen.findByText("open-1");
    for (const header of ["Type", "Filled", "Target", "Price"]) {
      expect(table().getByRole("columnheader", { name: new RegExp(`^${header}`) })).toBeInTheDocument();
    }
    expect(screen.queryByText(/ of /)).toBeNull();
    const open1 = rowOfId("open-1");
    expect(open1.getByText("0.5")).toBeInTheDocument();
    expect(open1.getByText("2")).toBeInTheDocument();
    expect(open1.getByText("Limit")).toBeInTheDocument();
    expect(rowOfId("past-filled").getAllByText("0.3")).toHaveLength(2);
    expect(rowOfId("past-filled").getByText("Market")).toBeInTheDocument();
  });

  it("sorts by Target, largest first, from its header and in the address", async () => {
    open("/trading/orders");
    await screen.findByText("past-filled");
    fireEvent.click(table().getByRole("button", { name: /^Target/ }));
    expect(screen.getByTestId("address")).toHaveTextContent("sort=-target");
    const ids = table().getAllByRole("row").slice(1).map((row) => within(row).getByText(/^(open-1|past-[a-z]+)$/).textContent);
    expect(ids.slice(0, 2)).toEqual(["past-cancelled", "open-1"]);
  });

  it("filters by account, status, type and a part of the symbol or id in any case, all in the address", async () => {
    open("/trading/orders?state=open");
    await screen.findByText("open-1");
    expect(screen.queryByText("past-filled")).toBeNull();
    cleanup();
    open("/trading/orders?state=filled&symbol=btc");
    await screen.findByText("past-filled");
    expect(screen.queryByText("open-1")).toBeNull();
    expect(screen.queryByText("past-cancelled")).toBeNull();
    cleanup();
    open("/trading/orders?type=LIMIT");
    await screen.findByText("open-1");
    expect(screen.getByText("past-cancelled")).toBeInTheDocument();
    expect(screen.queryByText("past-filled")).toBeNull();
    cleanup();
    open("/trading/orders?symbol=PAST-UNK");
    await screen.findByText("past-unknown");
    expect(screen.queryByText("open-1")).toBeNull();
    cleanup();
    open("/trading/orders?account=fake:b");
    expect(await screen.findByText("No order matches")).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Clear filters" }).at(-1) as HTMLElement);
    expect(await screen.findByText("open-1")).toBeInTheDocument();
  });

  const empty = () => ok({ open_orders: [], history: [] });
  const NO_ORDERS = { "fake:a": empty, "fake:b": empty, "fake:c": empty, "fake:sb": empty, "fake:stopped": empty };

  it("says No orders yet only when every account was read, and otherwise that the ones read have none", async () => {
    open("/trading/orders", { accounts: [A, B], orders: NO_ORDERS });
    expect(await screen.findByText("No orders yet")).toBeInTheDocument();
    cleanup();
    open("/trading/orders", { orders: NO_ORDERS });
    expect(await screen.findByText("No orders in the accounts that were read")).toBeInTheDocument();
    expect(screen.queryByText("No orders yet")).toBeNull();
  });

  it("shows that it is loading, and never No orders yet, while an account is still being read", async () => {
    const gate = gateOf();
    open("/trading/orders", { accounts: [A], orders: NO_ORDERS, hold: { "connectors orders": gate.held } });
    expect(await screen.findByText("Reading fake:a...")).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading orders" })).toBeInTheDocument();
    expect(screen.queryByText("No orders yet")).toBeNull();
    gate.release();
    expect(await screen.findByText("No orders yet")).toBeInTheDocument();
  });

  it("says that no account was read when the only one needs a sign-in, with the way to it", async () => {
    open("/trading/orders", { accounts: [NEEDS] });
    expect(await screen.findByText("No account was read")).toBeInTheDocument();
    expect(screen.getByText("Not read, needs sign-in: fake-otp:desk")).toBeInTheDocument();
    expect(screen.queryByText("No orders yet")).toBeNull();
    press("Open Accounts");
    expect(screen.getByTestId("address")).toHaveTextContent("/live/accounts");
  });

  it("never reads an account whose connector was removed, and names it apart", async () => {
    open("/trading/orders", { accounts: [A, account("gone:x", "LIVE", { unavailable: { reason: "no installed connector 'gone'", plugin: "vth-gone" } })] });
    await screen.findByText("open-1");
    expect(screen.getByText("Not read, its connector is not installed: gone:x")).toBeInTheDocument();
    expect(callsOn("gone:x")).toEqual([]);
  });

  it("gives the full time of an order on hover", async () => {
    open("/trading/orders");
    await screen.findByText("open-1");
    expect(screen.getByText("open-1").closest("tr")?.querySelector('[title="2026-12-10T09:30:00Z"]')).not.toBeNull();
  });

  it("never reads an account that needs a sign-in, and names it", async () => {
    open("/trading/orders");
    await screen.findByText("open-1");
    expect(screen.getByText("Not read, needs sign-in: fake-otp:desk")).toBeInTheDocument();
    expect(callsOn("fake-otp:desk")).toEqual([]);
  });

  it("a failed account read empties only its orders, with Retry", async () => {
    open("/trading/orders", { orders: { ...freshPc().orders, "fake:b": () => fail("CONNECTOR_UNAVAILABLE", "fake:b did not answer") } });
    await screen.findByText("open-1");
    expect(await screen.findByText("fake:b could not be read")).toBeInTheDocument();
    expect(screen.getByText("fake:b did not answer")).toBeInTheDocument();
    pc.orders["fake:b"] = () => ok({ key: "fake:b", open_orders: [], history: [] });
    press("Retry");
    await waitFor(() => expect(screen.queryByText("fake:b could not be read")).toBeNull());
  });

  const STUCK = { at: "2026-12-10T08:40:00Z", client_order_id: "stuck-1", state: "result unknown", symbol: "BTCUSDT", side: "BUY", type: "LIMIT", qty: "0.7", limit_price: "90000" };
  const withUnknown = (...unknown: unknown[]) => ({ orders: { ...freshPc().orders, "fake:a": () => ok({ key: "fake:a", open_orders: [OPEN], history: HISTORY, unknown, notes: [] }) } });

  it("an order whose result is unknown says so and not to send it again, also when the audit has no row for it", async () => {
    open("/trading/orders", withUnknown(STUCK));
    await screen.findByText("open-1");
    const row = rowOfId("stuck-1");
    expect(row.getByText("Result unknown")).toBeInTheDocument();
    expect(row.queryByText("0")).toBeNull();
    const notice = screen.getByText("vth asks the venue. Do not send it again.").closest("[role=status]") as HTMLElement;
    expect(within(notice).getByText("Result unknown")).toBeInTheDocument();
    expect(within(notice).getByText("fake:a stuck-1")).toBeInTheDocument();
  });

  it.each([
    ["at_venue", "At the venue"],
    ["not_at_venue", "Not at the venue"],
    ["day_over", "Its day is over"],
    ["by_person", "Settled by a person"],
  ])("an order that is %s says %s, in one row and with no warning", async (state, words) => {
    open("/trading/orders", withUnknown({ ...STUCK, state }));
    await screen.findByText("open-1");
    expect(rowOfId("stuck-1").getByText(words)).toBeInTheDocument();
    expect(screen.getAllByText("stuck-1")).toHaveLength(1);
    expect(screen.queryByText("vth asks the venue. Do not send it again.")).toBeNull();
    expect(translate(words, "vi")).not.toBe(words);
  });

  it("a line that holds only the id is a row without a side, a symbol or a figure", async () => {
    open("/trading/orders", withUnknown({ at: STUCK.at, client_order_id: "stuck-1", state: "result unknown" }));
    await screen.findByText("open-1");
    const row = rowOfId("stuck-1");
    expect(row.getByText("Result unknown")).toBeInTheDocument();
    expect(row.queryByText(/^(Buy|Sell|Market|Limit|0)$/)).toBeNull();
  });

  const askCancel = async () => {
    fireEvent.click(await screen.findByRole("button", { name: "Actions of fake:a/open-1" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Cancel order/ }));
  };

  it("Cancel asks first, and a double press on its confirmation sends one `connectors cancel`", async () => {
    open("/trading/orders");
    await screen.findByText("open-1");
    await askCancel();
    expect(await screen.findByText("Cancel the open order on fake:a?")).toBeInTheDocument();
    expect(count("connectors cancel")).toBe(0);
    const confirm = within(screen.getByRole("dialog")).getByRole("button", { name: "Cancel order" });
    fireEvent.click(confirm);
    fireEvent.click(confirm);
    await waitFor(() => expect(count("connectors cancel")).toBe(1));
    expect(pc.calls.find((argv) => argv[1] === "cancel")).toEqual(["connectors", "cancel", "fake:a", "--client-order-id=open-1"]);
  });

  it("after a cancel the account is read again and the order shows as canceled", async () => {
    open("/trading/orders");
    await screen.findByText("open-1");
    pc.orders["fake:a"] = () => ok({ key: "fake:a", open_orders: [], history: [...HISTORY, cancelRow("open-1", "2026-12-10T10:00:00Z")] });
    await askCancel();
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancel order" }));
    await waitFor(() => expect(rowOfId("open-1").getByText("Canceled")).toBeInTheDocument());
  });

  it("a refused cancel keeps the row and says The order was not cancelled", async () => {
    open("/trading/orders", { cancel: () => fail("ORDER_REJECTED", "the venue refused the cancel") });
    await screen.findByText("open-1");
    await askCancel();
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancel order" }));
    expect(await screen.findByText("The order was not cancelled")).toBeInTheDocument();
    expect(screen.getByText("the venue refused the cancel")).toBeInTheDocument();
    expect(rowOfId("open-1").getByText("Partly filled")).toBeInTheDocument();
  });

  it.each([
    ["a lost connection", () => { throw new Error("made up"); }],
    ["a venue that does not answer", () => fail("VENUE_UNAVAILABLE", "made up")],
    ["a code nobody knows", () => fail("MADE_UP", "made up")],
  ])("a cancel that ends with %s is not called a failure: its result is not known, and the account is read again", async (_what, cancel) => {
    open("/trading/orders", { cancel });
    await screen.findByText("open-1");
    const before = count("connectors orders");
    await askCancel();
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancel order" }));
    const notice = (await screen.findByText("The result of the cancel is not known")).closest("[data-tone]") as HTMLElement;
    expect(notice.dataset.tone).toBe("warning");
    expect(within(notice).getByText("The order may still be open at the venue.")).toBeInTheDocument();
    expect(screen.queryByText("The order was not cancelled")).toBeNull();
    expect(rowOfId("open-1").getByText("Partly filled")).toBeInTheDocument();
    await waitFor(() => expect(count("connectors orders")).toBe(before + 1));
    expect(count("connectors cancel")).toBe(1);
  });

  it("a second read keeps the rows and says Updating", async () => {
    open("/trading/orders");
    await screen.findByText("open-1");
    const gate = gateOf();
    pc.hold["connectors orders"] = gate.held;
    await askCancel();
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancel order" }));
    await waitFor(() => expect(count("connectors cancel")).toBe(1));
    expect(await screen.findByText("Updating")).toBeInTheDocument();
    expect(screen.getByText("open-1")).toBeInTheDocument();
    gate.release();
    await waitFor(() => expect(screen.queryByText("Updating")).toBeNull());
  });

  it("holds many orders in one windowed table and counts them", async () => {
    const many = Array.from({ length: 230 }, (_, index) => submitRow(`bulk-${String(index).padStart(3, "0")}`, `2026-12-10T06:${String(index % 60).padStart(2, "0")}:00Z`));
    open("/trading/orders", { orders: { ...freshPc().orders, "fake:b": () => ok({ key: "fake:b", open_orders: [], history: many }) } });
    await screen.findByText("open-1");
    expect(await screen.findByText(/^234 orders, 1 open/)).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Orders" })).toBeInTheDocument();
  });

  it("offers New order for the accounts that are ready or live, and opens that account's ticket", async () => {
    open("/trading/orders");
    await screen.findByText("open-1");
    press("New order");
    fireEvent.click(await screen.findByRole("menuitem", { name: /fake:sb/ }));
    expect(screen.getByTestId("address")).toHaveTextContent("/live/accounts?account=fake%3Asb&ticket=1");
  });

  it("keys an order by its account as well as its client order id", () => {
    expect(orderKey({ account: "fake:a", client_order_id: "x" })).not.toBe(orderKey({ account: "fake:b", client_order_id: "x" }));
  });
});

// -- Positions -------------------------------------------------------------------------------------------------------------

describe("Positions", () => {
  const table = (name: string) => within(screen.getByRole("table", { name }));

  it("groups the positions by account with the venue's own figures; without the PC's profit it is a dash, with no weight", async () => {
    const gate = gateOf();
    open("/trading/positions", { hold: { "connectors accounts": gate.held } });
    expect(await screen.findByRole("status", { name: "Loading positions" })).toBeInTheDocument();
    gate.release();
    await screen.findAllByText("0.00120");
    const byAccount = table("Positions by account");
    for (const header of ["Symbol", "Net quantity", "Average price", "Mark price", "Value"]) {
      expect(byAccount.getByRole("columnheader", { name: new RegExp(`^${header}`) })).toBeInTheDocument();
    }
    for (const header of [/Profit/, /Weight/]) {
      expect(byAccount.queryByRole("columnheader", { name: header })).toBeNull();
    }
    expect(byAccount.getByRole("columnheader", { name: /^Unrealized P&L/ })).toBeInTheDocument();
    // An older vth gives no profit: three positions and two account rows.
    const dashes = byAccount.getAllByRole("button", { name: "-" });
    expect(dashes).toHaveLength(5);
    for (const dash of dashes) {
      expect(dash).toHaveAccessibleDescription("The PC did not give this figure");
    }
    expect(byAccount.queryByText("Not available yet")).toBeNull();
    expect(byAccount.getAllByText("116.82")).toHaveLength(2);
    // The account's own row has its value, in its currency.
    expect(byAccount.getByText("276.49 USD")).toBeInTheDocument();
    expect(byAccount.getByText("116.82 VND")).toBeInTheDocument();
    expect(byAccount.queryByText(/^Equity/)).toBeNull();
    expect(byAccount.getByText("VIC")).toBeInTheDocument();
    expect(byAccount.getByRole("button", { name: "fake:a, 2 positions" })).toHaveAttribute("aria-expanded", "true");
    // fake:b is flat: it has no group.
    expect(byAccount.queryByRole("button", { name: /^fake:b,/ })).toBeNull();
  });

  it("shows the mark with its time and the profit with its sign, and says why a figure is missing", async () => {
    open("/trading/positions", { snapshots: { ...freshPc().snapshots, "fake:a": () => ok(snapshot("fake:a", "USD", "0.1", [BTC_GAIN, ETH_LOSS])), "fake:c": () => ok(snapshot("fake:c", "VND", "1", [NO_COST, NO_PRICE])) } });
    const row = async (symbol: string) => within((await screen.findByText(symbol)).closest("tr") as HTMLElement);
    const btc = await row("BTCUSDT");
    expect(btc.getByRole("button", { name: "97,350.10" })).toHaveAccessibleDescription("Read at 09:00:00 UTC");
    expect(btc.getByText("+0.30012")).toHaveAttribute("data-tone", "success");
    expect((await row("ETHUSDT")).getByText("-20.5")).toHaveAttribute("data-tone", "danger");
    const group = within(screen.getByRole("button", { name: "fake:a, 2 positions" }).closest("tr") as HTMLElement);
    expect(group.getByText("276.49 USD")).toBeInTheDocument();
    expect(group.getByText("-20.19988 USD")).toHaveAttribute("data-tone", "danger");
    const vic = await row("VIC");
    expect(vic.getByText("Not given by the venue")).toBeInTheDocument();
    expect(vic.getByRole("button", { name: "-" })).toHaveAccessibleDescription("The venue gives no average price");
    const fpt = await row("FPT");
    expect(fpt.getByText("97,100.00")).toBeInTheDocument();
    for (const dash of fpt.getAllByRole("button", { name: "-" })) {
      expect(dash).toHaveAccessibleDescription("The venue gave no price");
    }
    expect(fpt.getAllByRole("button", { name: "-" })).toHaveLength(2);
    // A group with a part that is not known has no sum.
    const other = within(screen.getByRole("button", { name: "fake:c, 2 positions" }).closest("tr") as HTMLElement);
    expect(other.getByRole("button", { name: "-" })).toHaveAccessibleDescription("The venue gives no average price");
    expect(other.queryByText(/116\.82/)).toBeNull();
  });

  it("closes an account's group and opens it again", async () => {
    open("/trading/positions");
    await screen.findAllByText("0.00120");
    fireEvent.click(screen.getByRole("button", { name: "fake:a, 2 positions" }));
    await waitFor(() => expect(screen.queryByText("ETHUSDT")).toBeNull());
    expect(screen.getAllByText("0.00120")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "fake:a, 2 positions" }));
    expect(await screen.findByText("ETHUSDT")).toBeInTheDocument();
  });

  it("never reads an account in status needs_auth, and names it", async () => {
    open("/trading/positions");
    await screen.findAllByText("0.00120");
    expect(screen.getByText("Not read, needs sign-in: fake-otp:desk")).toBeInTheDocument();
    expect(callsOn("fake-otp:desk")).toEqual([]);
    // Positions need the snapshot only.
    expect(count("connectors orders")).toBe(0);
    expect(count("connectors fills")).toBe(0);
    expect(count("connectors positions")).toBe(0);
  });

  it("each account loads and fails on its own", async () => {
    open("/trading/positions", { snapshots: { ...freshPc().snapshots, "fake:b": () => fail("CONNECTOR_UNAVAILABLE", "fake:b did not answer") } });
    await screen.findAllByText("0.00120");
    expect(await screen.findByText("fake:b could not be read")).toBeInTheDocument();
    expect(screen.getByText("VIC")).toBeInTheDocument();
    pc.snapshots["fake:b"] = () => ok(snapshot("fake:b", "USD", "0.2"));
    press("Retry");
    await waitFor(() => expect(screen.queryByText("fake:b could not be read")).toBeNull());
  });

  it("adds the value and the profit up for each currency, counts the positions and accounts, and names the flat accounts", async () => {
    const snapshots = { ...freshPc().snapshots, "fake:a": () => ok(snapshot("fake:a", "USD", "0.1", [BTC_GAIN, ETH_LOSS])), "fake:c": () => ok(snapshot("fake:c", "VND", "1", [{ ...BTC_GAIN, symbol: "VIC", unrealized_pnl: "40000" }])) };
    open("/trading/positions", { accounts: [A, B, C, SB, HALTED], snapshots });
    await screen.findAllByText("0.00120");
    expect(await screen.findByText("Value 276.49 USD · 116.82 VND · Unrealized P&L -20.19988 USD · +40,000 VND. Each currency has its own total; they are never added.")).toBeInTheDocument();
    expect(screen.getByText("3 positions, 2 accounts")).toBeInTheDocument();
    expect(await screen.findByText("No position: fake:b, fake:sb, fake:stopped")).toBeInTheDocument();
    cleanup();
    // One account alone needs only its own read.
    open("/trading/positions?account=fake:a");
    expect(await screen.findByText("Value 276.49 USD · Unrealized P&L - USD (The PC did not give this figure)")).toBeInTheDocument();
    expect(screen.getByText("2 positions, 1 account")).toBeInTheDocument();
    cleanup();
    // An account that was not read may hold anything: no number for all of them.
    open("/trading/positions", { snapshots });
    expect(await screen.findByText("Value and unrealized P&L: Not all accounts could be read")).toBeInTheDocument();
  });

  it("has a row menu: close and open the rows of an account, and open its account", async () => {
    open("/trading/positions");
    await screen.findAllByText("0.00120");
    fireEvent.click(screen.getByRole("button", { name: /^Actions of g:fake:a/ }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Close the rows" }));
    await waitFor(() => expect(screen.queryByText("ETHUSDT")).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: /^Actions of g:fake:a/ }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Open its account" }));
    expect(screen.getByTestId("address")).toHaveTextContent("/live/accounts?account=fake%3Aa");
  });

  it("shows that it is loading, and never No positions, while an account is still being read", async () => {
    const gate = gateOf();
    open("/trading/positions", { accounts: [B], hold: { "connectors account": gate.held } });
    expect(await screen.findByText("Reading fake:b...")).toBeInTheDocument();
    expect(screen.queryByText("No positions")).toBeNull();
    gate.release();
    expect(await screen.findByText("No positions")).toBeInTheDocument();
    expect(screen.getByText("Every account is flat.")).toBeInTheDocument();
  });

  it("by symbol asks the server for the sums and has one row for a symbol; two currencies are never added", async () => {
    open("/trading/positions?by=symbol");
    const bySymbol = await screen.findByRole("table", { name: "Positions by symbol" });
    expect(pc.calls.find((argv) => argv[1] === "positions")).toEqual(["connectors", "positions", "--by", "symbol"]);
    expect(within(bySymbol).getByRole("columnheader", { name: /^Accounts/ })).toBeInTheDocument();
    expect(within(bySymbol).getAllByText("BTCUSDT")).toHaveLength(1);
    expect(within(bySymbol).getByText("1.00360")).toBeInTheDocument();
    // Its mark, its profit and its value.
    const mixed = within(bySymbol).getAllByText("mixed currencies");
    expect(mixed).toHaveLength(3);
    expect(mixed[1]?.closest("[title]")).toHaveAttribute("title", "BTCUSDT is held in USD and VND. Money of two currencies is not added.");
    expect(within(bySymbol).queryByText(/350\.46/)).toBeNull();
    expect(within(bySymbol).getByText("159.67 USD")).toBeInTheDocument();
    expect(screen.getByText("4 positions, 3 accounts")).toBeInTheDocument();
  });

  it("by symbol shows the newest mark and the profit over the accounts, or why there is none", async () => {
    const row = (symbol: string, over: Record<string, unknown>) => ({ symbol, currency: "USD", qty: "1", avg_price: "100", market_value: "110", notional: "110", market_price: "110", mark_at: "2026-12-10T09:00:00Z", unrealized_pnl: "10", unknown: {}, accounts: ["fake:a", "fake:c"], ...over });
    const positions = [
      row("BTCUSDT", {}),
      row("ETHUSDT", { market_price: null, mark_at: null, unrealized_pnl: "-3", unknown: { market_price: "different_venues", mark_at: "different_venues" } }),
      row("SOLUSDT", { unrealized_pnl: null, unknown: { unrealized_pnl: "no_average_price" } }),
    ];
    open("/trading/positions?by=symbol", { positions: () => ok({ by: "symbol", positions, errors: [] }) });
    const of = async (symbol: string) => within((await screen.findByText(symbol)).closest("tr") as HTMLElement);
    expect((await of("BTCUSDT")).getByRole("button", { name: "110" })).toHaveAccessibleDescription("Read at 09:00:00 UTC");
    expect((await of("BTCUSDT")).getByText("+10 USD")).toHaveAttribute("data-tone", "success");
    expect((await of("ETHUSDT")).getByRole("button", { name: "-" })).toHaveAccessibleDescription("The accounts are of more than one venue, so there is no one price");
    expect((await of("ETHUSDT")).getByText("-3 USD")).toHaveAttribute("data-tone", "danger");
    expect((await of("SOLUSDT")).getByText("Not given by the venue")).toBeInTheDocument();
    expect((await of("SOLUSDT")).getByRole("button", { name: "-" })).toHaveAccessibleDescription("The venue gives no average price");
  });

  it("by symbol opens a symbol's accounts, each with its own figures, and an account opens its page", async () => {
    open("/trading/positions?by=symbol");
    const bySymbol = await screen.findByRole("table", { name: "Positions by symbol" });
    fireEvent.click(screen.getByRole("button", { name: "3 accounts of BTCUSDT" }));
    const own = (await screen.findByRole("button", { name: "fake:a, open its account" })).closest("tr") as HTMLElement;
    await waitFor(() => expect(within(own).getByText("0.00120")).toBeInTheDocument());
    expect(within(own).getByText("97,100.00")).toBeInTheDocument();
    expect(within(own).getByText("97,350.10")).toBeInTheDocument();
    expect(within(own).getByText("116.82 USD")).toBeInTheDocument();
    expect(within(bySymbol).getByRole("button", { name: "fake:stopped, open its account" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "fake:c, open its account" }));
    expect(screen.getByTestId("address")).toHaveTextContent("/live/accounts?account=fake%3Ac");
  });

  it("writes a decimal with an exponent out, exactly", () => {
    expect(["0E-8", "1.5E+3", "-12E-3", "7", "-0.10"].map(plainDecimal)).toEqual(["0.00000000", "1500", "-0.012", "7", "-0.10"]);
  });

  it("by symbol names the accounts the server could not read, and a failed read offers Try again", async () => {
    open("/trading/positions?by=symbol");
    expect(await screen.findByText("fake:b could not be read")).toBeInTheDocument();
    expect(screen.getByText("fake:b did not answer")).toBeInTheDocument();
    cleanup();
    open("/trading/positions?by=symbol", { positions: () => fail("CONNECTOR_UNAVAILABLE", "the server did not answer") });
    expect(await screen.findByText("The positions by symbol did not load")).toBeInTheDocument();
    pc.positions = () => ok(BY_SYMBOL);
    press("Try again");
    expect(await screen.findByRole("table", { name: "Positions by symbol" })).toBeInTheDocument();
  });

  it("by symbol names a signed-out account once, though the server lists it as unread too", async () => {
    const desk = { key: "fake-otp:desk", code: "CONNECTOR_AUTH_REQUIRED", message: "fake-otp:desk needs sign-in" };
    open("/trading/positions?by=symbol", { positions: () => ok({ ...BY_SYMBOL, errors: [...BY_SYMBOL.errors, desk] }) });
    expect(await screen.findByText("fake:b could not be read")).toBeInTheDocument();
    expect(screen.getByText("Not read, needs sign-in: fake-otp:desk")).toBeInTheDocument();
    expect(screen.queryByText("fake-otp:desk could not be read")).not.toBeInTheDocument();
  });

  it("switches between By account and By symbol in the address", async () => {
    open("/trading/positions");
    await screen.findAllByText("0.00120");
    fireEvent.click(screen.getByRole("radio", { name: "By symbol" }));
    expect(screen.getByTestId("address")).toHaveTextContent("by=symbol");
    expect(await screen.findByRole("table", { name: "Positions by symbol" })).toBeInTheDocument();
  });
});

// -- timed re-reads show no mark ----------------------------------------------------------------------------------------------

describe("a timed re-read", () => {
  it("reads the accounts again every 30 seconds and shows no Updating", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      open("/live");
      await waitFor(() => expect(within(rowOf("fake:a")).getByText("0.1 USD")).toBeInTheDocument());
      const gate = gateOf();
      pc.hold["connectors accounts"] = gate.held;
      await act(async () => {
        await vi.advanceTimersByTimeAsync(30_500);
      });
      await waitFor(() => expect(count("connectors accounts")).toBe(2));
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1_000);
      });
      expect(screen.queryByText("Updating")).toBeNull();
      expect(within(rowOf("fake:a")).getByText("0.1 USD")).toBeInTheDocument();
      gate.release();
    } finally {
      vi.useRealTimers();
    }
  });
});

// -- a re-read that moved a row ----------------------------------------------------------------------------------------------

describe("a re-read that moved a row", () => {
  const rowWith = (text: string) => screen.getByText(text).closest("tr") as HTMLElement;

  it("marks the order whose fill moved until the next read, and says once that it filled", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      open("/trading/orders");
      await screen.findByText("open-1");
      expect(rowWith("open-1")).not.toHaveAttribute("data-fresh");
      pc.orders["fake:a"] = () => ok({ key: "fake:a", open_orders: [{ ...OPEN, filled_qty: "1.5" }], history: HISTORY });
      await act(async () => {
        await vi.advanceTimersByTimeAsync(60_500);
      });
      expect(await screen.findByText("Sell order on ETHUSDT filled at 3,000")).toBeInTheDocument();
      expect(screen.getByText("1.5 of 2 filled on fake:a. The rest stays on the book.")).toBeInTheDocument();
      await waitFor(() => expect(rowWith("open-1")).toHaveAttribute("data-fresh"));
      expect(rowWith("past-filled")).not.toHaveAttribute("data-fresh");
      // The next read that moves nothing takes the mark and the notice away.
      await act(async () => {
        await vi.advanceTimersByTimeAsync(60_500);
      });
      await waitFor(() => expect(rowWith("open-1")).not.toHaveAttribute("data-fresh"));
      expect(screen.queryByText("Sell order on ETHUSDT filled at 3,000")).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("marks the position whose quantity moved", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      open("/trading/positions");
      await screen.findAllByText("0.00120");
      pc.snapshots["fake:a"] = () => ok(snapshot("fake:a", "USD", "0.1", [{ ...BTC_POSITION, qty: "0.00240" }, ETH_POSITION]));
      await act(async () => {
        await vi.advanceTimersByTimeAsync(60_500);
      });
      await waitFor(() => expect(rowWith("0.00240")).toHaveAttribute("data-fresh"));
      expect(rowWith("0.05000")).not.toHaveAttribute("data-fresh");
    } finally {
      vi.useRealTimers();
    }
  });
});

// -- Halt in the top bar, on Home and in the palette -----------------------------------------------------------------------------

const withHandles: RouteObject[] = areaRoutes.filter((route) => route.path !== undefined).map((route) => ({ path: route.path, handle: route.handle, element: <p>page {route.path}</p> }));

function openShell(partial: Partial<Pc> = {}) {
  pc = freshPc(partial);
  setTransport(transport);
  const router = createMemoryRouter([{ element: <Layout />, children: withHandles }], { initialEntries: ["/live"] });
  return render(shell(<RouterProvider router={router} />));
}

describe("Halt in the top bar", () => {
  it("shows one Halt for the one account in status live, asks first and then says Halted", async () => {
    openShell({ accounts: [A, SB] });
    const halt = await screen.findByRole("button", { name: "Halt fake:a" });
    expect(screen.getByText("fake:a live")).toBeInTheDocument();
    expect(count("connectors halt")).toBe(0);
    fireEvent.click(halt);
    expect(await screen.findByText("Halt fake:a?")).toBeInTheDocument();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Halt fake:a" }));
    expect(await screen.findByText("Halted: fake:a")).toBeInTheDocument();
    expect(count("connectors halt")).toBe(1);
  });

  it("lists the accounts in status live in a menu when there are several, and not the ones that are only ready", async () => {
    openShell({ accounts: [A, B, SB, HALTED] });
    const menu = await screen.findByRole("button", { name: "Halt an account" });
    expect(screen.getByText("2 live")).toBeInTheDocument();
    fireEvent.click(menu);
    expect(await screen.findByRole("menuitem", { name: /fake:a/ })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: /fake:b/ })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: /fake:sb/ })).toBeNull();
    expect(screen.queryByRole("menuitem", { name: /fake:stopped/ })).toBeNull();
    fireEvent.click(screen.getByRole("menuitem", { name: /fake:b/ }));
    expect(await screen.findByText("Halt fake:b?")).toBeInTheDocument();
  });

  it("shows no Halt when no account is in status live", async () => {
    openShell({ accounts: [SB] });
    await screen.findByRole("link", { name: "Home" });
    await waitFor(() => expect(count("connectors accounts")).toBeGreaterThanOrEqual(1));
    expect(screen.queryByRole("button", { name: /^Halt/ })).toBeNull();
  });
});

describe("Halt on Home", () => {
  const live: LiveAccount[] = [
    { key: "fake:a", environment: "LIVE", status: "live" },
    { key: "fake:sb", environment: "SANDBOX", status: "ready" },
    { key: "fake:stopped", environment: "LIVE", status: "halted" },
    { key: "fake-otp:desk", environment: "SANDBOX", status: "needs_auth" },
  ] as LiveAccount[];

  it("offers Halt on each live account that is not halted yet, each asking for its own key", () => {
    const asked: string[] = [];
    render(
      shell(
        <LiveCard
          state={{ status: "full", data: live, error: null, stale: false, fetched_at: "2026-12-10T09:00:00Z", slow: false }}
          onRetry={() => undefined}
          onOpen={() => undefined}
          onHalt={(key) => asked.push(key)}
        />,
      ),
    );
    expect(screen.getAllByRole("button", { name: /^Halt/ }).map((button) => button.getAttribute("aria-label"))).toEqual(["Halt fake:a", "Halt fake:sb", "Halt fake-otp:desk"]);
    fireEvent.click(screen.getByRole("button", { name: "Halt fake:sb" }));
    expect(asked).toEqual(["fake:sb"]);
  });
});

describe("Halt in the command palette", () => {
  const live: LiveAccount[] = [
    { key: "fake:a", environment: "LIVE", status: "live" },
    { key: "fake:stopped", environment: "LIVE", status: "halted" },
  ] as LiveAccount[];

  it("makes one Halt item for each account that is not halted, and none for a halted one", () => {
    const items = haltItems(live);
    expect(items.map((item) => item.id)).toEqual(["action:halt_account:fake:a"]);
    expect(items[0]).toMatchObject({ label: "Halt fake:a", action: "halt_account", account: "fake:a", confirm: { button: "Halt fake:a" } });
  });

  function renderPalette(onHalted: (key: string) => void) {
    pc = freshPc();
    setTransport(transport);
    const used: string[] = [];
    const closed = vi.fn();
    render(
      shell(
        <HaltAccountsContext.Provider value={{ accounts: live, onHalted: (head) => onHalted(head.key) }}>
          <CommandPalette api={{ entries: (): PaletteItem[] => [] }} recent={[]} onUse={(id) => used.push(id)} onOpen={() => undefined} onAction={() => undefined} onClose={closed} />
        </HaltAccountsContext.Provider>,
      ),
    );
    return { used, closed };
  }

  it("asks first with the halt sheet, sends one halt, and closes", async () => {
    const halted: string[] = [];
    const { used, closed } = renderPalette((key) => halted.push(key));
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "halt" } });
    fireEvent.click(await screen.findByRole("option", { name: /Halt fake:a/ }));
    expect(await screen.findByText("Halt fake:a?")).toBeInTheDocument();
    expect(count("connectors halt")).toBe(0);
    fireEvent.click(screen.getByRole("button", { name: "Halt fake:a" }));
    await waitFor(() => expect(halted).toEqual(["fake:a"]));
    expect(count("connectors halt")).toBe(1);
    expect(used).toEqual(["action:halt_account:fake:a"]);
    expect(closed).toHaveBeenCalled();
  });

  it("goes back to the list when the sheet is left, and sends nothing", async () => {
    const halted: string[] = [];
    renderPalette((key) => halted.push(key));
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "halt" } });
    fireEvent.click(await screen.findByRole("option", { name: /Halt fake:a/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    expect(await screen.findByRole("option", { name: /Halt fake:a/ })).toBeInTheDocument();
    expect(count("connectors halt")).toBe(0);
    expect(halted).toEqual([]);
  });
});

// -- Vietnamese ---------------------------------------------------------------------------------------------------------------

const PHRASES = [...TERMS].sort((a, b) => b.length - a.length).map((term) => new RegExp(`(?<![\\p{L}\\p{N}_-])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_-])`, "giu"));
const exempt = (text: string) => !/\p{L}/u.test(PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text));
function textsOf(root: ParentNode): string[] {
  const found = new Set<string>();
  const walker = document.createTreeWalker(root as Node, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = (node.textContent ?? "").replace(/\s+/g, " ").trim();
    if (text !== "" && !node.parentElement?.closest("[translate=no], script, style")) found.add(text);
  }
  for (const element of root.querySelectorAll<HTMLElement>("*")) {
    for (const name of ["aria-label", "title", "placeholder"]) {
      const value = element.getAttribute(name)?.trim();
      if (value) found.add(value);
    }
  }
  return [...found];
}
/** A text the catalog holds, even when its Vietnamese reads the same ("Halt {}" keeps its term), is not missing: the
 * translator traces every entry it uses. */
function held(text: string): boolean {
  const seen = new Set<string>();
  traceTranslations(seen);
  translate(text, "vi");
  traceTranslations(null);
  return seen.size > 0;
}
const missing = (texts: readonly string[]) => texts.filter((text) => !exempt(text) && !held(text)).sort();

describe("every text of Live, Orders and Positions has a Vietnamese entry", () => {
  // The data of the PC (account keys, symbols, ids, the PC's own messages) is shown as it is.
  const own = (texts: string[]) => texts.filter((text) => !/^(fake|fake-otp)[:-]|^\d{4}-\d\d-\d\dT|^[A-Z]{2,}(USDT?)?$|^(open|past|dry|bulk)-|^\//.test(text));

  it("Live, with a failed read and a halted account", async () => {
    open("/live", { snapshots: { ...freshPc().snapshots, "fake:b": () => fail("CONNECTOR_UNAVAILABLE", "the venue did not answer") } });
    await screen.findByText("the venue did not answer");
    await waitFor(() => expect(within(rowOf("fake:a")).getByText("0.1 USD")).toBeInTheDocument());
    expect(own(missing(textsOf(document.body))).filter((text) => text !== "the venue did not answer")).toEqual([]);
  });

  it("Orders with an order whose result is unknown", async () => {
    const stuck = { at: "2026-12-10T08:40:00Z", client_order_id: "past-stuck", state: "result unknown", symbol: "BTCUSDT", side: "BUY", type: "LIMIT", qty: "0.7", limit_price: "90000" };
    open("/trading/orders", { orders: { ...freshPc().orders, "fake:a": () => ok({ key: "fake:a", open_orders: [OPEN], history: HISTORY, unknown: [stuck], notes: [] }) } });
    await screen.findByText("vth asks the venue. Do not send it again.");
    expect(own(missing(textsOf(document.body)))).toEqual([]);
  });

  it("Orders and the cancel question", async () => {
    open("/trading/orders");
    await screen.findByText("open-1");
    fireEvent.click(screen.getByRole("button", { name: "Actions of fake:a/open-1" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Cancel order/ }));
    await screen.findByText("Cancel the open order on fake:a?");
    expect(own(missing(textsOf(document.body)))).toEqual([]);
  });

  it("Orders with nothing that matches", async () => {
    open("/trading/orders?account=fake:b");
    await screen.findByText("No order matches");
    expect(own(missing(textsOf(document.body)))).toEqual([]);
  });

  it("Positions by account", async () => {
    open("/trading/positions");
    await screen.findByRole("table", { name: "Positions by account" });
    await waitFor(() => expect(screen.getAllByText("0.00120").length).toBeGreaterThan(0));
    expect(own(missing(textsOf(document.body)))).toEqual([]);
  });

  it("Positions by symbol, with an account the server could not read", async () => {
    open("/trading/positions?by=symbol");
    await screen.findByRole("table", { name: "Positions by symbol" });
    fireEvent.click(screen.getByRole("button", { name: "3 accounts of BTCUSDT" }));
    await screen.findByRole("button", { name: "fake:c, open its account" });
    expect(own(missing(textsOf(document.body))).filter((text) => text !== "fake:b did not answer")).toEqual([]);
  });
});
