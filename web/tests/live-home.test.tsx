import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import type { Alert, AlertsList } from "../src/design/contract/alerts";
import { DeviceProvider, MainLinkProvider, type Device } from "../src/design/primitives";
import { I18nBridge } from "../src/i18n";
import { TERMS } from "../src/i18n/terms";
import { translate, traceTranslations } from "../src/i18n/translate";
import { I18nProvider } from "../src/lib/i18n";
import { tradingRoutes } from "../src/routes/trading";
import { largestPositions, liveAlertsOf, notionalNote, ordersToday, severityNote } from "../src/screens/live-home/liveHome";
import { changesOf, moreThan } from "../src/screens/trading-shared/changes";

// The Live summary (`/live` on the PC, UX11-37) on a fake PC that answers the `connectors` and `alerts` commands with
// recorded documents. Only the bundled `fake` and `fake-otp` connectors appear; nothing reaches a venue, and no real
// account, credential or key is read.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

const START = Date.now();
const ago = (minutes: number) => new Date(START - minutes * 60_000).toISOString().replace(/\.\d+Z$/, "Z");

// -- what the PC answers ---------------------------------------------------------------------------------------------

const account = (key: string, environment: "SANDBOX" | "LIVE", over: Record<string, unknown> = {}) => {
  const [connector = "", name = ""] = key.split(":");
  return {
    key, connector, account: name, environment, version: 1, fields: [], session: { present: true, expires_at: null }, pending: null,
    authenticated_at: ago(600), live_enabled: true, max_order_value: "50", max_orders_per_day: 20, max_notional_per_day: "500",
    caps_currency: "USD", created_at: ago(2000), updated_at: ago(600), halted: false, strategy: null, ...over,
  };
};

const position = (symbol: string, value: string) => ({ symbol, qty: value.startsWith("-") ? "-1" : "1", avg_price: "1", market_price: "1", market_value: value });
const snapshot = (key: string, currency: string, equity: string, positions: unknown[] = []) => ({
  key, account_id: key.split(":")[1], environment: "LIVE", currency, cash: "1", equity, buying_power: "1", at: ago(1), positions,
});

// The figures of Spec 33 section 10.3, as the PC writes them.
const figures = (unrealized: string | null, why?: string) => ({
  mark_at: "2026-12-10T09:00:00Z", mark_source: "venue", average_source: why === "no_average_price" ? null : "venue", unrealized_pnl: unrealized, unknown: why ? { unrealized_pnl: why } : {},
});
const known = (symbol: string, value: string, unrealized: string | null, why?: string) => ({ ...position(symbol, value), notional: value.replace("-", ""), ...figures(unrealized, why) });
const day = (total: string | null, over: Record<string, unknown> = {}) => ({
  date: "2026-12-10", timezone: "UTC", start: "2026-12-10T00:00:00Z", read_through: "2026-12-10T09:00:01Z", realized_pnl: "0", fees: "0", fees_included: true, total_pnl: total, symbols: [], unknown: {}, ...over,
});

const submit = (id: string, at: string, request: Record<string, unknown>, result: Record<string, unknown> = { status: "NEW" }) => ({
  at, action: "submit", client_order_id: id, dry_run: false, sent: true, request: { client_order_id: id, ...request }, result: { client_order_id: id, submitted_at: at, ...result },
});
const openOrder = (filled: string) => ({
  client_order_id: "open-1", venue_order_id: "V1", symbol: "ETHUSDT", side: "SELL", type: "LIMIT", qty: "2", filled_qty: filled, limit_price: "3000",
  avg_fill_price: null, status: "PARTIALLY_FILLED", updated_at: ago(30),
});
const HISTORY = [
  submit("past-filled", ago(120), { symbol: "BTCUSDT", side: "BUY", type: "MARKET", qty: "0.3", limit_price: null }),
  submit("refused-1", ago(60), { symbol: "XRPUSDT", side: "BUY", type: "MARKET", qty: "5", limit_price: null }, { status: "REJECTED" }),
  submit("old-1", ago(3 * 24 * 60), { symbol: "SOLUSDT", side: "BUY", type: "LIMIT", qty: "1", limit_price: "150" }, { status: "CANCELED" }),
  submit("open-1", ago(40), { symbol: "ETHUSDT", side: "SELL", type: "LIMIT", qty: "2", limit_price: "3000" }),
];
const FILLS = [{ fill_id: "f1", client_order_id: "past-filled", symbol: "BTCUSDT", side: "BUY", qty: "0.3", price: "97000", fee: "0", fee_currency: "USD", at: ago(119) }];

const alert = (id: string, severity: "info" | "warning" | "critical", subject: string, read = false): Alert => ({
  id, kind: "run_failed", severity, subject, message: `${subject}.`, time: ago(5), read, read_at: read ? ago(1) : null, count: 1, ref: "x", link: "/research/runs", details: {},
});
const ALERTS: AlertsList = {
  unread: 3, worst: "critical", newest: "al_4", total: 4, next: null,
  items: [alert("al_4", "critical", "fake:b session died"), alert("al_3", "warning", "Run r_1 failed"), alert("al_2", "info", "Examples are ready"), alert("al_1", "info", "Run r_0 finished", true)],
};

const paperStatus = (over: Record<string, unknown> = {}) => ({
  session: { id: "p_406287ca", alpha: "mom_demo" }, control_state: "running", last_bar: ago(1), equity: 10120.25, drawdown: -0.0127, ...over,
});

interface Pc {
  calls: string[][];
  accounts: ReturnType<typeof account>[];
  snapshots: Record<string, () => Envelope>;
  orders: Record<string, () => Envelope>;
  alerts: () => Envelope;
  paper: () => Envelope;
  equity: () => Envelope;
  /** `connectors accounts` failing, when set. */
  heads?: (() => Envelope) | undefined;
  /** An older vth: it does not know `--day` and gives no figure. */
  old?: boolean;
}

const A = account("fake:a", "LIVE");
const B = account("fake:b", "LIVE");
const SB = account("fake:sb", "SANDBOX", { live_enabled: false });
const NEEDS = account("fake-otp:desk", "SANDBOX", { session: { present: false, expires_at: null }, live_enabled: false, authenticated_at: null });
const HALTED = account("fake:stopped", "LIVE", { halted: true });

const freshPc = (over: Partial<Pc> = {}): Pc => ({
  calls: [],
  accounts: [A, B, SB, NEEDS, HALTED],
  snapshots: {
    "fake:a": () => ok(snapshot("fake:a", "USD", "0.1", [position("BTCUSDT", "116.82"), position("ETHUSDT", "159.67"), position("ADAUSDT", "50.00"), position("SOLUSDT", "-300.00")])),
    "fake:b": () => ok(snapshot("fake:b", "USD", "0.2", [position("DOGEUSDT", "10.5"), position("XRPUSDT", "999.99")])),
    "fake:sb": () => ok(snapshot("fake:sb", "USD", "999")),
    "fake:stopped": () => ok(snapshot("fake:stopped", "USD", "0")),
  },
  orders: {
    "fake:a": () => ok({ key: "fake:a", open_orders: [openOrder("0.5")], history: HISTORY }),
  },
  alerts: () => ok(ALERTS),
  paper: () => ok(paperStatus()),
  equity: () => ok({ name: "equity", columns: { datetime: [ago(120), ago(60), ago(1)], equity: [10000, 10250.5, 10120.25], drawdown: [0, 0, -0.0127] } }),
  ...over,
});

let pc: Pc;
const words = (argv: string[]) => argv.slice(0, 2).join(" ");
const count = (command: string) => pc.calls.filter((argv) => words(argv) === command).length;

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    const key = String(argv[2]);
    switch (words(argv)) {
      case "connectors accounts":
        return pc.heads?.() ?? ok({ accounts: pc.accounts });
      case "connectors account":
        return pc.old && argv.includes("--day") ? fail("USAGE", "No such option: --day") : pc.snapshots[key]?.() ?? fail("CONNECTOR_UNAVAILABLE", `no snapshot for ${key}`);
      case "connectors orders":
        return pc.orders[key]?.() ?? ok({ key, open_orders: [], history: [] });
      case "connectors fills":
        return ok({ key, fills: key === "fake:a" ? FILLS : [], cursor: null });
      case "connectors list":
        return ok({ connectors: [], venues: [] });
      case "connectors halt":
        return ok({ action: "halt", key, account: account(key, "LIVE", { halted: true }) });
      case "alerts list":
        return pc.alerts();
      case "paper status":
        return pc.paper();
      case "paper table":
        return pc.equity();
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

const PC: Device = { platform: "pc", widthClass: "tabletWide" };

function open(partial: Partial<Pc> = {}, { device = PC, blocked = null }: { device?: Device; blocked?: string | null } = {}) {
  pc = freshPc(partial);
  // An object of its own: the page remembers a server that refused the day.
  setTransport({ ...transport });
  const router = createMemoryRouter([{ element: <Probe />, children: [...tradingRoutes, { path: "*", element: <p>another page</p> }] }], { initialEntries: ["/live"] });
  return render(
    <I18nProvider>
      <I18nBridge>
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <DeviceProvider value={device}>
            <MainLinkProvider why={blocked}>
              <RouterProvider router={router} />
            </MainLinkProvider>
          </DeviceProvider>
        </QueryClientProvider>
      </I18nBridge>
    </I18nProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
  setTransport(transport);
});
afterEach(() => {
  cleanup();
  setTransport(null);
});

const strip = () => within(screen.getByRole("list", { name: "Live now" }));
const figureOf = (label: string) => strip().getByRole("button", { name: new RegExp(`^${label}`) });
const accountsTable = () => within(screen.getByRole("table", { name: "Accounts" }));
const rowOf = (key: string) => accountsTable().getByRole("rowheader", { name: new RegExp(`^${key}\\b`) }).closest("tr") as HTMLElement;
/** Every account has answered: the summary's figures are whole. */
const settled = async () => {
  await waitFor(() => expect(within(rowOf("fake:b")).getByText("0.2 USD")).toBeInTheDocument());
  await waitFor(() => expect(within(figureOf("Orders today")).getByText("3")).toBeInTheDocument());
};

// -- the rules -----------------------------------------------------------------------------------------------------------

describe("the Live summary's rules", () => {
  it("lists the five largest positions by notional, short or long, compared exactly", () => {
    const rows = [["a", "10.5"], ["a", "999.99"], ["b", "-300.00"], ["b", "159.67"], ["a", "116.82"], ["c", "1000.001"], ["c", "0.000"]].map(([account = "", value = "0"], at) => ({
      account, symbol: `S${at}`, qty: "1", avg_price: "1", market_price: "1", market_value: value,
    }));
    expect(largestPositions(rows).map((row) => row.market_value)).toEqual(["1000.001", "999.99", "-300.00", "159.67", "116.82"]);
  });

  it("counts the unread alerts by severity from the list it read, and says when more are unread than were read", () => {
    const list = ALERTS;
    const alerts = liveAlertsOf(list);
    expect(alerts.by_severity).toEqual({ critical: 1, warning: 1, info: 1 });
    expect(severityNote(alerts)).toBe("1 critical, 1 warning, 1 info");
    expect(severityNote(liveAlertsOf({ ...list, unread: 120 }))).toBe("3 of them read: 1 critical, 1 warning, 1 info");
    expect(severityNote(liveAlertsOf({ ...list, unread: 0, items: [] }))).toBeUndefined();
  });

  it("counts the orders of the last day: filled, open whenever sent, refused", () => {
    const now = new Date(START);
    const order = (status: string, open: boolean, minutes: number) =>
      ({ account: "a", client_order_id: `${status}${minutes}`, symbol: "X", side: "BUY", type: "MARKET", qty: "1", filled_qty: "0", limit_price: null, status, updated_at: ago(minutes), open, price: null }) as const;
    expect(ordersToday([order("FILLED", false, 60), order("FILLED", false, 25 * 60), order("NEW", true, 48 * 60), order("REJECTED", false, 10), order("CANCELED", false, 5)], now)).toEqual({
      filled: 1,
      open: 1,
      rejected: 1,
    });
  });

  it("marks an order whose fill moved and a position whose quantity moved, and notes the fill once", () => {
    const answer = (filled: string, qty: string) => ({
      currency: "USD",
      equity: "1",
      day: null,
      last_order: null,
      positions: [{ account: "a", symbol: "X", qty, avg_price: "1", market_price: "1", market_value: "1" }],
      orders: [{ account: "a", client_order_id: "o1", symbol: "X", side: "BUY" as const, type: "LIMIT" as const, qty: "2", filled_qty: filled, limit_price: "1", status: "PARTIALLY_FILLED", updated_at: ago(1), open: true, price: "1" }],
    });
    expect(changesOf(null, answer("0.5", "1")).rows.size).toBe(0);
    const moved = changesOf(answer("0.5", "1"), answer("1.5", "2"));
    expect([...moved.rows].sort()).toEqual(["a/X", "a/o1"]);
    expect(moved.fills.map((fill) => [fill.key, fill.filled])).toEqual([["a/o1", "1.5"]]);
    expect(changesOf(answer("0.5", "1"), answer("0.5", "1")).rows.size).toBe(0);
    expect(moreThan("1.50", "1.5")).toBe(false);
    expect(moreThan("0.0001", "0")).toBe(true);
  });
});

// -- the page ------------------------------------------------------------------------------------------------------------

describe("the Live summary", () => {
  it("shows the strip: accounts by money and halted, open positions, the orders of the day and the unread alerts by severity", async () => {
    open();
    await settled();
    expect(within(figureOf("Accounts")).getByText("5")).toBeInTheDocument();
    expect(within(figureOf("Accounts")).getByText("3 live money, 2 sandbox, 1 halted")).toBeInTheDocument();
    expect(within(figureOf("Open positions")).getByText("6")).toBeInTheDocument();
    expect(within(figureOf("Orders today")).getByText("1 filled, 1 open, 1 rejected")).toBeInTheDocument();
    expect(within(figureOf("Alerts unread")).getByText("3")).toBeInTheDocument();
    expect(within(figureOf("Alerts unread")).getByText("1 critical, 1 warning, 1 info")).toBeInTheDocument();
    // One read of the list the Alerts page reads: the counts by severity are worked out here, from its items.
    expect(pc.calls.filter((argv) => argv[0] === "alerts")).toEqual([["alerts", "list", "--limit", "50"]]);
    fireEvent.click(figureOf("Alerts unread"));
    expect(screen.getByTestId("address")).toHaveTextContent("/alerts");
  });

  it("shows the day's profit of each account with its sign and tone, or a dash that says why", async () => {
    open({
      snapshots: {
        "fake:a": () => ok({ ...snapshot("fake:a", "USD", "0.1"), day: day("40480.5") }),
        "fake:b": () => ok({ ...snapshot("fake:b", "USD", "0.2"), day: day("-12.5", { timezone: "Asia/Ho_Chi_Minh", fees: null, fees_included: false, unknown: { fees: "other_currency" } }) }),
        "fake:sb": () => ok({ ...snapshot("fake:sb", "USD", "999"), day: day("0") }),
        "fake:stopped": () => ok({ ...snapshot("fake:stopped", "USD", "0"), day: day(null, { unknown: { total_pnl: "open_at_day_start" } }) }),
      },
    });
    await settled();
    expect(accountsTable().getByRole("columnheader", { name: /^Day P&L/ })).toBeInTheDocument();
    const figure = (key: string, name: string) => within(rowOf(key)).getByRole("button", { name });
    const gain = figure("fake:a", "+40,480.5 USD");
    expect(gain).toHaveAccessibleDescription("Trading day 2026-12-10, UTC");
    expect(within(gain).getByText("+40,480.5 USD")).toHaveAttribute("data-tone", "success");
    // The row is one press target: a figure that can be asked stands above it.
    expect(gain.closest("td")).toHaveAttribute("data-control");
    const loss = figure("fake:b", "-12.5 USD");
    expect(loss).toHaveAccessibleDescription("Trading day 2026-12-10, Asia/Ho_Chi_Minh. Before fees");
    expect(within(loss).getByText("-12.5 USD")).toHaveAttribute("data-tone", "danger");
    expect(within(figure("fake:sb", "0 USD")).getByText("0 USD")).toHaveAttribute("data-tone", "default");
    const dash = figure("fake:stopped", "-");
    expect(dash).toHaveAccessibleDescription("It was already held when the day began, and the price of that moment is not known. Trading day 2026-12-10, UTC");
    expect(figure("fake-otp:desk", "-")).toHaveAccessibleDescription("The account was not read");
    fireEvent.focus(dash);
    expect(await screen.findByRole("tooltip", { hidden: true })).toHaveTextContent("the price of that moment is not known");
    expect(screen.queryByText("Not available yet")).toBeNull();
  });

  it("shows the unrealized profit of each position, or a dash that says why", async () => {
    const rows = [known("BTCUSDT", "50", "500"), known("ETHUSDT", "40", "-20.25"), known("SOLUSDT", "-30", "0"), known("XRPUSDT", "20", null, "no_average_price"), known("ADAUSDT", "10", null, "stale_mark")];
    open({ accounts: [A], snapshots: { "fake:a": () => ok({ ...snapshot("fake:a", "USD", "0.1", rows), day: day("0") }) } });
    await screen.findByText("+500");
    const cell = (symbol: string) => within(within(screen.getByRole("table", { name: "Largest positions" })).getByRole("rowheader", { name: new RegExp(`^${symbol}`) }).closest("tr") as HTMLElement);
    expect(cell("BTCUSDT").getByText("+500")).toHaveAttribute("data-tone", "success");
    expect(cell("ETHUSDT").getByText("-20.25")).toHaveAttribute("data-tone", "danger");
    expect(cell("SOLUSDT").getByText("0")).toHaveAttribute("data-tone", "default");
    expect(cell("XRPUSDT").getByRole("button", { name: "-" })).toHaveAccessibleDescription("The venue gives no average price");
    expect(cell("ADAUSDT").getByRole("button", { name: "-" })).toHaveAccessibleDescription("The price is too old");
    expect(within(figureOf("Open positions")).getByText("Notional total: 150 USD")).toBeInTheDocument();
  });

  it("gives the notional total for each currency only when every account was read and gave its part", async () => {
    const holds = (key: string, currency: string, rows: unknown[]) => () => ok(snapshot(key, currency, "0.1", rows));
    const two = { "fake:a": holds("fake:a", "USDT", [known("BTCUSDT", "12000", "0"), known("ETHUSDT", "-7500", "0")]), "fake:b": holds("fake:b", "VND", [known("VIC", "40000", "0")]) };
    const note = (text: string) => waitFor(() => expect(within(figureOf("Open positions")).getByText(text)).toBeInTheDocument());
    open({ accounts: [A, B], snapshots: two });
    await note("Notional total: 19,500 USDT · 40,000 VND");
    cleanup();
    open({ accounts: [A, B], snapshots: { ...two, "fake:b": holds("fake:b", "VND", [{ ...known("VIC", "40000", null, "no_mark"), notional: null, unknown: { notional: "no_mark" } }]) } });
    await note("Notional total: 19,500 USDT · - VND (The venue gave no price)");
    cleanup();
    open({ accounts: [A, B], snapshots: { "fake:a": two["fake:a"] } });
    await note("Notional total: Not all accounts could be read");
    cleanup();
    open({ accounts: [A, NEEDS], snapshots: two });
    await note("Notional total: Not all accounts could be read");
    cleanup();
    open({ accounts: [SB] });
    await note("Notional total: 0");
  });

  it("says that a total is on its way while an account is read for the first time", () => {
    const row = { ...A, status: "live", read: "reading", error: null, currency: null, equity: null, day: null, open_orders: null, positions: null, last_order: null };
    expect(notionalNote({ accounts: [row] as never, orders: [], positions: [] })).toBe("Notional total: Reading...");
  });

  it("reads the day of every account from an older vth as a dash, and asks it for the day once", async () => {
    open({ accounts: [A, B], old: true });
    await waitFor(() => expect(within(rowOf("fake:b")).getByText("0.2 USD")).toBeInTheDocument());
    await waitFor(() => expect(within(rowOf("fake:a")).getByText("0.1 USD")).toBeInTheDocument());
    for (const key of ["fake:a", "fake:b"]) {
      expect(within(rowOf(key)).getByRole("button", { name: "-" })).toHaveAccessibleDescription("The PC did not give this figure");
    }
    const positions = within(screen.getByRole("table", { name: "Largest positions" }));
    for (const dash of positions.getAllByRole("button", { name: "-" })) {
      expect(dash).toHaveAccessibleDescription("The PC did not give this figure");
    }
    expect(within(figureOf("Open positions")).getByText("Notional total: - USD (The PC did not give this figure)")).toBeInTheDocument();
    const asked = () => pc.calls.filter((argv) => argv.includes("--day")).length;
    const before = asked();
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await waitFor(() => expect(count("connectors account")).toBeGreaterThan(before + 3));
    expect(asked()).toBe(before);
  });

  it("lists the five largest positions by notional, and Open has the rest", async () => {
    open();
    await settled();
    const positions = screen.getByRole("table", { name: "Largest positions" });
    const symbols = within(positions)
      .getAllByRole("rowheader")
      .map((cell) => cell.textContent ?? "");
    expect(symbols.map((text) => text.replace(/\. Open.*$/, ""))).toEqual(["XRPUSDT", "SOLUSDT", "ETHUSDT", "BTCUSDT", "ADAUSDT"]);
    expect(within(positions).getByText("999.99")).toBeInTheDocument();
    expect(within(positions).queryByText("DOGEUSDT")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /^Open Positions/ }));
    expect(screen.getByTestId("address")).toHaveTextContent("/trading/positions");
  });

  it("lists the latest orders with their status, the newest first", async () => {
    open();
    await settled();
    const orders = within(screen.getByRole("list", { name: "Latest orders" }));
    const items = orders.getAllByRole("listitem").map((item) => item.textContent ?? "");
    expect(items[0]).toContain("Sell 2 ETHUSDT at 3,000");
    expect(items[0]).toContain("Partly filled");
    expect(items[1]).toContain("Buy 5 XRPUSDT");
    expect(items[1]).toContain("Rejected");
    expect(items[2]).toContain("Filled");
    expect(items).toHaveLength(4);
  });

  it("lists what needs attention in order: a halted account, a critical alert, a refused order, an account to sign in", async () => {
    open();
    await settled();
    await waitFor(() => expect(screen.getByRole("list", { name: "Needs attention" })).toBeInTheDocument());
    const items = within(screen.getByRole("list", { name: "Needs attention" }))
      .getAllByRole("listitem")
      .map((item) => item.textContent ?? "");
    expect(items).toHaveLength(4);
    expect(items[0]).toContain("fake:stopped");
    expect(items[0]).toContain("Resume at PC");
    expect(items[1]).toContain("fake:b session died");
    expect(items[2]).toContain("XRPUSDT · fake:a");
    expect(items[2]).toContain("The order was refused.");
    expect(items[3]).toContain("fake-otp:desk");
  });

  it("shows the five newest alerts with their severity, and a press opens the alert in Alerts", async () => {
    open();
    await settled();
    const alerts = within(screen.getByRole("list", { name: "Newest alerts" }));
    expect(alerts.getAllByRole("listitem")).toHaveLength(4);
    expect(alerts.getByText("Critical")).toBeInTheDocument();
    expect(alerts.getByText(/^Read, /)).toBeInTheDocument();
    fireEvent.click(alerts.getByRole("button", { name: /^Critical fake:b session died/ }));
    expect(screen.getByTestId("address")).toHaveTextContent("/alerts?alert=al_4");
  });

  it("halts from the Accounts card after asking, once, and the row and Needs attention say Halted with nothing marked Updated", async () => {
    open();
    await settled();
    expect(within(rowOf("fake:stopped")).queryByRole("button", { name: /^Halt/ })).toBeNull();
    fireEvent.click(within(rowOf("fake:a")).getByRole("button", { name: "Halt fake:a" }));
    const sheet = within(await screen.findByRole("dialog"));
    expect(sheet.getByText("Halt fake:a?")).toBeInTheDocument();
    expect(count("connectors halt")).toBe(0);
    fireEvent.click(sheet.getByRole("button", { name: "Halt fake:a" }));
    await waitFor(() => expect(within(rowOf("fake:a")).getByText("Halted")).toBeInTheDocument());
    expect(count("connectors halt")).toBe(1);
    expect(within(screen.getByRole("list", { name: "Needs attention" })).getByRole("button", { name: "Resume at PC fake:a" })).toBeInTheDocument();
    await waitFor(() => expect(within(figureOf("Accounts")).getByText("3 live money, 2 sandbox, 2 halted")).toBeInTheDocument());
    expect(screen.queryByText(/^Updated: /)).toBeNull();
  });

  it("keeps Halt off with the reason while the main does not answer", async () => {
    open({}, { blocked: "home-pc does not answer" });
    await settled();
    const halt = within(rowOf("fake:a")).getByRole("button", { name: "Halt fake:a" });
    expect(halt).toHaveAttribute("data-blocked");
    fireEvent.click(halt);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(count("connectors halt")).toBe(0);
  });

  it("marks what a re-read changed with Updated, notes an order that filled more, and Mark as seen clears the marks", async () => {
    open();
    await settled();
    pc.orders["fake:a"] = () => ok({ key: "fake:a", open_orders: [openOrder("1.5")], history: HISTORY });
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    expect(await screen.findByText("Sell order on ETHUSDT filled at 3,000")).toBeInTheDocument();
    expect(screen.getByText("1.5 of 2 filled on fake:a. The rest stays on the book.")).toBeInTheDocument();
    expect(await screen.findByText("Updated: Latest orders")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Mark as seen" }));
    expect(screen.queryByText(/^Updated: /)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /^Dismiss/ }));
    expect(screen.queryByText("Sell order on ETHUSDT filled at 3,000")).toBeNull();
  });

  it("keeps the other cards when the alerts fail alone, with their own Try again", async () => {
    open({ alerts: () => fail("NETWORK", "The alerts store is busy.") });
    await settled();
    expect(await screen.findByText("Alerts did not load")).toBeInTheDocument();
    expect(within(figureOf("Alerts unread")).getByText("-")).toBeInTheDocument();
    pc.alerts = () => ok(ALERTS);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("list", { name: "Newest alerts" })).toBeInTheDocument();
  });

  it("offers Add connection when there is no account, with no strip", async () => {
    open({ accounts: [] });
    expect(await screen.findByText("No accounts yet.")).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Live now" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Add connection" }));
    expect(screen.getByTestId("address")).toHaveTextContent("/live/connectors?view=export");
  });

  it("says what failed with Try again when the accounts did not load", async () => {
    open({ heads: () => fail("NETWORK", "Cannot reach the PC.") });
    expect(await screen.findByText("Live did not load")).toBeInTheDocument();
    expect(screen.getByText("Cannot reach the PC.")).toBeInTheDocument();
    pc.heads = undefined;
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await settled();
  });

  it("shows the paper session: its state, its id, the equity line that a key reads bar by bar, the drawdown and Open", async () => {
    open();
    await settled();
    expect(within(figureOf("Paper")).getByText("Running")).toBeInTheDocument();
    expect(within(figureOf("Paper")).getByText("equity 10,120.25, drawdown -1.27 %")).toBeInTheDocument();
    expect(screen.getByText("p_406287ca")).toBeInTheDocument();
    expect(screen.getByText("Drawdown -1.27 %")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /^Equity\. 3 values/ })).toBeInTheDocument();
    expect(pc.calls.filter((argv) => argv[0] === "paper").map((argv) => argv.map(String))).toEqual([["paper", "status"], ["paper", "table", "--limit", "120", "--", "equity"]]);
    fireEvent.click(screen.getByRole("button", { name: /^Open Paper$/ }));
    expect(screen.getByTestId("address")).toHaveTextContent("/research/runs?kind=paper");
  });

  it("has the paper session in the strip, between the accounts and the positions, and it opens the paper runs", async () => {
    open();
    await settled();
    expect(strip().getAllByRole("button").map((button) => /^(Accounts|Paper|Open positions|Orders today|Alerts)/.exec(button.textContent ?? "")?.[0])).toEqual(["Accounts", "Paper", "Open positions", "Orders today", "Alerts"]);
    expect(figureOf("Paper")).toHaveTextContent(/equity .*, drawdown /);
    fireEvent.click(figureOf("Paper"));
    expect(screen.getByTestId("address")).toHaveTextContent("/research/runs?kind=paper");
  });

  it("offers Start paper, and says when there is no session, with no equity read", async () => {
    open({ paper: () => fail("PAPER_STORE", "no paper state in this home") });
    await settled();
    expect(await screen.findByText("No paper session. Start one from a strategy or an alpha.")).toBeInTheDocument();
    expect(within(figureOf("Paper")).getByText("None")).toBeInTheDocument();
    expect(pc.calls.filter((argv) => argv[1] === "table")).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Start paper" }));
    expect(screen.getByTestId("address")).toHaveTextContent("/research/runs?kind=paper");
  });

  it("keeps the session's figures when its equity line does not read, and fails alone with its own Try again", async () => {
    open({ equity: () => fail("PAPER_STORE", "busy") });
    await settled();
    expect(screen.getByText("Equity 10,120.25")).toBeInTheDocument();
    cleanup();
    open({ paper: () => fail("NETWORK", "The paper store is busy.") });
    await settled();
    expect(await screen.findByText("Paper did not load")).toBeInTheDocument();
    expect(within(figureOf("Paper")).getByText("-")).toBeInTheDocument();
    pc.paper = () => ok(paperStatus());
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("p_406287ca")).toBeInTheDocument();
  });

  it("marks Paper Updated when a bar closed since the last read", async () => {
    open();
    await settled();
    pc.paper = () => ok(paperStatus({ equity: 10200, last_bar: ago(0) }));
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    expect(await screen.findByText("Updated: Paper")).toBeInTheDocument();
  });

  it("fails the Positions and the Latest orders cards on their own, each with its Try again, when no account answered", async () => {
    open({ snapshots: {} });
    expect(await screen.findByText("Positions did not load")).toBeInTheDocument();
    expect(screen.getByText("Latest orders did not load")).toBeInTheDocument();
    expect(screen.queryByText(/No open positions/)).toBeNull();
    expect(await screen.findByRole("list", { name: "Newest alerts" })).toBeInTheDocument();
    pc.snapshots = freshPc().snapshots;
    fireEvent.click(screen.getAllByRole("button", { name: "Try again" })[0] as HTMLElement);
    await settled();
    expect(screen.queryByText("Positions did not load")).toBeNull();
  });

  it("never reads an account whose connector was removed, and says so on its row", async () => {
    open({ accounts: [A, account("gone:x", "LIVE", { unavailable: { reason: "no installed connector 'gone'", plugin: "vth-gone" } })] });
    await waitFor(() => expect(within(rowOf("gone:x")).getByText("Not available")).toBeInTheDocument());
    expect(within(rowOf("gone:x")).getByText("Its connector is not installed")).toBeInTheDocument();
    expect(pc.calls.filter((argv) => argv[2] === "gone:x")).toEqual([]);
  });
});

// -- Vietnamese ------------------------------------------------------------------------------------------------------------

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
function held(text: string): boolean {
  const seen = new Set<string>();
  traceTranslations(seen);
  translate(text, "vi");
  traceTranslations(null);
  return seen.size > 0;
}
const missing = (texts: readonly string[]) => texts.filter((text) => !exempt(text) && !held(text)).sort();

describe("every text of the Live summary has a Vietnamese entry", () => {
  // The data of the PC (account keys, symbols, ids, the PC's own messages and alert subjects) is shown as it is.
  const own = (texts: string[]) =>
    texts.filter((text) => !/^p_|^mom_demo$|^Equity\. |^(fake|fake-otp)[:-]|^[A-Z]{2,}(USDT?)?( · fake:a)?$|^(open|past|refused|old)-|^\/|^Run r_|^Examples are ready|^fake:b session died/.test(text));

  it("with the strip, every card, Needs attention, a fill and an Updated mark", async () => {
    open();
    await settled();
    pc.orders["fake:a"] = () => ok({ key: "fake:a", open_orders: [openOrder("1.5")], history: HISTORY });
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await screen.findByText("Updated: Latest orders");
    expect(own(missing(textsOf(document.body)))).toEqual([]);
  });

  it("with the profits, and every reason of a dash", async () => {
    const reasons = ["no_mark", "bad_mark", "stale_mark", "no_average_price", "other_value", "fills_not_complete", "older_position", "open_at_day_start", "fee_in_asset", "other_currency", "moving", "different_venues"];
    const accounts = reasons.map((_, n) => account(`fake:r${n}`, n === 0 ? "LIVE" : "SANDBOX"));
    open({
      accounts,
      snapshots: Object.fromEntries(
        reasons.map((why, n) => [
          `fake:r${n}`,
          () => ok({ ...snapshot(`fake:r${n}`, "USD", "1", [known("BTCUSDT", "5", null, why)]), day: day(null, { fees_included: n % 2 === 0, unknown: { total_pnl: why } }) }),
        ]),
      ),
    });
    await waitFor(() => expect(screen.getAllByText(/^(?!The PC did not).*Trading day 2026-12-10, UTC/)).toHaveLength(reasons.length));
    expect(own(missing(textsOf(document.body)))).toEqual([]);
  });
});
