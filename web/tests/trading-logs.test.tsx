import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { entriesOf, historyArgv, logArgv, mergeEntries, type AssignmentItem, type LogItem } from "../src/api/trading";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { I18nBridge } from "../src/i18n";
import { TERMS } from "../src/i18n/terms";
import { traceTranslations, translate } from "../src/i18n/translate";
import { I18nProvider } from "../src/lib/i18n";
import { tradingRoutes } from "../src/routes/trading";
import { whoOf } from "../src/screens/trading-logs/words";
import { FIXTURE_BOTS_LIST } from "./fixtures/bots";

// Logs (S-46, Spec 16 section 18.43) on a fake PC that answers `connectors log`, `strategies history`, `remote devices` and
// `bots list` with recorded documents. Only the bundled `fake` and `fake-otp` connectors appear; nothing reaches a venue,
// and no real account, credential or key is read. The screen sends reads only: a test fails on any other argv.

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

const item = (at: string, kind: LogItem["kind"], actor: string | null, over: Partial<LogItem> = {}): LogItem => ({
  at, kind, actor, client_order_id: null, symbol: null, side: null, order_value: null, currency: null, price_source: null, error: null, reason: null, ...over,
});

const A_LOG: LogItem[] = [
  item("2026-12-10T10:00:00Z", "halt", "user", { reason: "drift alert" }),
  item("2026-12-10T09:30:00Z", "sent", "bot:analyst", { client_order_id: "ord-1", symbol: "BTCUSDT", side: "BUY", order_value: "116.82", currency: "USDT", price_source: "ask" }),
  item("2026-12-10T09:00:00Z", "refused", "device:d1", { client_order_id: "ord-2", symbol: "ETHUSDT", side: "SELL", order_value: "20", currency: "USDT", price_source: "limit", error: "ORDER_VALUE_CAP" }),
  item("2026-12-10T08:30:00Z", "dry_run", null, { client_order_id: "ord-3", symbol: "VIC", side: "BUY", order_value: "1000000", currency: "VND", price_source: "reference_price" }),
  item("2026-12-10T08:00:00Z", "cancel", "user", { client_order_id: "ord-0" }),
];
const B_LOG: LogItem[] = [
  item("2026-12-10T09:45:00Z", "sign_in", "user"),
  item("2026-12-10T09:15:00Z", "enable", "user"),
  item("2026-12-10T08:45:00Z", "disable", "export"),
  item("2026-12-10T08:15:00Z", "resume", "live"),
  item("2026-12-10T07:45:00Z", "sent", "bot:gone", { client_order_id: "ord-9", symbol: "SOLUSDT", side: "BUY", order_value: "30", currency: "EUR" }),
  item("2026-12-10T07:30:00Z", "resume", "device:lost"),
];
const B_HISTORY: AssignmentItem[] = [
  { action: "assign", strategy: "crypto_core", version: 3, effective_from: "2026-12-11T00:00:00Z", by: "user", at: "2026-12-10T09:20:00Z" },
  { action: "unassign", strategy: null, version: null, effective_from: "2026-12-09T00:00:00Z", by: "bot:analyst", at: "2026-12-09T09:20:00Z" },
];
const DEVICES = [{ id: "d1", name: "Kim's phone", platform: "ios", label: null, created: "2026-12-01T00:00:00Z", last_seen: "2026-12-10T00:00:00Z", last_ip: "10.0.0.2", revoked: false, revoked_at: null, idle_expires: null }];

interface Pc {
  calls: string[][];
  accounts: ReturnType<typeof account>[];
  /** `connectors accounts` fails: the PC cannot say which accounts there are. */
  accountsFail: boolean;
  logs: Record<string, (limit: number) => Envelope>;
  history: Record<string, () => Envelope>;
  devices: () => Envelope;
  bots: () => Envelope;
  hold: Record<string, () => Promise<void>>;
}

const page = (items: LogItem[], limit: number, key: string): Envelope => ok({ key, items: items.slice(0, limit), total: items.length });
const none = (key: string): Envelope => ok({ account: key, items: [] });

const A = account("fake:a", "LIVE");
const B = account("fake:b", "LIVE");
const NEEDS = account("fake-otp:desk", "SANDBOX", { session: { present: false, expires_at: null }, live_enabled: false, authenticated_at: null });

const freshPc = (over: Partial<Pc> = {}): Pc => ({
  calls: [],
  accounts: [A, B, NEEDS],
  accountsFail: false,
  logs: {
    "fake:a": (limit) => page(A_LOG, limit, "fake:a"),
    "fake:b": (limit) => page(B_LOG, limit, "fake:b"),
    "fake-otp:desk": (limit) => page([], limit, "fake-otp:desk"),
  },
  history: {
    "fake-otp:desk": () => none("fake-otp:desk"),
    "fake:a": () => none("fake:a"), "fake:b": () => ok({ account: "fake:b", items: B_HISTORY }) },
  devices: () => ok({ items: DEVICES }),
  bots: () => ok(FIXTURE_BOTS_LIST),
  hold: {},
  ...over,
});

let pc: Pc;
const words = (argv: string[]) => argv.slice(0, 2).join(" ");
const count = (command: string) => pc.calls.filter((argv) => words(argv) === command).length;
const limitsOf = (key: string) => pc.calls.filter((argv) => words(argv) === "connectors log" && argv[2] === key).map((argv) => argv[4]);

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    await pc.hold[words(argv)]?.();
    const key = String(argv[2]);
    switch (words(argv)) {
      case "connectors accounts":
        return pc.accountsFail ? fail("CONFIG_ERROR", "the accounts could not be listed") : ok({ accounts: pc.accounts });
      case "connectors log":
        return pc.logs[key]?.(Number(argv[4])) ?? fail("CONNECTOR_UNAVAILABLE", `no log for ${key}`);
      case "strategies history":
        return pc.history[key]?.() ?? fail("CONNECTOR_UNAVAILABLE", `no history for ${key}`);
      case "remote devices":
        return pc.devices();
      case "bots list":
        return pc.bots();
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
const table = () => within(screen.getByRole("table", { name: "Audit trail" }));
/** The rows of the table, each as its cells' texts: Time, Account, Kind, Who, What. */
const lines = () =>
  table()
    .getAllByRole("row")
    .slice(1)
    .map((row) =>
      [...(row as HTMLTableRowElement).cells]
        .filter((cell) => !cell.hasAttribute("data-menu"))
        .map((cell) => (cell.textContent ?? "").replace(/\. Open the line of .*$/, "").replace(/\s+/g, " ").trim()),
    );
const loaded = () => screen.findByRole("table", { name: "Audit trail" });
/** Choose a value of a field in the toolbar's Filter menu. */
const pick = async (label: string, option: string) => {
  fireEvent.click(screen.getByRole("button", { name: /^Filter/ }));
  const group = await screen.findByRole("group", { name: label });
  fireEvent.click(within(group).getByRole("menuitemcheckbox", { name: new RegExp(`^${option}`) }));
};
/** Open a line in the Audit line dialog, by its time. */
const openLine = (time: string) => fireEvent.click(table().getByRole("button", { name: `Open the line of ${time}` }));
const closeLine = () => fireEvent.click(within(screen.getByRole("dialog", { name: "Audit line" })).getAllByRole("button", { name: "Close" }).at(-1) as HTMLElement);

// -- the reads and the merge -------------------------------------------------------------------------------------------

describe("the reads of the trail", () => {
  it("names the two reads of an account exactly", () => {
    expect(logArgv("fake:a", 100)).toEqual(["connectors", "log", "fake:a", "--limit", 100]);
    expect(historyArgv("fake:a")).toEqual(["strategies", "history", "fake:a", "--limit", "100"]);
  });

  it("merges the log and the switches newest first, keeps the file order of one instant and gives each row its own id", () => {
    const log = [item("2026-12-10T09:00:00Z", "halt", "user"), item("2026-12-10T09:00:00Z", "sent", "user", { client_order_id: "x" }), item("2026-12-10T09:00:00Z", "sent", "user", { client_order_id: "x" })];
    const history: AssignmentItem[] = [{ action: "assign", strategy: "s", version: 1, effective_from: "2026-12-11T00:00:00Z", by: "user", at: "2026-12-10T09:00:00Z" }];
    const rows = entriesOf("fake:a", log, [...history, { ...history[0]!, at: "2026-12-10T10:00:00.5Z" }]);
    expect(rows.map((row) => row.kind)).toEqual(["switch", "halt", "sent", "sent", "switch"]);
    expect(new Set(rows.map((row) => row.id)).size).toBe(5);
    const other = entriesOf("fake:b", [item("2026-12-10T09:30:00Z", "resume", null)], []);
    expect(mergeEntries([rows, other]).map((row) => row.account)).toEqual(["fake:a", "fake:b", "fake:a", "fake:a", "fake:a", "fake:a"]);
  });

  it("says who in words", () => {
    const names = { bots: { analyst: "Analyst" }, devices: { d1: "Kim's phone" } };
    expect(["user", "bot:analyst", "device:d1", "live", "export", null, "bot:gone", "bot:unknown", "device:lost"].map((actor) => whoOf(actor, names))).toEqual([
      "You", "Analyst", "Kim's phone", "Live session", "Export", "-", "gone", "Unknown agent", "Unknown device",
    ]);
  });
});

// -- the screen ----------------------------------------------------------------------------------------------------------

describe("Logs", () => {
  it("lists two accounts' logs and a version switch as one list, newest first, with the time in UTC", async () => {
    open("/trading/logs");
    await loaded();
    await waitFor(() => expect(lines()).toHaveLength(13));
    expect(lines().map((cells) => cells[0])).toEqual([
      "2026-12-10 10:00", "2026-12-10 09:45", "2026-12-10 09:30", "2026-12-10 09:20", "2026-12-10 09:15", "2026-12-10 09:00", "2026-12-10 08:45",
      "2026-12-10 08:30", "2026-12-10 08:15", "2026-12-10 08:00", "2026-12-10 07:45", "2026-12-10 07:30", "2026-12-09 09:20",
    ]);
    expect(lines().map((cells) => cells[1])).toEqual(["fake:a", "fake:b", "fake:a", "fake:b", "fake:b", "fake:a", "fake:b", "fake:a", "fake:b", "fake:a", "fake:b", "fake:b", "fake:b"]);
    expect(screen.getByText("13 lines")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Logs" })).toBeInTheDocument();
  });

  it("shows each kind in words with the line made from its fields, and each Who", async () => {
    open("/trading/logs");
    await loaded();
    await waitFor(() => expect(lines()).toHaveLength(13));
    const byTime = Object.fromEntries(lines().map((cells) => [cells[0] === "2026-12-09 09:20" ? "unassign" : cells[0]?.slice(11), cells.slice(2)]));
    expect(byTime["10:00"]).toEqual(["Halt", "You", "Halted: drift alert"]);
    expect(byTime["09:45"]).toEqual(["Sign-in", "You", "Signed in to the venue"]);
    expect(byTime["09:30"]).toEqual(["Order sent", "Analyst", "Buy BTCUSDT, 116.82 USDT at the ask"]);
    expect(byTime["09:20"]).toEqual(["Version switch", "You", "crypto_core@3 from 2026-12-11 00:00 UTC"]);
    expect(byTime["09:15"]).toEqual(["Enabled", "You", "Trading turned on"]);
    expect(byTime["09:00"]).toEqual(["Refused", "Kim's phone", "Sell ETHUSDT, 20 USDT at the limit price (ORDER_VALUE_CAP)"]);
    expect(byTime["08:45"]).toEqual(["Disabled", "Export", "Trading turned off"]);
    expect(byTime["08:30"]).toEqual(["Dry run", "-", "Buy VIC, 1,000,000 VND at the reference price"]);
    expect(byTime["08:15"]).toEqual(["Resume", "Live session", "Resumed"]);
    expect(byTime["08:00"]).toEqual(["Cancel", "You", "Cancelled order ord-0"]);
    expect(byTime["07:45"]?.[1]).toBe("gone");
    expect(byTime["07:30"]?.[1]).toBe("Unknown device");
    expect(byTime["unassign"]).toEqual(["Version switch", "Analyst", "No version from now on"]);
  });

  it("shows an order value with its own currency and never adds two currencies", async () => {
    open("/trading/logs");
    await loaded();
    await waitFor(() => expect(lines()).toHaveLength(13));
    const text = table().getAllByRole("row").map((row) => row.textContent ?? "").join("|");
    expect(text).toContain("116.82 USDT");
    expect(text).toContain("1,000,000 VND");
    expect(text).toContain("30 EUR");
    expect(text).not.toMatch(/146\.82|1,000,116|\d+ (USDT|VND|EUR) \+/);
    expect(screen.queryByText(/total/i)).toBeNull();
  });

  it("opens a line in the Audit line dialog, and Open account goes to the account", async () => {
    open("/trading/logs");
    await loaded();
    await waitFor(() => expect(lines()).toHaveLength(13));
    openLine("2026-12-10 09:00");
    const refused = screen.getByText("ord-2").closest("dl") as HTMLElement;
    const details: [string, string][] = [["Client order id", "ord-2"], ["Order value", "20 USDT"], ["Price source", "Limit price"], ["Error", "ORDER_VALUE_CAP"], ["Who", "Kim's phone"], ["Account", "fake:a"]];
    for (const [label, value] of details) {
      expect(within(refused).getByText(label)).toBeInTheDocument();
      expect(within(refused).getAllByText(value).length).toBeGreaterThan(0);
    }
    // No file name and no line number (Spec 16 section 18.43).
    expect(document.body.textContent).not.toMatch(/\.jsonl|\.events|\.orders|line \d+/i);
    expect(screen.queryByText("Audit file")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Open account" }));
    expect(screen.getByTestId("address")).toHaveTextContent("/live/accounts?account=fake%3Aa");
  });

  it("shows the reason of a halt in its details, and the strategy of a switch", async () => {
    open("/trading/logs");
    await loaded();
    await waitFor(() => expect(lines()).toHaveLength(13));
    openLine("2026-12-10 10:00");
    expect(screen.getByText("Reason")).toBeInTheDocument();
    closeLine();
    expect(screen.queryByRole("dialog", { name: "Audit line" })).toBeNull();
    openLine("2026-12-10 09:20");
    expect(screen.getByText("crypto_core@3")).toBeInTheDocument();
    expect(screen.getByText("Effective from")).toBeInTheDocument();
  });

  it("keeps the account and the kind in the address, and a broken kind reads as all kinds", async () => {
    open("/trading/logs");
    await loaded();
    await waitFor(() => expect(lines()).toHaveLength(13));
    await pick("Kind", "Halt");
    await waitFor(() => expect(lines()).toHaveLength(1));
    expect(screen.getByTestId("address")).toHaveTextContent("/trading/logs?kind=halt");
    await pick("Account", "fake:b");
    await waitFor(() => expect(screen.getByText("No line matches")).toBeInTheDocument());
    expect(screen.getByTestId("address")).toHaveTextContent("/trading/logs?kind=halt&account=fake%3Ab");
    expect(screen.getByRole("button", { name: "Kind: Halt, remove filter" })).toBeInTheDocument();
    // The empty table's own Clear filters, after the one beside the filter chips.
    fireEvent.click(screen.getAllByRole("button", { name: "Clear filters" }).at(-1) as HTMLElement);
    await waitFor(() => expect(lines()).toHaveLength(13));
    expect(screen.getByTestId("address")).toHaveTextContent(/^\/trading\/logs$/);
    cleanup();
    open("/trading/logs?account=fake%3Aa&kind=sent");
    await loaded();
    await waitFor(() => expect(lines()).toHaveLength(1));
    expect(lines()[0]?.[1]).toBe("fake:a");
    cleanup();
    open("/trading/logs?kind=nonsense");
    await loaded();
    await waitFor(() => expect(lines()).toHaveLength(13));
  });

  it("says nothing has happened yet when no account has a line", async () => {
    open("/trading/logs", { accounts: [A, B], logs: { "fake:a": (limit) => page([], limit, "fake:a"), "fake:b": (limit) => page([], limit, "fake:b") }, history: { "fake:a": () => none("fake:a"), "fake:b": () => none("fake:b") } });
    expect(await screen.findByText("Nothing has happened yet")).toBeInTheDocument();
  });

  it("says there is no account yet", async () => {
    open("/trading/logs", { accounts: [] });
    expect(await screen.findByText("No account yet")).toBeInTheDocument();
  });

  it("leaves one account's error on its own line, and Retry reads only that account", async () => {
    open("/trading/logs", { logs: { ...freshPc().logs, "fake:b": () => fail("CONNECTOR_UNAVAILABLE", "the trail did not answer") } });
    await screen.findByText("fake:b could not be read");
    expect(screen.getByText("the trail did not answer")).toBeInTheDocument();
    await waitFor(() => expect(lines()).toHaveLength(5));
    expect(lines().every((cells) => cells[1] === "fake:a")).toBe(true);
    pc.logs["fake:b"] = (limit) => page(B_LOG, limit, "fake:b");
    const before = count("connectors log");
    press("Retry");
    await waitFor(() => expect(lines()).toHaveLength(13));
    expect(count("connectors log")).toBe(before + 1);
    expect(limitsOf("fake:a")).toEqual(["100"]);
    expect(screen.queryByText("fake:b could not be read")).toBeNull();
  });

  it("leaves the rows of the account whose history failed out, with its error, and shows the others", async () => {
    open("/trading/logs", { history: { ...freshPc().history, "fake:a": () => fail("STRATEGY_STORE", "the history did not answer") } });
    await screen.findByText("fake:a could not be read");
    await waitFor(() => expect(lines().every((cells) => cells[1] === "fake:b")).toBe(true));
  });

  it("shows the PC's own rows of an account that needs a sign-in", async () => {
    open("/trading/logs", { accounts: [NEEDS], logs: { "fake-otp:desk": (limit) => page([item("2026-12-10T09:45:00Z", "sign_in", "user")], limit, "fake-otp:desk") } });
    await loaded();
    await waitFor(() => expect(lines()).toHaveLength(1));
    expect(lines()[0]?.[1]).toBe("fake-otp:desk");
    expect(screen.queryByText("Nothing has happened yet")).toBeNull();
    // The two reads of the trail, and no read of a venue.
    expect(pc.calls.filter((argv) => argv[2] === "fake-otp:desk").map(words)).toEqual(["connectors log", "strategies history"]);
  });

  it("shows a refused cancel as refused with why, and an order id sent twice as repeated, under their own filters", async () => {
    const rows = [
      item("2026-12-10T10:00:00Z", "cancel", "user", { client_order_id: "ord-7", error: "ORDER_REJECTED" }),
      item("2026-12-10T09:00:00Z", "refused", "user", { client_order_id: "ord-7", symbol: "FPT", side: "BUY", order_value: "100", currency: "VND" }),
      item("2026-12-10T08:00:00Z", "cancel", "user", { client_order_id: "ord-6", error: "VENUE_UNAVAILABLE" }),
    ];
    const only = { accounts: [A], logs: { "fake:a": (limit: number) => page(rows, limit, "fake:a") } };
    open("/trading/logs", only);
    await loaded();
    await waitFor(() => expect(lines()).toHaveLength(3));
    expect(lines().map((cells) => [cells[2], cells[4]])).toEqual([
      ["Refused", "Order ord-7 was not cancelled: the venue refused, as it does for an order that has filled or ended (ORDER_REJECTED)"],
      ["Repeated", "Buy FPT, already sent: not sent again"],
      ["Refused", "Order ord-6 was not cancelled (VENUE_UNAVAILABLE)"],
    ]);
    cleanup();
    open("/trading/logs?kind=repeat", only);
    await loaded();
    await waitFor(() => expect(lines()).toHaveLength(1));
    cleanup();
    open("/trading/logs?kind=refused", only);
    await loaded();
    await waitFor(() => expect(lines()).toHaveLength(2));
  });

  it("offers Open Accounts as the way on when there is no account", async () => {
    open("/trading/logs", { accounts: [] });
    fireEvent.click(await screen.findByRole("button", { name: "Open Accounts" }));
    expect(screen.getByTestId("address")).toHaveTextContent("/live/accounts");
  });

  it("sends only the reads: every argv is one of the reads, and nothing else goes out", async () => {
    open("/trading/logs");
    await loaded();
    await waitFor(() => expect(lines()).toHaveLength(13));
    openLine("2026-12-10 10:00");
    closeLine();
    await pick("Kind", "Halt");
    // The row's own button only goes to the account's page, which has reads of its own: they are not this screen's.
    const sent = [...pc.calls];
    const allowed = [
      /^connectors accounts( --json)?$/,
      /^connectors log (fake:(a|b)|fake-otp:desk) --limit \d+$/,
      /^strategies history (fake:(a|b)|fake-otp:desk) --limit 100$/,
      /^remote devices$/,
      /^bots list$/,
    ];
    expect(sent.length).toBeGreaterThan(0);
    for (const argv of sent) {
      expect(allowed.some((pattern) => pattern.test(argv.join(" ")))).toBe(true);
    }
    expect(sent.filter((argv) => /halt|resume|cancel|enable|disable|submit|order|auth/.test(argv[1] ?? ""))).toEqual([]);
    // The controls of this screen are reads: no Halt, Resume, Cancel, Enable or Disable button.
    expect(screen.queryByRole("button", { name: /^(Halt|Resume|Cancel|Enable|Disable|New order)/ })).toBeNull();
  });
});

// -- Show 100 more ---------------------------------------------------------------------------------------------------------

const many = (count: number): LogItem[] =>
  Array.from({ length: count }, (_, index) => item(new Date(Date.UTC(2026, 11, 10, 12) - index * 60_000).toISOString().replace(".000Z", "Z"), "sent", "user", { client_order_id: `bulk-${index}`, symbol: "BTCUSDT", side: "BUY", order_value: "1", currency: "USDT" }));

describe("Show 100 more", () => {
  const BIG = account("fake:big", "LIVE");
  const BIG_LOG = many(650);
  const openBig = (over: Partial<Pc> = {}) =>
    open("/trading/logs", { accounts: [BIG], logs: { "fake:big": (limit) => page(BIG_LOG, limit, "fake:big") }, history: { "fake:big": () => none("fake:big") }, ...over });

  it("goes up by 100 to 500 and then names the terminal command", async () => {
    openBig();
    await loaded();
    await waitFor(() => expect(lines()).toHaveLength(100));
    for (const shown of [200, 300, 400, 500]) {
      press("Show 100 more");
      // Past 200 rows the table draws the rows in view: its footer counts them all.
      await waitFor(() => expect(screen.getByRole("group", { name: "Pages" })).toHaveTextContent(`${shown} rows`), { timeout: 4000 });
      await waitFor(() => expect(screen.queryByRole("button", { name: /Show 100 more/ }) === null || (screen.getByRole("button", { name: /Show 100 more/ }) as HTMLButtonElement).getAttribute("aria-busy") !== "true"));
    }
    expect(limitsOf("fake:big")).toEqual(["100", "200", "300", "400", "500"]);
    expect(screen.queryByRole("button", { name: /Show 100 more/ })).toBeNull();
    expect(screen.getByText("vth connectors log fake:big --limit 500")).toBeInTheDocument();
    expect(screen.getByText(/the newest 500 lines of each account/)).toBeInTheDocument();
  }, 30_000);

  it("shows no button and no command when every line is on the screen", async () => {
    open("/trading/logs", { accounts: [BIG], logs: { "fake:big": (limit) => page(many(40), limit, "fake:big") }, history: { "fake:big": () => none("fake:big") } });
    await loaded();
    await waitFor(() => expect(lines()).toHaveLength(40));
    expect(screen.queryByRole("button", { name: /Show 100 more/ })).toBeNull();
    expect(screen.queryByText(/vth connectors log/)).toBeNull();
  });

  it("keeps the rows with Updating, shows the button busy at its width, and a double press reads the next 100 once", async () => {
    openBig();
    await loaded();
    await waitFor(() => expect(lines()).toHaveLength(100));
    const gate = gateOf();
    pc.hold["connectors log"] = gate.held;
    const button = screen.getByRole("button", { name: "Show 100 more" });
    fireEvent.click(button);
    fireEvent.click(button);
    expect(button).toHaveAttribute("aria-busy", "true");
    expect(await screen.findByText("Updating")).toBeInTheDocument();
    expect(lines()).toHaveLength(100);
    expect(screen.getByRole("button", { name: "Show 100 more" })).toBeInTheDocument();
    gate.release();
    await waitFor(() => expect(lines()).toHaveLength(200));
    await waitFor(() => expect(screen.queryByText("Updating")).toBeNull());
    expect(limitsOf("fake:big")).toEqual(["100", "200"]);
    expect(count("strategies history")).toBe(2);
  }, 30_000);
});

// -- loading --------------------------------------------------------------------------------------------------------------

describe("loading", () => {
  it("draws the loading part with its name on the first read, until the first trail is in", async () => {
    const gate = gateOf();
    open("/trading/logs", { hold: { "connectors accounts": gate.held } });
    expect(await screen.findByRole("status", { name: "Loading logs" })).toBeInTheDocument();
    gate.release();
    // The accounts are known, the trails are not: the loading part stays, not an empty table.
    const trail = gateOf();
    pc.hold["connectors log"] = trail.held;
    await waitFor(() => expect(count("connectors log")).toBeGreaterThan(0));
    expect(screen.getByRole("status", { name: "Loading logs" })).toBeInTheDocument();
    expect(screen.queryByText("Nothing has happened yet")).toBeNull();
    trail.release();
    await loaded();
    expect(screen.queryByRole("status", { name: "Loading logs" })).toBeNull();
  });

  it("says Try again when the accounts cannot be read", async () => {
    open("/trading/logs", { accountsFail: true });
    expect(await screen.findByText("Logs did not load")).toBeInTheDocument();
    expect(screen.getByText("the accounts could not be listed")).toBeInTheDocument();
    pc.accountsFail = false;
    press("Try again");
    await loaded();
  });

  it("reads again every 60 seconds and shows no Updating", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      open("/trading/logs");
      await waitFor(() => expect(lines()).toHaveLength(13));
      const gate = gateOf();
      pc.hold["connectors log"] = gate.held;
      await act(async () => {
        await vi.advanceTimersByTimeAsync(61_000);
      });
      await waitFor(() => expect(limitsOf("fake:a").length).toBeGreaterThanOrEqual(2));
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1_000);
      });
      expect(screen.queryByText("Updating")).toBeNull();
      expect(lines()).toHaveLength(13);
      gate.release();
    } finally {
      vi.useRealTimers();
    }
  });
});

// -- the sidebar ----------------------------------------------------------------------------------------------------------

describe("the route", () => {
  it("is /trading/logs, in the Live section after Positions, with its handle", () => {
    const route = tradingRoutes.find((entry) => entry.path === "/trading/logs");
    expect(route?.handle).toEqual({ section: "live", view: "logs", label: "Logs", order: 6 });
  });
});

// -- Vietnamese -------------------------------------------------------------------------------------------------------------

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
    if (element.closest("[translate=no]")) continue;
    for (const name of ["aria-label", "title", "placeholder"]) {
      const value = element.getAttribute(name)?.trim();
      if (value) found.add(value);
    }
  }
  return [...found];
}
/** A text the catalog holds, even when its Vietnamese reads the same, is not missing: the translator traces every entry. */
function held(text: string): boolean {
  const seen = new Set<string>();
  traceTranslations(seen);
  translate(text, "vi");
  traceTranslations(null);
  return seen.size > 0;
}
const missing = (texts: readonly string[]) => texts.filter((text) => !exempt(text) && !held(text)).sort();

describe("every text of Logs has a Vietnamese entry", () => {
  // The data of the PC (account keys, symbols, ids, the PC's own messages, a person's reason) is shown as it is.
  const own = (texts: string[]) =>
    texts.filter((text) => !/^(fake|fake-otp)[:-]|^[A-Z]{2,}(USDT?)?$|^(ord|bulk)-|^\/|^\d{4}-\d\d-\d\d \d\d:\d\d$/.test(text) && !/^[A-Z_]{4,}$|^[a-z_]+@\d+$|^[\d.,]+ [A-Z]{3,4}$/.test(text) && !["Kim's phone", "gone", "Analyst", "drift alert", "the trail did not answer"].includes(text));

  it("the list, with a failed account", async () => {
    open("/trading/logs", { logs: { ...freshPc().logs, "fake:c": () => fail("CONNECTOR_UNAVAILABLE", "the trail did not answer") }, accounts: [A, B, NEEDS, account("fake:c", "SANDBOX")], history: { ...freshPc().history, "fake:c": () => none("fake:c") } });
    await screen.findByText("fake:c could not be read");
    await waitFor(() => expect(lines()).toHaveLength(13));
    expect(own(missing(textsOf(document.body)))).toEqual([]);
  });

  it("a row opened, in each kind", async () => {
    open("/trading/logs");
    await loaded();
    await waitFor(() => expect(lines()).toHaveLength(13));
    const seen = new Set<string>();
    for (const time of lines().map((cells) => cells[0] ?? "")) {
      openLine(time);
      for (const text of own(missing(textsOf(document.body)))) seen.add(text);
      closeLine();
    }
    expect([...seen]).toEqual([]);
  });

  it("the command after 500 lines", async () => {
    open("/trading/logs", { accounts: [account("fake:big", "LIVE")], logs: { "fake:big": (limit) => page(many(650), limit, "fake:big") }, history: { "fake:big": () => none("fake:big") } });
    await loaded();
    await waitFor(() => expect(lines()).toHaveLength(100));
    expect(own(missing(textsOf(document.body)))).toEqual([]);
  });

});
