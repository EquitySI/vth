import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation, type RouteObject } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { Layout } from "../src/components/Layout";
import type { LiveAccount } from "../src/design/contract/overview";
import type { PaletteItem } from "../src/design/contract/palette";
import { I18nBridge } from "../src/i18n";
import { TERMS } from "../src/i18n/terms";
import { translate, traceTranslations } from "../src/i18n/translate";
import { I18nProvider } from "../src/lib/i18n";
import { areaRoutes } from "../src/routes";
import { tradingRoutes } from "../src/routes/trading";
import { CommandPalette } from "../src/screens/command-palette/CommandPalette";
import { HaltAccountsContext } from "../src/screens/command-palette/haltAccounts";
import { haltItems } from "../src/screens/command-palette/palette";
import { LiveCard } from "../src/screens/overview/Cards";
import { orderKey } from "../src/screens/trading-orders/TradingOrdersView";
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

function open(address: string, partial: Partial<Pc> = {}) {
  pc = freshPc(partial);
  setTransport(transport);
  const router = createMemoryRouter([{ element: <Probe />, children: tradingRoutes }], { initialEntries: [address] });
  return render(shell(<RouterProvider router={router} />));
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
const tile = (label: string) => screen.getByText(label).parentElement as HTMLElement;

// -- Live --------------------------------------------------------------------------------------------------------------

describe("Live", () => {
  it("draws the loading part with its name on the first read, then every account with its figures", async () => {
    const gate = gateOf();
    open("/trading", { hold: { "connectors accounts": gate.held } });
    expect(await screen.findByRole("status", { name: "Loading live" })).toBeInTheDocument();
    gate.release();
    await screen.findByRole("rowheader", headerOf("fake:a"));
    expect(screen.queryByRole("status", { name: "Loading live" })).toBeNull();
    await waitFor(() => expect(within(rowOf("fake:a")).getByText("0.1 USD")).toBeInTheDocument());
    expect(within(rowOf("fake:c")).getByText("120,000,000 VND")).toBeInTheDocument();
    // Orders counts the open ones only; Positions counts the snapshot's.
    expect(within(rowOf("fake:a")).getAllByText("1").length).toBeGreaterThanOrEqual(1);
    expect(within(rowOf("fake:a")).getByText("2")).toBeInTheDocument();
  });

  it("shows one Real money figure for each currency, summed exactly over the live accounts: 0.1 and 0.2 are 0.3", async () => {
    open("/trading");
    await waitFor(() => expect(within(tile("Real money")).getByText("0.3 USD · 120,000,000 VND")).toBeInTheDocument());
    // The sandbox account (999 USD) is test money: it is not in the sum.
    expect(within(tile("Real money")).queryByText(/999/)).toBeNull();
  });

  it("has no profit figure and no total across currencies", async () => {
    open("/trading");
    await screen.findByRole("rowheader", headerOf("fake:a"));
    expect(screen.queryByText("Real profit today")).toBeNull();
    expect(screen.queryByRole("columnheader", { name: "Today" })).toBeNull();
    expect(screen.getByRole("columnheader", { name: "Equity" })).toBeInTheDocument();
  });

  it("never reads an account in status needs_auth, and says to sign in on the PC", async () => {
    open("/trading");
    await waitFor(() => expect(within(rowOf("fake:a")).getByText("0.1 USD")).toBeInTheDocument());
    expect(callsOn("fake-otp:desk")).toEqual([]);
    expect(within(rowOf("fake-otp:desk")).getByText("Sign in on the PC")).toBeInTheDocument();
    // The six accounts are listed by one read; five of them are read, one by one.
    expect(count("connectors accounts")).toBe(1);
    expect(count("connectors account")).toBe(5);
  });

  it("empties only the row of an account whose read failed, with its error and a Retry that reads only it", async () => {
    open("/trading", { snapshots: { ...freshPc().snapshots, "fake:b": () => fail("CONNECTOR_UNAVAILABLE", "the venue did not answer") } });
    await waitFor(() => expect(within(rowOf("fake:a")).getByText("0.1 USD")).toBeInTheDocument());
    const row = rowOf("fake:b");
    await waitFor(() => expect(within(row).getByText("the venue did not answer")).toBeInTheDocument());
    expect(within(rowOf("fake:c")).getByText("120,000,000 VND")).toBeInTheDocument();
    // The sum leaves the failed account out.
    expect(within(tile("Real money")).getByText("0.1 USD · 120,000,000 VND")).toBeInTheDocument();
    pc.snapshots["fake:b"] = () => ok(snapshot("fake:b", "USD", "0.2"));
    const before = count("connectors account");
    fireEvent.click(within(row).getByRole("button", { name: "Retry fake:b" }));
    await waitFor(() => expect(within(rowOf("fake:b")).getByText("0.2 USD")).toBeInTheDocument());
    expect(count("connectors account")).toBe(before + 1);
    expect(within(tile("Real money")).getByText("0.3 USD · 120,000,000 VND")).toBeInTheDocument();
  });

  it("offers Halt only on an account that is not halted, and says where an account is resumed", async () => {
    open("/trading");
    await screen.findByRole("rowheader", headerOf("fake:a"));
    for (const key of ["fake:a", "fake:b", "fake:c", "fake:sb", "fake-otp:desk"]) {
      expect(within(rowOf(key)).getByRole("button", { name: `Halt ${key}` })).toBeInTheDocument();
    }
    expect(within(rowOf("fake:stopped")).queryByRole("button", { name: /^Halt/ })).toBeNull();
    expect(within(rowOf("fake:stopped")).getByText("Resume in the account, on the PC")).toBeInTheDocument();
  });

  it("asks first, sends one `connectors halt` per confirmation, shows Halting..., and then shows the row halted", async () => {
    const gate = gateOf();
    open("/trading", { hold: { "connectors halt": gate.held } });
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
    expect(await screen.findByText("fake:a is halted")).toBeInTheDocument();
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
    open("/trading");
    await screen.findByRole("rowheader", headerOf("fake:a"));
    fireEvent.click(within(rowOf("fake:a")).getAllByRole("button", { name: /Open fake:a/ })[0] as HTMLElement);
    expect(screen.getByTestId("address")).toHaveTextContent("/connectors?account=fake%3Aa");
    cleanup();
    open("/trading", { accounts: [] });
    expect(await screen.findByText("No account yet")).toBeInTheDocument();
  });
});

// -- Orders --------------------------------------------------------------------------------------------------------------

describe("Orders", () => {
  it("lists the open orders first and the past orders newest first, each with its derived state", async () => {
    const gate = gateOf();
    open("/trading/orders", { hold: { "connectors accounts": gate.held } });
    expect(await screen.findByRole("status", { name: "Loading orders" })).toBeInTheDocument();
    gate.release();
    await screen.findByRole("rowheader", { name: /^ETHUSDT/ });
    const rows = within(screen.getByRole("region", { name: "Orders" })).getAllByRole("row").slice(1);
    const ids = rows.map((row) => within(row).getByText(/^(open-1|past-[a-z]+)$/).textContent);
    expect(ids).toEqual(["open-1", "past-unknown", "past-cancelled", "past-filled"]);
    const stateOf = (id: string) => within(screen.getByText(id).closest("tr") as HTMLElement);
    expect(stateOf("open-1").getByText("Partly filled")).toBeInTheDocument();
    expect(stateOf("past-filled").getByText("Filled")).toBeInTheDocument();
    expect(stateOf("past-cancelled").getByText("Canceled")).toBeInTheDocument();
    expect(stateOf("past-unknown").getByText("Unknown")).toBeInTheDocument();
    // A dry run is not an order; a past order's fills are summed exactly.
    expect(screen.queryByText("dry-1")).toBeNull();
    expect(stateOf("past-filled").getByText("0.3 of 0.3")).toBeInTheDocument();
    expect(count("connectors fills")).toBe(5);
  });

  it("filters by account, state and a part of the symbol in any case, all in the address", async () => {
    open("/trading/orders");
    await screen.findByRole("rowheader", { name: /^ETHUSDT/ });
    fireEvent.click(screen.getByRole("radio", { name: "Open" }));
    expect(screen.getByTestId("address")).toHaveTextContent("/trading/orders?state=open");
    expect(screen.queryByText("past-filled")).toBeNull();
    expect(screen.getByText("open-1")).toBeInTheDocument();
    cleanup();
    open("/trading/orders?state=filled&symbol=btc");
    await screen.findByText("past-filled");
    expect(screen.queryByText("open-1")).toBeNull();
    expect(screen.queryByText("past-cancelled")).toBeNull();
    cleanup();
    open("/trading/orders?account=fake:b");
    expect(await screen.findByText("No order matches.")).toBeInTheDocument();
  });

  it("never reads an account that needs a sign-in, and names it", async () => {
    open("/trading/orders");
    await screen.findByRole("rowheader", { name: /^ETHUSDT/ });
    expect(screen.getByText("Not read, needs sign-in: fake-otp:desk")).toBeInTheDocument();
    expect(callsOn("fake-otp:desk")).toEqual([]);
  });

  it("a failed account read empties only its orders, with Retry", async () => {
    open("/trading/orders", { orders: { ...freshPc().orders, "fake:b": () => fail("CONNECTOR_UNAVAILABLE", "fake:b did not answer") } });
    await screen.findByRole("rowheader", { name: /^ETHUSDT/ });
    expect(await screen.findByText("fake:b could not be read")).toBeInTheDocument();
    expect(screen.getByText("fake:b did not answer")).toBeInTheDocument();
    expect(screen.getByText("open-1")).toBeInTheDocument();
    pc.orders["fake:b"] = () => ok({ key: "fake:b", open_orders: [], history: [] });
    press("Retry");
    await waitFor(() => expect(screen.queryByText("fake:b could not be read")).toBeNull());
  });

  it("Cancel asks first, and a double press on its confirmation sends one `connectors cancel`", async () => {
    open("/trading/orders");
    await screen.findByText("open-1");
    press("Cancel ETHUSDT open-1");
    expect(await screen.findByText("Cancel the open order on fake:a?")).toBeInTheDocument();
    expect(count("connectors cancel")).toBe(0);
    const confirm = screen.getByRole("button", { name: "Cancel order" });
    fireEvent.click(confirm);
    fireEvent.click(confirm);
    await waitFor(() => expect(count("connectors cancel")).toBe(1));
    expect(pc.calls.find((argv) => argv[1] === "cancel")).toEqual(["connectors", "cancel", "fake:a", "--client-order-id=open-1"]);
  });

  it("after a cancel the account is read again and the order shows as canceled", async () => {
    open("/trading/orders");
    await screen.findByText("open-1");
    pc.orders["fake:a"] = () => ok({ key: "fake:a", open_orders: [], history: [...HISTORY, cancelRow("open-1", "2026-12-10T10:00:00Z")] });
    press("Cancel ETHUSDT open-1");
    fireEvent.click(await screen.findByRole("button", { name: "Cancel order" }));
    await waitFor(() => expect(within(screen.getByText("open-1").closest("tr") as HTMLElement).getByText("Canceled")).toBeInTheDocument());
    expect(screen.queryByRole("button", { name: /^Cancel ETHUSDT/ })).toBeNull();
  });

  it("a failed cancel keeps the row and says The order was not cancelled", async () => {
    open("/trading/orders", { cancel: () => fail("CONNECTOR_REJECTED", "the venue refused the cancel") });
    await screen.findByText("open-1");
    press("Cancel ETHUSDT open-1");
    fireEvent.click(await screen.findByRole("button", { name: "Cancel order" }));
    expect(await screen.findByText("The order was not cancelled")).toBeInTheDocument();
    expect(screen.getByText("the venue refused the cancel")).toBeInTheDocument();
    expect(within(screen.getByText("open-1").closest("tr") as HTMLElement).getByText("Partly filled")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancel ETHUSDT open-1" })).toBeEnabled();
  });

  it("a second read keeps the rows and says Updating", async () => {
    open("/trading/orders");
    await screen.findByText("open-1");
    const gate = gateOf();
    pc.hold["connectors orders"] = gate.held;
    press("Cancel ETHUSDT open-1");
    fireEvent.click(await screen.findByRole("button", { name: "Cancel order" }));
    await waitFor(() => expect(count("connectors cancel")).toBe(1));
    expect(await screen.findByText("Updating")).toBeInTheDocument();
    expect(screen.getByText("open-1")).toBeInTheDocument();
    gate.release();
    await waitFor(() => expect(screen.queryByText("Updating")).toBeNull());
  });

  it("shows 100 rows and then Show 100 more", async () => {
    const many = Array.from({ length: 130 }, (_, index) => submitRow(`bulk-${String(index).padStart(3, "0")}`, `2026-12-10T06:${String(index % 60).padStart(2, "0")}:00Z`));
    open("/trading/orders", { orders: { ...freshPc().orders, "fake:b": () => ok({ key: "fake:b", open_orders: [], history: many }) } });
    await screen.findByText("open-1");
    const region = () => within(screen.getByRole("region", { name: "Orders" }));
    expect(region().getAllByRole("row")).toHaveLength(101);
    press("Show 100 more");
    expect(region().getAllByRole("row")).toHaveLength(135);
    expect(screen.queryByRole("button", { name: /Show 100 more/ })).toBeNull();
  });

  it("offers New order for the accounts that are ready or live, and opens that account's ticket", async () => {
    open("/trading/orders");
    await screen.findByText("open-1");
    press("New order");
    fireEvent.click(await screen.findByRole("menuitem", { name: /fake:sb/ }));
    expect(screen.getByTestId("address")).toHaveTextContent("/connectors?account=fake%3Asb&ticket=1");
  });

  it("keys an order by its account as well as its client order id", () => {
    expect(orderKey({ account: "fake:a", client_order_id: "x" })).not.toBe(orderKey({ account: "fake:b", client_order_id: "x" }));
  });
});

// -- Positions -------------------------------------------------------------------------------------------------------------

describe("Positions", () => {
  it("groups the positions by account with the venue's own figures, and no profit, weight or total", async () => {
    const gate = gateOf();
    open("/trading/positions", { hold: { "connectors accounts": gate.held } });
    expect(await screen.findByRole("status", { name: "Loading positions" })).toBeInTheDocument();
    gate.release();
    const region = await screen.findByRole("region", { name: "Positions of fake:a" });
    for (const header of ["Symbol", "Quantity", "Average price", "Price", "Value"]) {
      expect(within(region).getByRole("columnheader", { name: header })).toBeInTheDocument();
    }
    for (const header of ["Profit", "Weight"]) {
      expect(within(region).queryByRole("columnheader", { name: header })).toBeNull();
    }
    expect(within(region).getByText("0.00120")).toBeInTheDocument();
    expect(within(region).getByText("116.82")).toBeInTheDocument();
    expect(within(await screen.findByRole("region", { name: "Positions of fake:c" })).getByText("VIC")).toBeInTheDocument();
    // Two accounts hold positions in different currencies: nothing adds their values.
    expect(screen.queryByText(/^Value /)).toBeNull();
    expect(screen.getAllByText("No open positions.").length).toBeGreaterThanOrEqual(1);
  });

  it("never reads an account in status needs_auth, and names it", async () => {
    open("/trading/positions");
    await screen.findByRole("region", { name: "Positions of fake:a" });
    expect(screen.getByText("Not read, needs sign-in: fake-otp:desk")).toBeInTheDocument();
    expect(callsOn("fake-otp:desk")).toEqual([]);
    // Positions need the snapshot only.
    expect(count("connectors orders")).toBe(0);
    expect(count("connectors fills")).toBe(0);
  });

  it("each account loads and fails on its own", async () => {
    open("/trading/positions", { snapshots: { ...freshPc().snapshots, "fake:b": () => fail("CONNECTOR_UNAVAILABLE", "fake:b did not answer") } });
    await screen.findByRole("region", { name: "Positions of fake:a" });
    expect(await screen.findByText("fake:b could not be read")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Positions of fake:c" })).toBeInTheDocument();
    pc.snapshots["fake:b"] = () => ok(snapshot("fake:b", "USD", "0.2"));
    press("Retry");
    await waitFor(() => expect(screen.queryByText("fake:b could not be read")).toBeNull());
  });
});

// -- timed re-reads show no mark ----------------------------------------------------------------------------------------------

describe("a timed re-read", () => {
  it("reads the accounts again every 30 seconds and shows no Updating", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      open("/trading");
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

// -- Halt in the top bar, on Home and in the palette -----------------------------------------------------------------------------

const withHandles: RouteObject[] = areaRoutes.filter((route) => route.path !== undefined).map((route) => ({ path: route.path, handle: route.handle, element: <p>page {route.path}</p> }));

function openShell(partial: Partial<Pc> = {}) {
  pc = freshPc(partial);
  setTransport(transport);
  const router = createMemoryRouter([{ element: <Layout />, children: withHandles }], { initialEntries: ["/trading"] });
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
  const own = (texts: string[]) => texts.filter((text) => !/^(fake|fake-otp)[:-]|^[A-Z]{2,}(USDT?)?$|^(open|past|dry|bulk)-|^\//.test(text));

  it("Live, with a failed read and a halted account", async () => {
    open("/trading", { snapshots: { ...freshPc().snapshots, "fake:b": () => fail("CONNECTOR_UNAVAILABLE", "the venue did not answer") } });
    await screen.findByText("the venue did not answer");
    await waitFor(() => expect(within(rowOf("fake:a")).getByText("0.1 USD")).toBeInTheDocument());
    expect(own(missing(textsOf(document.body))).filter((text) => text !== "the venue did not answer")).toEqual([]);
  });

  it("Orders and the cancel question", async () => {
    open("/trading/orders");
    await screen.findByText("open-1");
    press("Cancel ETHUSDT open-1");
    await screen.findByText("Cancel the open order on fake:a?");
    expect(own(missing(textsOf(document.body)))).toEqual([]);
  });

  it("Positions", async () => {
    open("/trading/positions");
    await screen.findByRole("region", { name: "Positions of fake:a" });
    await waitFor(() => expect(screen.getAllByText("No open positions.").length).toBeGreaterThan(0));
    expect(own(missing(textsOf(document.body)))).toEqual([]);
  });
});
