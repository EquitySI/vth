import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { driftOf } from "../src/api/connectors";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { HaltSheet } from "../src/components/halt/HaltSheet";
import { I18nBridge } from "../src/i18n";
import { TERMS } from "../src/i18n/terms";
import { translate } from "../src/i18n/translate";
import { vi as catalog } from "../src/i18n/vi";
import { I18nProvider } from "../src/lib/i18n";
import { tradingRoutes } from "../src/routes/trading";
import { buildAccountCenter, placedUnder } from "../src/screens/connectors/center";
import { marketValue } from "../src/screens/account-detail/format";
import { firstOrderId } from "../src/pages/Connectors";
import { initialTicket, ticketReducer, ticketState, type TicketUi } from "../src/screens/order-ticket/ticket";
import type { AccountRow, ConnectorInfo, ConnectorsView, VenueRow } from "../src/design/contract/connectors";

// The account center, an account's detail with its halt sheet and the order ticket (S-18 to S-20) on a fake PC that answers
// the `connectors` commands with recorded documents. Only the bundled `fake` and `fake-otp` connectors and the venue
// table of Spec 33 section 15.5 appear; nothing reaches a venue.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string, details?: Record<string, unknown>): Envelope => ({
  ok: false,
  schema: "vt.error.v1",
  error: { code, message, ...(details ? { details } : {}) },
});

// -- what the PC answers ---------------------------------------------------------------------------------------------

const CAPS = (perpetual: "yes" | "later" | "no") => ({ spot: "yes" as const, perpetual, margin: "later" as const, short: "later" as const });
const VENUES: VenueRow[] = [
  { venue: "dnse", name: "DNSE", group: "stock_brokers", region: "Vietnam", sandbox: "dnse-sandbox", live: "dnse", state: "built", capabilities: CAPS("no"), market_data: { source: "dnse", public: true } },
  { venue: "ssi", name: "SSI", group: "stock_brokers", region: "Vietnam", sandbox: null, live: "ssi", state: "built", capabilities: CAPS("no"), market_data: { source: "vietnam", public: true } },
  { venue: "alpaca", name: "Alpaca Markets", group: "stock_brokers", region: "United States", sandbox: "alpaca-sandbox", live: "alpaca", state: "planned", capabilities: CAPS("no"), market_data: { source: null, public: false } },
  { venue: "ibkr", name: "Interactive Brokers", group: "stock_brokers", region: "many markets", sandbox: "ibkr-sandbox", live: "ibkr", state: "planned", capabilities: CAPS("no"), market_data: { source: null, public: false } },
  { venue: "binance", name: "Binance", group: "crypto_exchanges", region: "global", sandbox: "binance-sandbox", live: "binance", state: "built", capabilities: CAPS("later"), market_data: { source: "binance", public: true } },
  { venue: "okx", name: "OKX", group: "crypto_exchanges", region: "global", sandbox: "okx-sandbox", live: "okx", state: "built", capabilities: CAPS("later"), market_data: { source: "okx", public: true } },
  { venue: "bybit", name: "Bybit", group: "crypto_exchanges", region: "global", sandbox: "bybit-sandbox", live: "bybit", state: "built", capabilities: CAPS("later"), market_data: { source: "bybit", public: true } },
  { venue: "bitget", name: "Bitget", group: "crypto_exchanges", region: "global", sandbox: "bitget-sandbox", live: "bitget", state: "planned", capabilities: CAPS("later"), market_data: { source: "bitget", public: true } },
  { venue: "gate", name: "Gate.io", group: "crypto_exchanges", region: "global", sandbox: "gate-sandbox", live: "gate", state: "planned", capabilities: CAPS("later"), market_data: { source: "gate", public: true } },
  { venue: "htx", name: "HTX", group: "crypto_exchanges", region: "global", sandbox: null, live: "htx", state: "planned", capabilities: CAPS("later"), market_data: { source: "htx", public: true } },
];

const KEY_FIELDS = [
  { name: "api_key", label: "API key", kind: "text", required: true, secret: false, pattern: null, help: "", placeholder: "", options: [] },
  { name: "api_secret", label: "API secret", kind: "secret", required: true, secret: true, pattern: null, help: "", placeholder: "", options: [] },
];
const CAPABILITIES = (environments: string[]) => ({ markets: [], order_types: ["MARKET", "LIMIT"], tifs: [], environments, supports_cancel: true, supports_partial_fill: true, supports_stream: false, instrument_source: "static", notes: "" });
const descriptor = (id: string, name: string, kind: string, venue: string, installed: boolean, extra: Record<string, unknown> = {}) => ({
  id,
  name,
  version: installed ? "1.0.0" : "",
  description: `${name} for tests`,
  fields: installed ? KEY_FIELDS : [],
  auth_steps: [],
  capabilities: CAPABILITIES(kind === "live" ? ["LIVE"] : kind === "sandbox" ? ["SANDBOX"] : ["SANDBOX", "LIVE"]),
  halves: [],
  kind,
  venue,
  installed,
  install: installed ? null : "vector-trading-connectors",
  ...extra,
});
const OTP_STEP = { id: "otp", kind: "challenge", title: "One-time code", description: "Enter the code the venue sent.", fields: [{ name: "otp", label: "One-time code", kind: "otp", required: true, secret: false, pattern: "^[0-9]{6}$", help: "Use 123456 for the fake connector.", placeholder: "", options: [] }], hint: null };
const CONNECTORS = [
  descriptor("binance", "Binance Spot", "live", "binance", false),
  descriptor("binance-sandbox", "Binance Spot (sandbox)", "sandbox", "binance", true),
  descriptor("bybit", "Bybit", "live", "bybit", false),
  descriptor("bybit-sandbox", "Bybit (sandbox)", "sandbox", "bybit", true),
  descriptor("dnse", "DNSE OpenAPI", "live", "dnse", false),
  descriptor("dnse-sandbox", "DNSE (sandbox)", "sandbox", "dnse", true),
  descriptor("fake", "Fake connector", "test", "fake", true),
  descriptor("fake-otp", "Fake connector with a one-time code", "test", "fake-otp", true, { auth_steps: [{ id: "credentials", kind: "credentials", title: "Credentials", description: "", fields: KEY_FIELDS, expires_at: null, hint: null }, OTP_STEP, { id: "complete", kind: "complete", title: "Done", description: "", fields: [], expires_at: null, hint: null }] }),
  descriptor("okx", "OKX Spot", "live", "okx", false),
  descriptor("okx-sandbox", "OKX Spot (sandbox)", "sandbox", "okx", true),
  descriptor("ssi", "SSI", "live", "ssi", false),
];

const account = (key: string, environment: "SANDBOX" | "LIVE", over: Record<string, unknown> = {}) => {
  const [connector = "", name = ""] = key.split(":");
  return {
    key, connector, account: name, environment, version: 1, fields: [], session: { present: true, expires_at: null }, pending: null,
    authenticated_at: "2026-12-10T08:00:00Z", live_enabled: false, max_order_value: "50", max_orders_per_day: 20, max_notional_per_day: "500",
    caps_currency: "USDT", created_at: "2026-12-09T08:00:00Z", updated_at: "2026-12-10T08:00:00Z", halted: false, strategy: null, ...over,
  };
};

const SNAPSHOT = {
  key: "fake:main", account_id: "main", environment: "SANDBOX", currency: "USDT", cash: "1234567.890", equity: "1234684.710", buying_power: "412.50", at: "2026-12-10T09:00:00Z",
  positions: [
    { symbol: "BTCUSDT", qty: "0.00120", avg_price: "97100.00", market_price: "97350.10", market_value: "116.82" },
    { symbol: "ETHUSDT", qty: "0.05000", avg_price: "3190.00", market_price: "3193.40", market_value: "159.67" },
  ],
};
const OPEN_ORDER = { client_order_id: "ui-20261210-0001", venue_order_id: "8812331", symbol: "BTCUSDT", side: "BUY", type: "LIMIT", qty: "0.00050", filled_qty: "0", limit_price: "96000.00", status: "NEW", updated_at: "2026-12-10T09:00:03Z" };
const FILL = { fill_id: "f_8812", client_order_id: "c-1", symbol: "BTCUSDT", side: "BUY", qty: "0.00120", price: "97100.00", fee: "0.00000120", fee_currency: "BTC", at: "2026-12-10T08:30:04Z" };
const INSTRUMENT = { symbol: "BTCUSDT", base: "BTC", quote: "USDT", kind: "spot", market: "spot", tick_size: "0.01", step_size: "0.00001", min_qty: "0.00001", max_qty: "9000", min_notional: "5" };

const orderResult = (live: boolean, over: Record<string, unknown> = {}) => ({
  key: "fake:main", environment: "SANDBOX", dry_run: !live, would_submit: true,
  request: {}, duplicate: false, problems: [],
  risk: { ok: true, cap: "50", currency: "USDT", order_value: "48.00", price: "96000.00", price_source: "limit", quote: null, checks: [{ name: "caps_currency", ok: true, detail: "USDT" }, { name: "max_order_value", ok: true, detail: "48.00 <= 50" }] },
  ack: live ? { client_order_id: "ui", venue_order_id: "V-1", status: "FILLED", submitted_at: "2026-12-10T09:05:00Z", warnings: [], duplicate: false } : null,
  ...over,
});

// -- the fake PC -------------------------------------------------------------------------------------------------------

interface Pc {
  calls: string[][];
  stdin: (string | undefined)[];
  accounts: ReturnType<typeof account>[];
  /** Held before the answer of a command, by its first two words. */
  hold: Record<string, () => Promise<void>>;
  /** `connectors submit` with `--live` answers with this. */
  send: () => Envelope;
  dry: () => Envelope;
  halt: () => Envelope;
  auth: (fields: Record<string, string> | null) => Envelope;
  list: Record<string, unknown> | null;
  /** What `connectors doctor` finds. */
  checks: { name: string; ok: boolean; detail: string; fix: string }[];
  fills: unknown[];
  /** What `live slot` says runs on the account. */
  slot: unknown;
  /** `connectors account`: the venue's snapshot with the PC's figures. */
  snapshot: (argv: string[]) => Envelope;
}

let pc: Pc;
const words = (argv: string[]) => argv.slice(0, 2).join(" ");
const count = (command: string) => pc.calls.filter((argv) => words(argv) === command).length;

const transport: Transport = {
  async run(argv, stdin) {
    pc.calls.push(argv);
    pc.stdin.push(stdin);
    await pc.hold[words(argv)]?.();
    switch (words(argv)) {
      case "connectors list":
        return ok(pc.list ?? { connectors: CONNECTORS, venues: VENUES });
      // The Add connection dialog over the accounts: no venue row here, the bundled test connectors from `connectors list`.
      case "connectors venues":
        return ok({ venues: [] });
      case "connectors accounts":
        return ok({ accounts: pc.accounts });
      case "connectors show":
        return ok(CONNECTORS.find((item) => item.id === argv[2]));
      case "connectors account":
        return pc.snapshot(argv);
      case "connectors orders":
        return ok({ key: argv[2], open_orders: [OPEN_ORDER], history: [] });
      case "connectors fills":
        return ok({ key: argv[2], fills: pc.fills, cursor: null });
      case "connectors doctor":
        return ok({ key: argv[2], ok: true, checks: pc.checks });
      case "live drift":
        return ok({ audit_found: true, alert: { state: "ok" }, summary: { orders: 4, sent: 4, arrival_slippage_bps: { weighted_bps: 3.2 } }, fills: { fill_rate: 1, reasons: {} }, notes: [] });
      case "connectors halt":
        return pc.halt();
      case "connectors remove":
        pc.accounts = pc.accounts.filter((row) => row.key !== argv[2]);
        return ok({ action: "remove", key: argv[2], removed: true });
      case "connectors resume":
        return ok({ action: "resume", key: argv[2], account: account(String(argv[2]), "SANDBOX") });
      case "connectors instruments":
        return ok({ connector: "fake", account: "main", instruments: [INSTRUMENT] });
      case "connectors submit":
        return argv.includes("--live") ? pc.send() : pc.dry();
      case "connectors cancel":
        return ok({ action: "cancel", key: argv[2], canceled: true, client_order_id: OPEN_ORDER.client_order_id });
      case "connectors add": {
        // `--verify`: signed in before it is kept.
        const signed = argv.includes("--verify");
        const added = account(`${argv[2]}:${argv[4]}`, "SANDBOX", signed ? {} : { session: { present: false, expires_at: null }, authenticated_at: null, pending: null });
        pc.accounts = [...pc.accounts, added];
        return ok({ action: "add", key: added.key, account: added, step: null });
      }
      case "connectors auth":
        return pc.auth(stdin ? (JSON.parse(stdin) as Record<string, string>) : null);
      // The account detail's Strategy blocks (NEXT-50) read the account's changes and the saved strategies: none here.
      case "strategies history":
        return ok({ account: argv[2], items: [] });
      case "strategies list":
        return ok({ items: [] });
      // The account's Run slot (UX-08l): nothing runs on these accounts.
      case "live slot":
        return ok({ account: argv[2], environment: "SANDBOX", halted: false, slot: pc.slot, pending: null, sources: [], source: null, choices: [], change: { assign: "strategies assign", stop: "strategies unassign", no_gates: false } });
      default:
        return fail("UNEXPECTED", argv.join(" "));
    }
  },
  stream(argv, onEvent) {
    pc.calls.push(argv);
    pc.stdin.push(undefined);
    // The health check streams `check` events, one per check done, then ends with its document.
    if (words(argv) === "connectors doctor") {
      const checks = pc.checks;
      const done = (async () => {
        for (const [index, check] of checks.entries()) {
          onEvent({ event: "check", done: index + 1, total: checks.length, check: check.name, ok: check.ok });
          // Held after the first check: the page shows how many are done.
          if (index === 0) await pc.hold["doctor steps"]?.();
        }
        return ok({ key: argv[2], ok: checks.every((check) => check.ok), checks });
      })();
      return { cancel() {}, done };
    }
    return { cancel() {}, done: Promise.resolve(ok({})) };
  },
};

const FAKE_MAIN = account("fake:main", "SANDBOX");
const LEGACY = account("bybit:main", "SANDBOX");

let router: ReturnType<typeof createMemoryRouter>;

function Probe() {
  const here = useLocation();
  return (
    <>
      <output data-testid="address">{here.pathname + here.search}</output>
      <Outlet />
    </>
  );
}

function open(address: string, partial: Partial<Pc> = {}) {
  pc = {
    calls: [], stdin: [], accounts: [FAKE_MAIN, LEGACY], hold: {}, list: null, checks: [{ name: "auth", ok: true, detail: "session valid", fix: "" }], fills: [FILL], slot: null, snapshot: () => ok(SNAPSHOT),
    send: () => ok(orderResult(true)), dry: () => ok(orderResult(false)),
    halt: () => ok({ action: "halt", key: "fake:main", account: account("fake:main", "SANDBOX", { halted: true }) }),
    auth: () => ok({ key: "fake:new", authenticated: true, step: null, account: account("fake:new", "SANDBOX") }),
    ...partial,
  };
  // An object of its own: the page remembers a server that refused the day.
  setTransport({ ...transport });
  router = createMemoryRouter([{ element: <Probe />, children: tradingRoutes }], { initialEntries: [address] });
  return render(
    <I18nProvider>
      <I18nBridge>
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <RouterProvider router={router} />
        </QueryClientProvider>
      </I18nBridge>
    </I18nProvider>,
  );
}

const gateOf = () => {
  let release: () => void = () => undefined;
  const held = new Promise<void>((resolve) => (release = resolve));
  return { held: () => held, release };
};

beforeEach(() => {
  setTransport(transport);
});
afterEach(() => {
  cleanup();
  setTransport(null);
});

const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));

// -- the account center ------------------------------------------------------------------------------------------------

describe("the account center", () => {
  const table = (name: string) => screen.getByRole("table", { name });
  const rowMenu = async (key: string, item: string) => {
    fireEvent.click(await screen.findByRole("button", { name: `Actions of ${key}` }));
    fireEvent.click(await screen.findByRole("menuitem", { name: item }));
  };

  it("lists every account in one table and the venues in another, each venue Connected or Not connected in words", async () => {
    open("/live/accounts");
    await screen.findByRole("table", { name: "Accounts" });
    expect(within(table("Accounts")).getByRole("button", { name: "Open account fake:main" })).toBeInTheDocument();
    expect(within(table("Accounts")).getByRole("button", { name: "Open account bybit:main" })).toBeInTheDocument();
    const venues = table("Venues");
    for (const name of ["DNSE", "SSI", "Alpaca Markets", "Interactive Brokers", "Binance", "OKX", "Bybit", "Bitget", "Gate.io", "HTX"]) {
      expect(within(venues).getByRole("button", { name: `Show the accounts of ${name}` })).toBeInTheDocument();
    }
    // Bybit holds the old sandbox account and the test connector holds fake:main: both Connected. The planned venues say so.
    expect(within(venues).getAllByText("Connected")).toHaveLength(2);
    expect(within(venues).getAllByText("Planned: not built yet")).toHaveLength(5);
    expect(count("connectors list")).toBe(1);
    // One read for the tables, one for the watch's first look (its baseline); never a venue.
    expect(count("connectors accounts")).toBe(2);
  });

  it("says Sandbox and Live in words on an account, and narrows the accounts to the venue whose row is opened", async () => {
    open("/live/accounts", { accounts: [FAKE_MAIN, LEGACY, account("okx:desk", "LIVE", { live_enabled: true })] });
    await screen.findByRole("table", { name: "Accounts" });
    expect(within(table("Accounts")).getAllByText("Live")).toHaveLength(1);
    expect(within(table("Accounts")).getAllByText("Sandbox")).toHaveLength(2);
    fireEvent.click(within(table("Venues")).getByRole("button", { name: "Show the accounts of OKX" }));
    await waitFor(() => expect(within(table("Accounts")).queryByRole("button", { name: "Open account fake:main" })).not.toBeInTheDocument());
    expect(within(table("Accounts")).getByRole("button", { name: "Open account okx:desk" })).toBeInTheDocument();
    expect(screen.getByText("1 of 3 accounts")).toBeInTheDocument();
  });

  it("says each account's last health check in the Health column: OK, Warning or Not checked", async () => {
    const health = (state: string) => ({ health: { state, at: "2026-12-10T08:00:00Z", ok: state === "ok", failed: state === "warning" ? ["session"] : [] } });
    open("/live/accounts", { accounts: [account("fake:main", "SANDBOX", health("ok")), account("okx:desk", "LIVE", health("warning")), LEGACY] });
    await screen.findByRole("table", { name: "Accounts" });
    const rowOf = (key: string) => within(table("Accounts")).getByRole("button", { name: `Open account ${key}` }).closest("tr") as HTMLElement;
    expect(within(rowOf("fake:main")).getByText("OK")).toBeInTheDocument();
    expect(within(rowOf("okx:desk")).getByText("Warning")).toBeInTheDocument();
    expect(within(rowOf(LEGACY.key)).getByText("Not checked")).toBeInTheDocument();
  });

  it("places an account by its own environment and its connector row's venue", () => {
    const connectors = CONNECTORS.map((item) => ({ id: item.id, name: item.name, description: "", capabilities: { environments: item.capabilities.environments, order_types: ["MARKET", "LIMIT"] }, halves: [], kind: item.kind, venue: item.venue, installed: item.installed, install: item.install })) as ConnectorInfo[];
    const rows = (list: ReturnType<typeof account>[]) => list.map((item) => ({ ...item, status: "ready", strategy: null, caps_currency: item.caps_currency, max_order_value: item.max_order_value, session: { present: true, expires_at: null } })) as unknown as AccountRow[];
    const view: ConnectorsView = { connectors, venues: VENUES, accounts: rows([LEGACY, account("bybit-sandbox:new", "SANDBOX"), account("fake:main", "SANDBOX")]) };
    const center = buildAccountCenter(view);
    const bybit = center.groups.flatMap((group) => group.venues).find((card) => card.venue === "bybit");
    expect(bybit?.accounts.map((item) => [item.key, item.connector, item.environment])).toEqual([
      ["bybit:main", "bybit-sandbox", "SANDBOX"],
      ["bybit-sandbox:new", "bybit-sandbox", "SANDBOX"],
    ]);
    expect(bybit?.live).toMatchObject({ id: "bybit", installed: false });
    expect(center.groups.map((group) => group.group)).toEqual(["stock_brokers", "crypto_exchanges", "test_connectors"]);
    expect(placedUnder({ connector: "bybit", environment: "LIVE" }, VENUES[6])).toBe("bybit");
    expect(placedUnder({ connector: "ssi", environment: "SANDBOX" }, VENUES[1])).toBe("ssi");
  });

  it("draws the loading table with its name on the first read", async () => {
    const gate = gateOf();
    const view = open("/live/accounts", { hold: { "connectors list": gate.held } });
    expect(await screen.findByRole("status", { name: "Loading the accounts" })).toBeInTheDocument();
    await act(async () => gate.release());
    await screen.findByRole("table", { name: "Venues" });
    expect(screen.queryByRole("status", { name: "Loading the accounts" })).not.toBeInTheDocument();
    view.unmount();
  });

  it("shows the venues with no state when only `connectors accounts` fails", async () => {
    open("/live/accounts");
    cleanup();
    const failing: Transport = { ...transport, async run(argv, stdin) { return words(argv) === "connectors accounts" ? fail("CONNECTOR_ERROR", "the accounts are not readable") : transport.run(argv, stdin); } };
    setTransport(failing);
    router = createMemoryRouter([{ element: <Probe />, children: tradingRoutes }], { initialEntries: ["/live/accounts"] });
    render(
      <I18nProvider>
        <I18nBridge>
          <QueryClientProvider client={new QueryClient()}>
            <RouterProvider router={router} />
          </QueryClientProvider>
        </I18nBridge>
      </I18nProvider>,
    );
    expect(await screen.findByText("The accounts did not load")).toBeInTheDocument();
    expect(within(table("Venues")).getByRole("button", { name: "Show the accounts of DNSE" })).toBeInTheDocument();
    expect(within(table("Venues")).queryByText("Connected")).not.toBeInTheDocument();
  });

  it("opens the Add connection dialog over the accounts, from the header or from a venue's row", async () => {
    open("/live/accounts");
    await screen.findByRole("table", { name: "Venues" });
    await rowMenu("dnse", "Add account");
    await waitFor(() => expect(screen.getByTestId("address")).toHaveTextContent("/live/accounts?add=dnse"));
    press("Add account");
    await waitFor(() => expect(screen.getByTestId("address")).toHaveTextContent(/^\/live\/accounts\?add=$/));
    expect(await screen.findByRole("dialog", { name: "Add account" })).toBeInTheDocument();
    expect(count("connectors add")).toBe(0);
  });

  it("adds an account in that dialog: Save with `--verify`, then the new account is listed", async () => {
    open("/live/accounts?add=fake");
    const dialog = await screen.findByRole("dialog", { name: "Add account" });
    await waitFor(() => expect(within(dialog).getByLabelText("Account name")).toHaveValue("main-2"));
    fireEvent.change(within(dialog).getByLabelText("API key"), { target: { value: "key-1" } });
    fireEvent.change(within(dialog).getByLabelText("API secret"), { target: { value: "s3cr3t" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await screen.findByText("fake:main-2 is connected")).toBeInTheDocument();
    expect(pc.calls.find((argv) => words(argv) === "connectors add")).toEqual(["connectors", "add", "fake", "--account", "main-2", "--verify", "--fields-file", "-"]);
    const added = screen.getByRole("dialog", { name: "Connection added" });
    fireEvent.click(within(added).getAllByRole("button", { name: "Close" }).at(-1) as HTMLElement);
    await waitFor(() => expect(screen.getByTestId("address")).toHaveTextContent(/^\/live\/accounts$/));
    expect(await screen.findByRole("button", { name: "Open account fake:main-2" })).toBeInTheDocument();
  });

  it("connects an account from its row: the stored credentials, then the code the venue asks for, never in the arguments", async () => {
    let step = 0;
    open("/live/accounts", {
      accounts: [FAKE_MAIN, account("fake-otp:desk", "SANDBOX", { session: { present: false, expires_at: null } })],
      auth: (fields) => {
        step += 1;
        return step === 1
          ? ok({ key: "fake-otp:desk", authenticated: false, step: OTP_STEP, account: account("fake-otp:desk", "SANDBOX") })
          : fields?.otp === "123456"
            ? ok({ key: "fake-otp:desk", authenticated: true, step: null, account: account("fake-otp:desk", "SANDBOX") })
            : fail("CONNECTOR_AUTH_FAILED", "the one-time code was rejected");
      },
    });
    await screen.findByRole("table", { name: "Accounts" });
    await rowMenu("fake-otp:desk", "Connect");
    const dialog = await screen.findByRole("dialog", { name: "Connect fake-otp:desk" });
    await waitFor(() => expect(screen.getByTestId("address")).toHaveTextContent(/^\/live\/accounts\?account=fake-otp:desk$/));
    const first = pc.calls.find((argv) => words(argv) === "connectors auth") ?? [];
    expect(first).toEqual(["connectors", "auth", "fake-otp:desk"]);
    fireEvent.change(within(dialog).getByLabelText("Code"), { target: { value: "000000" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Verify" }));
    expect(await within(dialog).findByText("The code was not accepted")).toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText("Code"), { target: { value: "123456" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Verify" }));
    expect(await screen.findByText("fake-otp:desk is connected")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(pc.calls.flat().join(" ")).not.toContain("123456");
    expect(pc.stdin.filter((text) => text !== undefined && text.includes("otp"))).toHaveLength(2);
  });

  it("an account whose connector was removed says why, and offers Remove only: no Connect, health check or order", async () => {
    const gone = { reason: "no installed connector 'gone'", plugin: "acme-connector" };
    open("/live/accounts", { accounts: [FAKE_MAIN, account("gone:x", "LIVE", { session: { present: false, expires_at: null }, unavailable: gone })] });
    await screen.findByRole("table", { name: "Accounts" });
    fireEvent.click(await screen.findByRole("button", { name: "Not available. Why" }));
    expect(await screen.findByText("no installed connector 'gone'. Install acme-connector to use the account again, or remove the account.")).toBeInTheDocument();
    // Its venue is none of the table's, and it is not a test connector.
    expect(within(table("Venues")).getByText("Other connectors")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Actions of gone:x" }));
    const menu = await screen.findByRole("menu");
    expect(within(menu).queryByText("Connect")).toBeNull();
    expect(within(menu).queryByText("Run health check")).toBeNull();
    fireEvent.click(within(menu).getByText("Remove"));
    const dialog = await screen.findByRole("dialog", { name: "Remove gone:x?" });
    expect(count("connectors remove")).toBe(0);
    const remove = within(dialog).getByRole("button", { name: "Remove account" });
    fireEvent.click(remove);
    fireEvent.click(remove);
    await waitFor(() => expect(screen.queryByRole("button", { name: "Open account gone:x" })).toBeNull());
    expect(pc.calls.filter((argv) => words(argv) === "connectors remove")).toEqual([["connectors", "remove", "gone:x", "--yes"]]);
  });

  it("says why a venue is not connected with the step that installs it, and offers no Add account there", async () => {
    open("/live/accounts");
    await screen.findByRole("table", { name: "Venues" });
    fireEvent.click(await screen.findByRole("button", { name: "Actions of ssi" }));
    const menu = await screen.findByRole("menu");
    expect(within(menu).queryByText("Add account")).toBeNull();
    expect(within(table("Venues")).getAllByText("Not installed")[0]?.closest("[title]")).toHaveAttribute("title");
  });

  it("runs the health check from an account's row: `connectors doctor KEY` again, each check OK or Not OK in words", async () => {
    open("/live/accounts");
    await screen.findByRole("table", { name: "Accounts" });
    await rowMenu("fake:main", "Run health check");
    await waitFor(() => expect(count("connectors doctor")).toBe(2));
    expect(await screen.findByText("All OK")).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "Health checks" })).getByText("OK")).toBeInTheDocument();
    expect(screen.getByText(/^Checked /)).toBeInTheDocument();
  });

  it("an address with `&health=1` runs the check once as the account opens, then leaves the address", async () => {
    open("/live/accounts?account=fake:main&health=1");
    await waitFor(() => expect(count("connectors doctor")).toBe(2));
    await waitFor(() => expect(screen.getByTestId("address")).toHaveTextContent(/^\/live\/accounts\?account=fake:main$/));
    expect(await screen.findByText("All OK")).toBeInTheDocument();
  });

  it("a row's Run health check opens the account at `&health=1`", async () => {
    const history: string[] = [];
    open("/live/accounts");
    router.subscribe((state) => history.push(state.location.search));
    await screen.findByRole("table", { name: "Accounts" });
    await rowMenu("fake:main", "Run health check");
    await waitFor(() => expect(history).toContain("?account=fake:main&health=1"));
  });
});

// -- the account page: steps, session, new fills, the Run card read again ------------------------------------------------

describe("the account page", () => {
  const NO_SESSION = { session: { present: false, expires_at: null }, authenticated_at: null };
  const LATER_FILL = { ...FILL, fill_id: "f_9001", client_order_id: "c-2", side: "SELL", symbol: "ETHUSDT", at: "2026-12-10T09:30:00Z" };
  const RUNNING = (at: string) => ({
    account: "fake:main", source: "strategy", name: "crypto_core", strategy: "crypto_core@2", version: 2, members: 1, member_names: ["mom_demo"],
    symbols: ["BTCUSDT"], mode: "paper", since: "2026-12-04T00:00:00Z", last_signal: { at, text: "BTCUSDT +0.4000" }, record: null, gates: [],
    can_roll_back: false, later: false,
  });

  it("says how many health checks are done of how many while they run", async () => {
    const gate = gateOf();
    const check = (name: string) => ({ name, ok: true, detail: "fine", fix: "" });
    open("/live/accounts?account=fake:main", { checks: [check("fields"), check("session"), check("venue")], hold: { "doctor steps": gate.held } });
    fireEvent.click(await screen.findByRole("button", { name: "Run health check" }));
    expect(await screen.findByRole("progressbar", { name: "Health check, 1 of 3 done" })).toBeInTheDocument();
    const steps = within(screen.getByRole("list", { name: "The checks that run" })).getAllByRole("listitem");
    expect(steps.map((step) => step.getAttribute("data-state"))).toEqual(["done", "running", "waiting"]);
    await act(async () => gate.release());
    expect(await screen.findByText("All OK")).toBeInTheDocument();
    expect(screen.queryByRole("progressbar", { name: /^Health check/ })).not.toBeInTheDocument();
  });

  it("says when the session expires", async () => {
    const ends = new Date(Date.now() + (3 * 60 + 12) * 60_000 + 20_000).toISOString();
    open("/live/accounts?account=fake:main", { accounts: [account("fake:main", "SANDBOX", { session: { present: true, expires_at: ends } })] });
    expect(await screen.findByText("Session expires in 3h 12m")).toBeInTheDocument();
  });

  it("a fill a later read finds is New, with its notice; the first read's fills are not", async () => {
    open("/live/accounts?account=fake:main", {
      accounts: [account("fake:main", "SANDBOX", NO_SESSION)],
      auth: () => {
        pc.accounts = [account("fake:main", "SANDBOX")];
        return ok({ key: "fake:main", authenticated: true, step: null, account: account("fake:main", "SANDBOX") });
      },
    });
    await waitFor(() => expect(count("connectors fills")).toBe(1));
    await screen.findAllByRole("button", { name: "Connect fake:main" });
    expect(screen.queryByText("New")).not.toBeInTheDocument();
    pc.fills = [LATER_FILL, FILL];
    fireEvent.click((await screen.findAllByRole("button", { name: "Connect fake:main" }))[0] as HTMLElement);
    expect(await screen.findByText(/^Sell order on ETHUSDT filled at /)).toBeInTheDocument();
    const fills = await screen.findByRole("table", { name: "Fills" });
    expect(within(fills).getAllByText("New")).toHaveLength(1);
    expect(within(within(fills).getByText("New").closest("tr") as HTMLElement).getByText("ETHUSDT")).toBeInTheDocument();
  });

  it("a portfolio in the slot is marked not available yet, and nothing can be rolled back or stopped", async () => {
    open("/live/accounts?account=fake:main", { slot: { ...RUNNING("2026-12-10T00:00:00Z"), later: true, can_roll_back: true } });
    expect(await screen.findByText("A portfolio is not available yet")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Stop fake:main" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Roll back fake:main" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Change fake:main" })).toBeDisabled();
  });

  it("an address that asks to change a portfolio in the slot opens no change flow", async () => {
    open("/live/accounts?account=fake:main&run=change", { slot: { ...RUNNING("2026-12-10T00:00:00Z"), later: true } });
    expect(await screen.findByText("A portfolio is not available yet")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("the Run card says Paper or Live with the chosen symbol, and keeps the words of today without a choice", async () => {
    const running = { ...RUNNING("2026-12-10T00:00:00Z"), symbols: ["BTCUSDT", "ETHUSDT"] };
    open("/live/accounts?account=fake:main", { slot: { ...running, run_mode: "paper", picked: ["ETHUSDT"] } });
    expect(await screen.findByText("Paper: no order is sent")).toBeInTheDocument();
    expect(screen.getByText("Paper")).toBeInTheDocument();
    expect(screen.getByText("Target")).toBeInTheDocument();
    expect(screen.queryByText("BTCUSDT, ETHUSDT")).toBeNull();
    cleanup();
    open("/live/accounts?account=fake:main", { slot: { ...running, run_mode: "live", picked: null } });
    expect(await screen.findByText("Live: orders go to the demo venue")).toBeInTheDocument();
    expect(screen.getByText("BTCUSDT, ETHUSDT")).toBeInTheDocument();
    cleanup();
    open("/live/accounts?account=fake:main", { slot: running });
    expect(await screen.findByText("Sandbox: orders go to the venue's sandbox, no real money")).toBeInTheDocument();
    expect(screen.queryByText(/no order is sent|demo venue/)).toBeNull();
  });

  it("Stop asks first, with the first action focused", async () => {
    open("/live/accounts?account=fake:main", { slot: RUNNING("2026-12-10T00:00:00Z") });
    fireEvent.click(await screen.findByRole("button", { name: "Stop fake:main" }));
    const dialog = await screen.findByRole("dialog", { name: "Stop what runs on fake:main?" });
    expect(within(dialog).getByRole("button", { name: "Cancel" })).toHaveFocus();
  });

  it("the time of an open order and of a fill stays on one line", async () => {
    open("/live/accounts?account=fake:main");
    const orders = await screen.findByRole("table", { name: "Open orders" });
    expect(orders.querySelectorAll("[data-nowrap]").length).toBeGreaterThan(0);
    expect((await screen.findByRole("table", { name: "Fills" })).querySelectorAll("[data-nowrap]").length).toBeGreaterThan(0);
  });

  it("reads the Run card again when the account changes, and says a new last signal", async () => {
    open("/live/accounts?account=fake:main", {
      accounts: [account("fake:main", "SANDBOX", NO_SESSION)],
      auth: () => ok({ key: "fake:main", authenticated: true, step: null, account: account("fake:main", "SANDBOX") }),
      slot: RUNNING("2026-12-10T00:00:00Z"),
    });
    expect(await screen.findByText("BTCUSDT +0.4000")).toBeInTheDocument();
    const reads = count("live slot");
    pc.slot = RUNNING("2026-12-10T01:00:00Z");
    fireEvent.click((await screen.findAllByRole("button", { name: "Connect fake:main" }))[0] as HTMLElement);
    await waitFor(() => expect(count("live slot")).toBeGreaterThan(reads));
    expect(await screen.findByText("New")).toBeInTheDocument();
  });
});

// -- the account detail and the halt sheet -------------------------------------------------------------------------------

describe("an account's detail", () => {
  it("shows the money, positions, open orders, fills, checks and drift as the PC wrote them", async () => {
    open("/live/accounts?account=fake:main");
    expect(await screen.findByText("Balances and positions")).toBeInTheDocument();
    // Money is shown as given: only separators are added, no digit is rounded or dropped.
    expect(await screen.findByText("1,234,567.890 USDT")).toBeInTheDocument();
    expect(screen.getByText("412.50 USDT")).toBeInTheDocument();
    expect(screen.getAllByText("97,100.00").length).toBeGreaterThan(0);
    expect(screen.getAllByText("0.00120")).toHaveLength(2);
    expect(screen.getByText("0.00000120 BTC")).toBeInTheDocument();
    expect(screen.getByText("276.49 in 2 positions")).toBeInTheDocument();
    expect(await screen.findByText("Within range")).toBeInTheDocument();
    expect(screen.getByText("3.2 bps")).toBeInTheDocument();
    expect(screen.getByText("ui-20261210-0001")).toBeInTheDocument();
    expect(count("connectors account")).toBe(1);
    expect(pc.calls).toContainEqual(["connectors", "orders", "fake:main", "--open"]);
  });

  // The figures of Spec 33 section 10.3, as the PC writes them.
  const held = { mark_at: "2026-12-10T09:00:00Z", mark_source: "venue", average_source: "venue", unknown: {} };
  const today = { date: "2026-12-10", timezone: "Asia/Ho_Chi_Minh", start: "2026-12-09T17:00:00Z", read_through: "2026-12-10T09:00:01Z", symbols: [] };
  const about = (label: string) => screen.findByRole("button", { name: `About ${label}` });
  const figure = async (label: string) => (await about(label)).closest("dd")?.parentElement as HTMLElement;

  it("shows the profit of the account and of each position with its sign, its day and the time of its mark", async () => {
    const positions = [{ ...SNAPSHOT.positions[0], ...held, notional: "116.82", unrealized_pnl: "500" }, { ...SNAPSHOT.positions[1], ...held, notional: "159.67", unrealized_pnl: "-20.5" }];
    const document_ = { ...SNAPSHOT, positions, totals: { notional: "276.49", unrealized_pnl: "479.5", unknown: {} }, day: { ...today, realized_pnl: "-12.25", fees: null, fees_included: false, total_pnl: "0", unknown: { fees: "other_currency" } } };
    open("/live/accounts?account=fake:main", { snapshot: () => ok(document_) });
    expect(within(await figure("Unrealized P&L")).getByText("+479.5 USDT")).toHaveAttribute("data-tone", "success");
    expect(within(await figure("Realized P&L (day)")).getByText("-12.25 USDT")).toHaveAttribute("data-tone", "danger");
    expect(await about("Realized P&L (day)")).toHaveAccessibleDescription("Trading day 2026-12-10, Asia/Ho_Chi_Minh. Before fees");
    expect(within(await figure("Day P&L")).getByText("0 USDT")).not.toHaveAttribute("data-tone");
    expect(within(await figure("Notional total")).getByText("276.49 USDT")).toBeInTheDocument();
    const table = within(screen.getByRole("table", { name: "Positions" }));
    expect(table.getByRole("columnheader", { name: /^P&L \(USDT\)/ })).toBeInTheDocument();
    expect(table.getByText("+500")).toHaveAttribute("data-tone", "success");
    expect(table.getByText("-20.5")).toHaveAttribute("data-tone", "danger");
    expect(table.getByRole("button", { name: "97,350.10" })).toHaveAccessibleDescription("Read at 09:00:00 UTC");
    expect(pc.calls).toContainEqual(["connectors", "account", "fake:main", "--day"]);
  });

  it("shows a dash with its reason for every figure that is not known", async () => {
    const none = { notional: "116.82", average_source: null, unrealized_pnl: null, unknown: { unrealized_pnl: "no_average_price", average_source: "no_average_price" } };
    const document_ = {
      ...SNAPSHOT, positions: [{ ...SNAPSHOT.positions[0], ...held, ...none }], totals: { notional: "116.82", unrealized_pnl: null, unknown: { unrealized_pnl: "no_average_price" } },
      day: { ...today, timezone: "UTC", realized_pnl: null, fees: null, fees_included: null, total_pnl: null, unknown: { realized_pnl: "fills_not_complete", total_pnl: "fills_not_complete", fees: "fills_not_complete" } },
    };
    open("/live/accounts?account=fake:main", { snapshot: () => ok(document_) });
    expect(within(await figure("Unrealized P&L")).getByText("-")).toBeInTheDocument();
    expect(await about("Unrealized P&L")).toHaveAccessibleDescription("Profit or loss on what is still held. The venue gives no average price");
    for (const label of ["Realized P&L (day)", "Day P&L"]) {
      expect(within(await figure(label)).getByText("-")).toBeInTheDocument();
      expect(await about(label)).toHaveAccessibleDescription("Trading day 2026-12-10, UTC. Not every fill of the day is known");
    }
    const table = within(screen.getByRole("table", { name: "Positions" }));
    expect(table.getByText("Not given by the venue")).toBeInTheDocument();
    expect(table.queryByText("97,100.00")).toBeNull();
    expect(table.getByRole("button", { name: "-" })).toHaveAccessibleDescription("The venue gives no average price");
  });

  it("reads an account of an older vth, which has no figures, as dashes", async () => {
    open("/live/accounts?account=fake:main", { snapshot: (argv) => (argv.includes("--day") ? fail("USAGE", "No such option: --day") : ok(SNAPSHOT)) });
    for (const label of ["Unrealized P&L", "Realized P&L (day)", "Day P&L", "Notional total"]) {
      expect(within(await figure(label)).getByText("-")).toBeInTheDocument();
      expect((await about(label)).getAttribute("aria-describedby")).toBeTruthy();
      expect(await about(label)).toHaveAccessibleDescription(/The PC did not give this figure$/);
    }
    expect(within(screen.getByRole("table", { name: "Positions" })).getByText("97,100.00")).toBeInTheDocument();
  });

  it("draws each block's loading part with its name, and a second read keeps the data", async () => {
    const gate = gateOf();
    open("/live/accounts?account=fake:main", { hold: { "connectors account": gate.held } });
    expect(await screen.findByRole("status", { name: "Loading the balances and positions" })).toBeInTheDocument();
    expect(await screen.findByText("ui-20261210-0001")).toBeInTheDocument();
    await act(async () => gate.release());
    expect(await screen.findByText("1,234,567.890 USDT")).toBeInTheDocument();
  });

  it("says a drift value it does not know with its reason, never as 0", () => {
    expect(driftOf({ audit_found: true, alert: { state: "unknown" }, summary: { orders: 2, sent: 0, arrival_slippage_bps: { weighted_bps: null } }, fills: { fill_rate: null, reasons: { fill_rate: "no order was sent" } }, notes: [] })).toEqual({
      alert: "unknown", weighted_bps: null, fill_rate: null, orders: 2, sent: 0, reason: "no order was sent",
    });
    expect(driftOf({ audit_found: false })).toBeNull();
  });

  it("adds money exactly, in decimals and never in floats", () => {
    expect(marketValue([{ market_value: "116.82" }, { market_value: "159.67" }])).toBe("276.49");
    expect(marketValue([{ market_value: "0.1" }, { market_value: "0.2" }])).toBe("0.3");
    expect(marketValue([{ market_value: "1e21" }, { market_value: "10.005" }])).toBe("10.005");
    expect(marketValue([{ market_value: "9007199254740993.01" }, { market_value: "0.02" }])).toBe("9007199254740993.03");
    expect(marketValue([])).toBe("0");
  });

  it("asks with the halt sheet, sends `connectors halt KEY` once on a double press, and shows halted", async () => {
    const gate = gateOf();
    open("/live/accounts?account=fake:main", { hold: { "connectors halt": gate.held } });
    await screen.findByText("Balances and positions");
    press("Halt account fake:main");
    const sheet = await screen.findByRole("dialog");
    expect(within(sheet).getByRole("heading", { name: "Halt fake:main?" })).toBeInTheDocument();
    expect(within(sheet).getByText("New orders stop until someone resumes it on the PC.")).toBeInTheDocument();
    const confirm = within(sheet).getByRole("button", { name: "Halt fake:main" });
    fireEvent.click(confirm);
    fireEvent.click(confirm);
    expect(await within(sheet).findByText("Halting...")).toBeInTheDocument();
    fireEvent.click(within(sheet).getByRole("button", { name: /Halting/ }));
    await act(async () => gate.release());
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(pc.calls.filter((argv) => words(argv) === "connectors halt")).toEqual([["connectors", "halt", "fake:main"]]);
    expect(await screen.findAllByText("Halted")).not.toHaveLength(0);
  });

  it("leaves a halt that was cancelled unsent", async () => {
    open("/live/accounts?account=fake:main");
    await screen.findByText("Balances and positions");
    press("Halt account fake:main");
    const sheet = await screen.findByRole("dialog");
    fireEvent.click(within(sheet).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(count("connectors halt")).toBe(0);
  });

  it("reports the answer or the error of the halt sheet it was built for, and never resumes", async () => {
    const onDone = vi.fn();
    const onError = vi.fn();
    const halt = vi.fn().mockRejectedValueOnce(new Error("boom")).mockResolvedValue({ key: "fake:main", status: "halted" });
    render(
      <I18nProvider>
        <HaltSheet account="fake:main" environment="LIVE" halt={halt} onDone={onDone} onError={onError} />
      </I18nProvider>,
    );
    expect(screen.getByText("This is a live account: real money.", { exact: false })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Halt fake:main" }));
    expect(await screen.findByText("fake:main was not halted")).toBeInTheDocument();
    expect(onError).toHaveBeenCalledTimes(1);
    expect(onDone).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Halt fake:main" }));
    await waitFor(() => expect(onDone).toHaveBeenCalledWith({ key: "fake:main", status: "halted" }));
    expect(halt).toHaveBeenCalledTimes(2);
    expect(count("connectors resume")).toBe(0);
  });

  it("offers Connect, and the venue's own steps, when the account has no session", async () => {
    open("/live/accounts?account=fake:main", { accounts: [account("fake:main", "SANDBOX", { session: { present: false, expires_at: null }, authenticated_at: null })] });
    expect(await screen.findByText("Connect to read this account")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Connect fake:main" })).toHaveLength(2);
    expect(screen.getByRole("button", { name: "Sign in step by step fake:main" })).toBeInTheDocument();
    expect(count("connectors auth")).toBe(0);
  });

  it("an account that already waits for its code opens the code dialog on Connect, with no login sent", async () => {
    const waiting = account("fake-otp:desk", "SANDBOX", { session: { present: false, expires_at: null }, authenticated_at: null, pending: { step_id: "otp", started_at: "2026-12-10T08:00:00Z", expires_at: new Date(Date.now() + 90_000).toISOString() } });
    open("/live/accounts?account=fake-otp:desk", { accounts: [waiting], auth: (fields) => (fields?.otp === "123456" ? ok({ key: "fake-otp:desk", authenticated: true, step: null, account: account("fake-otp:desk", "SANDBOX") }) : fail("CONNECTOR_AUTH_REQUIRED", "run `vth connectors auth fake-otp:desk` with the code")) });
    fireEvent.click((await screen.findAllByRole("button", { name: "Connect fake-otp:desk" }))[0] as HTMLElement);
    const dialog = await screen.findByRole("dialog", { name: "Connect fake-otp:desk" });
    expect(count("connectors auth")).toBe(0);
    expect(within(dialog).getByText(/^The code expires in/)).toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText("Code"), { target: { value: "123456" } });
    // Ctrl and Enter verifies, once every digit is there.
    fireEvent.keyDown(within(dialog).getByLabelText("Code"), { key: "Enter", ctrlKey: true });
    expect(await screen.findByText("fake-otp:desk is connected")).toBeInTheDocument();
    expect(count("connectors auth")).toBe(1);
  });

  it("a login that ended is not taken for a waiting code: Connect logs in again", async () => {
    const ended = account("fake-otp:desk", "SANDBOX", { session: { present: false, expires_at: null }, pending: { step_id: "otp", started_at: "2020-01-01T00:00:00Z", expires_at: "2020-01-01T00:02:00Z" } });
    open("/live/accounts?account=fake-otp:desk", { accounts: [ended] });
    fireEvent.click((await screen.findAllByRole("button", { name: "Connect fake-otp:desk" }))[0] as HTMLElement);
    await waitFor(() => expect(count("connectors auth")).toBe(1));
  });

  it("the sign-in offers a declared select as a choice with its options, and a wrong code keeps the choice", async () => {
    const WAY = { name: "otp_type", label: "Send the code by", kind: "select", required: true, secret: false, pattern: null, help: "", placeholder: "", default: "email_otp", options: ["email_otp", "smart_otp"] };
    const step = { ...OTP_STEP, fields: [WAY, ...OTP_STEP.fields] };
    const sent: (Record<string, string> | null)[] = [];
    open("/live/accounts?account=fake:main", {
      accounts: [account("fake:main", "SANDBOX", { session: { present: false, expires_at: null }, authenticated_at: null })],
      auth: (fields) => {
        sent.push(fields);
        return fields === null ? ok({ key: "fake:main", authenticated: false, step, account: account("fake:main", "SANDBOX") }) : fail("CONNECTOR_AUTH_FAILED", "the one-time code was rejected");
      },
    });
    fireEvent.click(await screen.findByRole("button", { name: "Sign in step by step fake:main" }));
    const way = await screen.findByRole("combobox", { name: "Send the code by" });
    expect(way).toHaveTextContent("Email");
    fireEvent.click(way);
    fireEvent.click(await screen.findByRole("option", { name: "Smart OTP" }));
    fireEvent.change(screen.getByLabelText("One-time code"), { target: { value: "000000" } });
    press("Verify");
    expect(await screen.findByText("The sign-in was not completed")).toBeInTheDocument();
    expect(sent.at(-1)).toEqual({ otp_type: "smart_otp", otp: "000000" });
    expect(screen.getByRole("combobox", { name: "Send the code by" })).toHaveTextContent("Smart OTP");
    expect(screen.getByLabelText("One-time code")).toHaveValue("");
  });

  it("an account whose connector was removed shows the reason and Remove, with no sign-in and no order action", async () => {
    open("/live/accounts?account=gone:x", { accounts: [account("gone:x", "SANDBOX", { session: { present: false, expires_at: null }, unavailable: { reason: "no installed connector 'gone'", plugin: "acme-connector" } })] });
    expect(await screen.findByText("No installed connector serves this account")).toBeInTheDocument();
    expect(screen.getByText(/^no installed connector 'gone'\. Install acme-connector/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^(Connect|Sign in|New order|Run health check)/ })).toBeNull();
    press("Remove");
    fireEvent.click(await screen.findByRole("button", { name: "Remove account" }));
    await waitFor(() => expect(screen.getByTestId("address")).toHaveTextContent(/^\/live\/accounts$/));
    expect(count("connectors remove")).toBe(1);
  });

  it("the halt sheet names the version that stops and counts the open orders", async () => {
    open("/live/accounts?account=fake:main", { accounts: [account("fake:main", "SANDBOX", { strategy: { active: { name: "crypto_core", version: 2, since: "2026-12-04T00:00:00Z", members: 1, due: false }, pending: null } })] });
    await screen.findByRole("table", { name: "Open orders" });
    press("Halt account fake:main");
    const sheet = await screen.findByRole("dialog", { name: "Halt fake:main?" });
    expect(within(sheet).getByText("The version it runs, crypto_core@2, stops too.")).toBeInTheDocument();
    expect(within(sheet).getByText("1 open order stays on the book. Cancelling it at the PC still works. This is a sandbox account: test money.")).toBeInTheDocument();
  });

  it("a fill with no price or fee says unknown, and that it was taken from the order", async () => {
    open("/live/accounts?account=fake:main", { fills: [{ ...FILL, price: null, fee: null, source: "order" }] });
    const fills = await screen.findByRole("table", { name: "Fills" });
    expect(within(fills).getAllByText("unknown")).toHaveLength(2);
    expect(screen.getByText(/^From the order: the venue lists no executions/)).toBeInTheDocument();
    expect(screen.getByText("Price unknown: the venue gave no price for that fill.")).toBeInTheDocument();
  });

  it("says a code that expired and asks again for a new one once it has", async () => {
    let step = 0;
    const expired = { ...OTP_STEP, expires_at: "2020-01-01T00:00:00Z" };
    open("/live/accounts?account=fake:main", {
      accounts: [account("fake:main", "SANDBOX", { session: { present: false, expires_at: null }, authenticated_at: null })],
      auth: () => {
        step += 1;
        return ok({ key: "fake:main", authenticated: false, step: step === 1 ? expired : OTP_STEP, account: account("fake:main", "SANDBOX") });
      },
    });
    fireEvent.click((await screen.findAllByRole("button", { name: "Connect fake:main" }))[0] as HTMLElement);
    const dialog = await screen.findByRole("dialog", { name: "Connect fake:main" });
    expect(await within(dialog).findByText("The code expired")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Verify" })).toBeDisabled();
    fireEvent.click(within(dialog).getByRole("button", { name: "Resend" }));
    expect(await within(dialog).findByText("A new code was sent")).toBeInTheDocument();
    expect(count("connectors auth")).toBe(2);
  });
});

// -- the order ticket --------------------------------------------------------------------------------------------------------

const fields = (ticket: HTMLElement) => ({
  symbol: within(ticket).getByLabelText("Symbol"),
  qty: within(ticket).getByLabelText("Quantity"),
  price: within(ticket).getByLabelText("Limit price"),
});

async function openTicket(partial: Partial<Pc> = {}) {
  open("/live/accounts?account=fake:main&ticket=1", partial);
  const title = await screen.findByRole("heading", { name: "Order ticket" });
  const ticket = title.closest("section, main, div[role=region]") as HTMLElement;
  return ticket ?? document.body;
}

async function fill(ticket: HTMLElement, qty = "0.00050", price = "96000.00") {
  fireEvent.change(fields(ticket).symbol, { target: { value: "btcusdt" } });
  fireEvent.change(fields(ticket).qty, { target: { value: qty } });
  fireEvent.change(fields(ticket).price, { target: { value: price } });
}

describe("the order ticket", () => {
  it("keeps Submit off until a dry run passed for exactly these values, and sends nothing before the confirmation", async () => {
    const ticket = await openTicket();
    await screen.findAllByText("ui-20261210-0001");
    const submit = within(document.body).getByRole("button", { name: "Submit order" });
    expect(submit).toBeDisabled();
    await fill(ticket);
    expect(submit).toBeDisabled();
    press("Run dry run");
    expect(await screen.findByText("It passed for exactly these values. Nothing was sent.")).toBeInTheDocument();
    expect(submit).toBeEnabled();
    const dry = pc.calls.find((argv) => words(argv) === "connectors submit") ?? [];
    expect(dry).toEqual(["connectors", "submit", "fake:main", "--order", "-"]);
    expect(JSON.parse(pc.stdin[pc.calls.indexOf(dry)] ?? "{}")).toMatchObject({ symbol: "BTCUSDT", side: "BUY", type: "LIMIT", qty: "0.00050", limit_price: "96000.00" });
    // Any change of a value takes the dry run away, and Submit with it.
    fireEvent.change(fields(ticket).qty, { target: { value: "0.00060" } });
    expect(submit).toBeDisabled();
    expect(screen.queryByText("It passed for exactly these values. Nothing was sent.")).not.toBeInTheDocument();
    expect(pc.calls.filter((argv) => argv.includes("--live"))).toEqual([]);
  });

  it("cancels the confirmation without sending, then sends exactly the dry run's values once, on a double press", async () => {
    const gate = gateOf();
    const ticket = await openTicket({ hold: { "connectors submit": async () => undefined } });
    await screen.findAllByText("ui-20261210-0001");
    await fill(ticket);
    press("Run dry run");
    await screen.findByText("It passed for exactly these values. Nothing was sent.");
    press("Submit order");
    let confirm = await screen.findByRole("dialog");
    expect(within(confirm).getAllByText(/test money/i).length).toBeGreaterThan(0);
    fireEvent.click(within(confirm).getByRole("button", { name: "Go back" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(pc.calls.filter((argv) => argv.includes("--live"))).toEqual([]);
    // Ask again, and press Send twice in the same moment while the service is still answering.
    pc.hold["connectors submit"] = async () => {
      if (pc.calls.some((argv) => argv.includes("--live"))) await gate.held();
    };
    press("Submit order");
    confirm = await screen.findByRole("dialog");
    const send = within(confirm).getByRole("button", { name: "Send test order" });
    fireEvent.click(send);
    fireEvent.click(send);
    await act(async () => gate.release());
    expect((await screen.findAllByText(/filled/i)).length).toBeGreaterThan(0);
    const sent = pc.calls.filter((argv) => argv.includes("--live"));
    expect(sent).toEqual([["connectors", "submit", "fake:main", "--order", "-", "--live"]]);
    const body = JSON.parse(pc.stdin[pc.calls.indexOf(sent[0] ?? [])] ?? "{}");
    expect(body).toMatchObject({ symbol: "BTCUSDT", qty: "0.00050", limit_price: "96000.00", type: "LIMIT", side: "BUY" });
  });

  it("shows the guard's code and the first problem's field when the service refuses", async () => {
    const ticket = await openTicket({
      send: () => fail("ORDER_CONSTRAINT", "the order breaks a limit", { problems: [{ field: "max_order_value", message: "48.00 is above 10" }] }),
    });
    await screen.findAllByText("ui-20261210-0001");
    await fill(ticket);
    press("Run dry run");
    await screen.findByText("It passed for exactly these values. Nothing was sent.");
    press("Submit order");
    const confirm = await screen.findByRole("dialog");
    fireEvent.click(within(confirm).getByRole("button", { name: "Send test order" }));
    expect(await screen.findByText(/ORDER_CONSTRAINT/)).toBeInTheDocument();
    expect(screen.getByText(/max_order_value/)).toBeInTheDocument();
    expect(pc.calls.filter((argv) => argv.includes("--live"))).toHaveLength(1);
  });

  it("shows the dry run's refusal with its code and field, and sends nothing", async () => {
    const ticket = await openTicket({ dry: () => fail("ORDER_CONSTRAINT", "no", { problems: [{ field: "qty", message: "quantity must be a multiple of 0.00001" }] }) });
    await screen.findAllByText("ui-20261210-0001");
    await fill(ticket, "0.000055");
    press("Run dry run");
    expect(await screen.findByText(/The dry run did not run: ORDER_CONSTRAINT/)).toBeInTheDocument();
    expect(screen.getByText(/\(qty\)/)).toBeInTheDocument();
    expect(within(document.body).getByRole("button", { name: "Submit order" })).toBeDisabled();
  });

  it("asks before it cancels an open order, and cancels it by its id", async () => {
    await openTicket();
    await screen.findAllByText("ui-20261210-0001");
    press(/^Cancel/);
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel order" }));
    await waitFor(() => expect(count("connectors cancel")).toBe(1));
    expect(pc.calls.find((argv) => words(argv) === "connectors cancel")).toEqual(["connectors", "cancel", "fake:main", "--client-order-id=ui-20261210-0001"]);
  });

  it("sends and dry-runs nothing for a halted account", async () => {
    open("/live/accounts?account=fake:main&ticket=1", { accounts: [account("fake:main", "SANDBOX", { halted: true })] });
    expect(await screen.findByText("fake:main is halted: this ticket sends nothing")).toBeInTheDocument();
    expect(within(document.body).getByRole("button", { name: "Run dry run" })).toBeDisabled();
    expect(within(document.body).getByRole("button", { name: "Submit order" })).toBeDisabled();
  });

  it("goes through idle, dry_run_passed, confirming, sent and refused, and any edit goes back to idle", () => {
    const draft = { symbol: "BTCUSDT", side: "BUY" as const, type: "LIMIT" as const, qty: "0.00050", limit_price: "96000.00", client_order_id: "ui-20261210-0001" };
    const passed = {
      dry_run: { would_submit: true, problems: [], risk: { ok: true, currency: "USDT", cap: "50", order_value: "48.00", price_source: "limit" as const, checks: [] } },
      audit: { action: "submit" as const, client_order_id: draft.client_order_id, at: "2026-12-10T09:00:00Z", dry_run: true, sent: false, order_value: "48.00", currency: "USDT", price_source: "limit" as const, file: "connectors/fake-main.orders.jsonl" },
    };
    let ui: TicketUi = initialTicket(draft);
    expect(ticketState(ui)).toBe("idle");
    ui = ticketReducer(ui, { type: "dryRun" });
    ui = ticketReducer(ui, { type: "dryRunDone", request: 1, answer: passed });
    expect(ticketState(ui)).toBe("dry_run_passed");
    // Submit asked with nothing current is refused; asked after the dry run it opens the question.
    expect(ticketState(ticketReducer(ticketReducer(initialTicket(draft), { type: "ask" }), { type: "ask" }))).toBe("idle");
    const asked = ticketReducer(ui, { type: "ask" });
    expect(ticketState(asked)).toBe("confirming");
    for (const field of ["symbol", "side", "type", "qty", "limit_price"] as const) {
      const edited = ticketReducer(ui, { type: "edit", field, value: field === "side" ? "SELL" : field === "type" ? "MARKET" : "7" });
      expect(ticketState(edited)).toBe("idle");
      expect(ticketReducer(edited, { type: "ask" }).confirming).toBeNull();
    }
    const sending = ticketReducer(asked, { type: "send" });
    expect(ticketState(ticketReducer(sending, { type: "sent", answer: { result: { status: "FILLED", duplicate: false, venue_order_id: "V" }, audit: { ...passed.audit, dry_run: false, sent: true } } }))).toBe("sent");
    const refused = ticketReducer(sending, { type: "refused", error: { code: "CONNECTOR_HALTED", message: "halted", problems: [{ field: "halt_file", message: "x" }], retryable: false, command: null } });
    expect(ticketState(refused)).toBe("refused");
    expect(ticketState(ticketReducer(refused, { type: "edit", field: "qty", value: "1" }))).toBe("idle");
    // The dry run is used up by a send: another send needs another dry run.
    expect(ticketReducer(ticketReducer(sending, { type: "refused", error: { code: "X", message: "m", problems: [], retryable: false, command: null } }), { type: "ask" }).confirming).toBeNull();
  });

  it("opens each ticket on an id of its own, so a later ticket never reuses an id the service has seen", () => {
    expect(firstOrderId("2026-12-10T09:05:07Z")).toMatch(/^ui-20261210-[0-9a-f]{12}-1$/);
    expect(firstOrderId("2026-12-10T09:05:07Z")).not.toBe(firstOrderId("2026-12-10T09:05:07Z"));
  });
});

// -- words -------------------------------------------------------------------------------------------------------------------

// The names a button reads out ("Halt account fake:main") join two catalog entries and are not looked up whole.
const NAMES = ["title", "placeholder", "alt", "data-label"];

/** Every text a person can read or hear in `root`: text nodes and the attributes that name things. */
function textsOf(root: ParentNode): string[] {
  const found = new Set<string>();
  const walker = document.createTreeWalker(root as Node, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = (node.textContent ?? "").replace(/\s+/g, " ").trim();
    if (text !== "" && !node.parentElement?.closest("[translate=no], script, style")) found.add(text);
  }
  for (const element of root.querySelectorAll<HTMLElement>("*")) {
    if (element.closest("[translate=no]")) continue;
    for (const name of NAMES) {
      const value = element.getAttribute(name)?.trim();
      if (value) found.add(value);
    }
  }
  return [...found];
}

const PHRASES = [...TERMS].sort((a, b) => b.length - a.length).map((term) => new RegExp(`(?<![\\p{L}\\p{N}_-])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_-])`, "giu"));

/** Catalog patterns whose Vietnamese is the English on purpose ("Halt {}"): a text they match is covered. */
const KEPT = Object.entries(catalog)
  .filter(([key, to]) => key === to && key.includes("{}"))
  .map(([key]) => new RegExp(`^${key.split("{}").map((part) => part.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("[\\s\\S]+?")}$`));

/** The texts with no Vietnamese entry that are neither a quant, trading or platform term nor data (a key, an id, a number). */
function missing(texts: readonly string[]): string[] {
  return texts
    .filter((text) => {
      const rest = PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text);
      return /\p{L}/u.test(rest) && translate(text, "vi") === text && !(text in catalog) && !KEPT.some((pattern) => pattern.test(text));
    })
    .sort();
}

/** What the fixtures name: data the PC sent (a connector's name, a key), which is shown as it is. */
const DATA = /^(\/live\/accounts.*|ui-[0-9a-f-]+|c-1|[A-Z]{2}|BTCUSDT|ETHUSDT|DNSE|SSI|Alpaca Markets|Interactive Brokers|Binance|OKX|Bybit|Bitget|Gate\.io|HTX|API key|API secret|main|vector-trading-connectors|vth connectors auth [a-z:-]+|Fake connector.*|Fake connector with a one-time code|.* \(sandbox\)|DNSE OpenAPI|Binance Spot|OKX Spot|Bybit|SSI|Updated \d\d:\d\d:\d\d UTC|[a-z-]+:[a-z-]+)$/;

describe("the Vietnamese words", () => {
  it.each(["Sign in", "Verify", "Signing in...", "The sign-in was not completed", "Test connectors", "No network, no money", "Test (no network, no money)"])("has an entry for %s", (text) => {
    expect(translate(text, "vi")).not.toBe(text);
  });

  it("covers every text of the account center, with a venue open", async () => {
    open("/live/accounts");
    await screen.findByRole("table", { name: "Venues" });
    press("Show the accounts of Bybit");
    await screen.findByText("1 of 2 accounts");
    expect(missing(textsOf(document.body).filter((text) => !DATA.test(text)))).toEqual([]);
  });

  it("covers every text of Connect with its code, and of the health check", async () => {
    open("/live/accounts?account=fake:main", { accounts: [account("fake:main", "SANDBOX", { session: { present: false, expires_at: null }, authenticated_at: null })], auth: () => ok({ key: "fake:main", authenticated: false, step: OTP_STEP, account: account("fake:main", "SANDBOX") }) });
    fireEvent.click(await screen.findByRole("button", { name: "Run health check" }));
    fireEvent.click((await screen.findAllByRole("button", { name: "Connect fake:main" }))[0] as HTMLElement);
    await screen.findByRole("dialog", { name: "Connect fake:main" });
    await screen.findByText("All OK");
    expect(missing(textsOf(document.body).filter((text) => !DATA.test(text) && !OTP_TEXT.has(text)))).toEqual([]);
  });

  it("covers every text of an account's detail and of its halt sheet", async () => {
    open("/live/accounts?account=fake:main");
    await screen.findByText("Within range");
    press("Halt account fake:main");
    await screen.findByRole("dialog");
    expect(missing(textsOf(document.body).filter((text) => !DATA.test(text)))).toEqual([]);
  });

  it("covers every text of the order ticket, after a dry run and in the confirmation", async () => {
    const ticket = await openTicket();
    await screen.findAllByText("ui-20261210-0001");
    await fill(ticket);
    press("Run dry run");
    await screen.findByText("It passed for exactly these values. Nothing was sent.");
    press("Submit order");
    await screen.findByRole("dialog");
    expect(missing(textsOf(document.body).filter((text) => !DATA.test(text)))).toEqual([]);
  });

  it("covers every text of the sign-in", async () => {
    open("/live/accounts?account=fake:main", { accounts: [account("fake:main", "SANDBOX", { session: { present: false, expires_at: null }, authenticated_at: null })], auth: () => ok({ key: "fake:main", authenticated: false, step: OTP_STEP, account: account("fake:main", "SANDBOX") }) });
    press(await screen.findByRole("button", { name: "Sign in step by step fake:main" }).then((button) => button.getAttribute("aria-label") ?? "Sign in"));
    await screen.findByLabelText("One-time code");
    expect(missing(textsOf(document.body).filter((text) => !DATA.test(text) && !OTP_TEXT.has(text)))).toEqual([]);
  });
});

/** What the venue's own step says: the connector's words, shown as they came. */
const OTP_TEXT = new Set(["One-time code", "Enter the code the venue sent.", "Use 123456 for the fake connector."]);

// -- the calls the screens make ----------------------------------------------------------------------------------------------

describe("the calls", () => {
  it("never passes a typed value as a flag", async () => {
    const ticket = await openTicket();
    await screen.findAllByText("ui-20261210-0001");
    fireEvent.change(fields(ticket).symbol, { target: { value: "--live" } });
    await waitFor(() => expect(pc.calls.some((argv) => argv[0] === "connectors" && argv[1] === "instruments")).toBe(true));
    const asked = pc.calls.find((argv) => words(argv) === "connectors instruments") ?? [];
    expect(asked).toEqual(["connectors", "instruments", "fake:main", "--search=--LIVE"]);
    expect(pc.calls.filter((argv) => argv.includes("--live"))).toEqual([]);
  });
});
