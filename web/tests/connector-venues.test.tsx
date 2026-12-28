import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { I18nBridge } from "../src/i18n";
import { TERMS } from "../src/i18n/terms";
import { translate, traceTranslations } from "../src/i18n/translate";
import { I18nProvider } from "../src/lib/i18n";
import { tradingRoutes } from "../src/routes/trading";
import { challengeOf, codeReducer, startCode, secondsLeft, canResend, canVerify } from "../src/screens/connectors/otp";
import { connectorVenuesApi, NO_ACCOUNT } from "../src/screens/connectors/venues/api";
import { addReducer, defaultName, startAdd, validateAdd } from "../src/screens/connectors/venues/addConnection";
import { VENUES_REFRESH_MS } from "../src/screens/connectors/venues/ConnectorVenues";
import { changesOf, visibleVenues, initialVenuesUi } from "../src/screens/connectors/venues/venues";

// The Connectors page (/live/connectors): the venues, Add connection with Test before Save, and the code a venue asks for,
// on a fake PC that answers the `connectors` commands. Only the bundled `fake` and `fake-otp` connectors sign in; nothing
// reaches a venue, and no real credential is read.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

const field = (name: string, label: string, kind: string, secret: boolean, extra: Record<string, unknown> = {}) => ({
  name, label, kind, required: true, secret, pattern: null, help: "", placeholder: "", default: null, options: [], ...extra,
});
const KEY_FIELDS = [field("api_key", "API key", "text", false), field("api_secret", "API secret", "secret", true)];
const OTP_STEP = {
  id: "otp", kind: "challenge", title: "One-time code", description: "Enter the code the venue sent.",
  fields: [field("otp", "One-time code", "otp", false, { pattern: "^[0-9]{6}$" })], expires_at: null, hint: null,
};
const STEPS = [{ id: "credentials", kind: "credentials", title: "Credentials", description: "", fields: KEY_FIELDS, expires_at: null, hint: null }, OTP_STEP];
const descriptor = (id: string, name: string, steps: unknown[]) => ({
  id, name, version: "1.0.0", description: "", fields: KEY_FIELDS, auth_steps: steps,
  capabilities: { markets: [], order_types: ["MARKET"], tifs: [], environments: ["SANDBOX"], supports_cancel: true, supports_partial_fill: true, supports_stream: false, instrument_source: "static", notes: "" },
  kind: "test", venue: id, installed: true, install: null,
});
const venue = (id: string, name: string, group: string, readiness: string, extra: Record<string, unknown> = {}) => ({
  venue: id, name, group, region: "global", sandbox: `${id}-sandbox`, live: id, state: "built", capabilities: {}, market_data: {}, readiness,
  detail: readiness === "ready" ? null : readiness === "not_installed" ? "Its live package is not installed." : "No account yet.",
  package: readiness === "not_installed" ? `vth-connector-${id}` : null, accounts: 0, fields: KEY_FIELDS, auth_steps: [],
  sandbox_fields: KEY_FIELDS, sandbox_auth_steps: [], owner: null, tier: "official", ...extra,
});
const VENUES = [
  venue("dnse", "DNSE", "stock_brokers", "not_installed", {
    detail: "The connector 'dnse' is in the plugin 'equitysi/connectors'. Run: vth plugins install equitysi/connectors",
    missing: [{ connector: "dnse", environment: "LIVE", plugin: "equitysi/connectors", listed: true, message: "The connector 'dnse' is in the plugin 'equitysi/connectors'. Run: vth plugins install equitysi/connectors" }],
  }),
  venue("binance", "Binance", "crypto_exchanges", "needs_setup", { missing: [], reads_only: ["LIVE"] }),
  venue("okx", "OKX", "crypto_exchanges", "not_installed", {
    sandbox: "okx-sandbox", sandbox_fields: [], detail: "The connector 'okx' is in the plugin 'equitysi/okx-sandbox', which is not in the catalog yet.",
    missing: [{ connector: "okx-sandbox", environment: "SANDBOX", plugin: "equitysi/okx-sandbox", listed: false, message: "" }],
  }),
  venue("acme", "Acme Exchange", "crypto_exchanges", "not_installed", { tier: "community", owner: "acme-labs", sandbox: null, sandbox_fields: [] }),
];
const CONNECTORS = [descriptor("fake", "Fake connector", []), descriptor("fake-otp", "Fake connector with a one-time code", STEPS)];

const account = (key: string, signedIn: boolean) => {
  const [connector = "", name = ""] = key.split(":");
  return {
    key, connector, account: name, environment: "SANDBOX", version: 1, fields: [], session: { present: signedIn, expires_at: null }, pending: null,
    authenticated_at: signedIn ? "2026-12-10T08:00:00Z" : null, live_enabled: false, max_order_value: null, max_orders_per_day: null,
    max_notional_per_day: null, caps_currency: null, created_at: "2026-12-10T08:00:00Z", updated_at: "2026-12-10T08:00:00Z", halted: false, strategy: null,
  };
};

interface Pc {
  calls: string[][];
  stdin: (string | undefined)[];
  accounts: string[];
  venues: unknown[];
  connectors: unknown[];
  /** `connectors auth KEY` with what came on stdin (null: none); `connectors test` and `add --verify` sign in with it too. */
  auth: (key: string, inputs: Record<string, string> | null) => Envelope;
  /** Held before the answer of a command, by its first two words. */
  hold: Record<string, () => Promise<void>>;
}

let pc: Pc;
const words = (argv: string[]) => argv.slice(0, 2).join(" ");
const callsOf = (command: string) => pc.calls.filter((argv) => words(argv) === command);

const transport: Transport = {
  async run(argv, stdin) {
    pc.calls.push(argv);
    pc.stdin.push(stdin);
    await pc.hold[words(argv)]?.();
    switch (words(argv)) {
      case "connectors venues":
        return ok({ venues: pc.venues });
      case "connectors list":
        return ok({ connectors: pc.connectors, venues: [] });
      case "connectors accounts":
        return ok({ accounts: pc.accounts.map((key) => account(key, true)) });
      case "connectors test": {
        // Signs in once and keeps nothing.
        const answer = pc.auth(`${argv[2]}:${argv[4]}`, null);
        return answer.ok ? ok({ connector: argv[2], accepted: true, authenticated: (answer.data as { authenticated: boolean }).authenticated, step: (answer.data as { step: unknown }).step, kept: false }) : answer;
      }
      case "connectors add": {
        const key = `${argv[2]}:${argv[4]}`;
        if (pc.accounts.includes(key)) {
          return fail("CONNECTOR_ACCOUNT_EXISTS", `account ${key} already exists`);
        }
        // `--verify`: kept only once the venue accepted the credentials.
        const signed = argv.includes("--verify") ? pc.auth(key, null) : null;
        if (signed && !signed.ok) {
          return signed;
        }
        pc.accounts = [...pc.accounts, key];
        const step = (signed?.data as { step?: unknown } | undefined)?.step ?? null;
        return ok({ action: "add", key, account: account(key, step === null), step });
      }
      case "connectors auth":
        return pc.auth(String(argv[2]), stdin ? (JSON.parse(stdin) as Record<string, string>) : null);
      default:
        return fail("UNEXPECTED", argv.join(" "));
    }
  },
  stream() {
    return { cancel() {}, done: Promise.resolve(ok({})) };
  },
};

/** The fake connectors: `wrong` as the secret is refused; fake-otp asks for 123456. */
function fakeAuth(key: string, inputs: Record<string, string> | null): Envelope {
  if (key.startsWith("fake-otp:")) {
    if (inputs?.otp === undefined) {
      return ok({ key, authenticated: false, step: OTP_STEP, account: account(key, false) });
    }
    return inputs.otp === "123456" ? ok({ key, authenticated: true, step: null, account: account(key, true) }) : fail("CONNECTOR_AUTH_FAILED", "the one-time code was rejected");
  }
  return ok({ key, authenticated: true, step: null, account: account(key, true) });
}

function freshPc(partial: Partial<Pc> = {}): Pc {
  return { calls: [], stdin: [], venues: VENUES, connectors: CONNECTORS, accounts: ["fake:main"], auth: fakeAuth, hold: {}, ...partial };
}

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
  pc = freshPc(partial);
  setTransport(transport);
  const router = createMemoryRouter([{ element: <Probe />, children: tradingRoutes }], { initialEntries: [address] });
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
  pc = freshPc();
  setTransport(transport);
});
afterEach(() => {
  cleanup();
  setTransport(null);
});

const REQUEST = { venue: "fake", connector: "fake", name: "main-2", values: { api_key: "key-1", api_secret: "s3cr3t-MARKER" } };

// -- Test before Save: `connectors test`, then `connectors add --verify` -------------------------------------------------

describe("Test before Save", () => {
  it("signs in with `connectors test` and keeps nothing; a refusal is the venue's words", async () => {
    pc = freshPc({ auth: () => fail("CONNECTOR_AUTH_FAILED", "invalid api key") });
    expect(await connectorVenuesApi.test(REQUEST)).toEqual({ ok: false, message: "invalid api key" });
    expect(callsOf("connectors test")).toEqual([["connectors", "test", "fake", "--account", "main-2", "--fields-file", "-"]]);
    expect(callsOf("connectors add")).toEqual([]);
    expect(pc.accounts).toEqual(["fake:main"]);
  });

  it("says the venue accepted the credentials, and that nothing was kept", async () => {
    const result = await connectorVenuesApi.test(REQUEST);
    expect(result).toEqual({ ok: true, message: "The venue accepted the credentials. Nothing was kept: save to add the connection." });
    expect(pc.accounts).toEqual(["fake:main"]);
  });

  it("a field the command refuses is not a failed test: it rejects with the field", async () => {
    pc = freshPc({ auth: () => fail("CONNECTOR_CONFIG", "connector 'fake' has no field 'x'") });
    await expect(connectorVenuesApi.test(REQUEST)).rejects.toThrow(/has no field/);
  });

  it("saves with `--verify`: kept once the venue accepted it, nothing kept when it refused", async () => {
    const outcome = await connectorVenuesApi.save(REQUEST);
    expect(outcome).toMatchObject({ kind: "saved", account: { key: "fake:main-2" } });
    expect(callsOf("connectors add")).toEqual([["connectors", "add", "fake", "--account", "main-2", "--verify", "--fields-file", "-"]]);
    expect(pc.accounts).toEqual(["fake:main", "fake:main-2"]);
    pc = freshPc({ auth: () => fail("CONNECTOR_AUTH_FAILED", "invalid api key") });
    await expect(connectorVenuesApi.save(REQUEST)).rejects.toThrow("invalid api key");
    expect(pc.accounts).toEqual(["fake:main"]);
  });

  it("a venue that asks for a code: saved, and the code step comes back with it", async () => {
    const outcome = await connectorVenuesApi.save({ ...REQUEST, venue: "fake-otp", connector: "fake-otp", name: "main" });
    expect(outcome).toMatchObject({ kind: "challenge", key: "fake-otp:main", challenge: { codeField: "otp" } });
  });

  it("sends the secrets on stdin only, never in the arguments", async () => {
    await connectorVenuesApi.test(REQUEST);
    await connectorVenuesApi.save(REQUEST);
    expect(pc.calls.flat().join(" ")).not.toContain("s3cr3t-MARKER");
    expect(pc.stdin.filter((text) => text?.includes("s3cr3t-MARKER"))).toHaveLength(2);
  });
});

// -- the code a venue asks for --------------------------------------------------------------------------------------------

describe("the code step", () => {
  const challenge = challengeOf({ ...OTP_STEP, expires_at: "2026-12-10T08:05:00Z" } as Parameters<typeof challengeOf>[0]);

  it("reads the digits, the field and the end from the venue's step", () => {
    expect(challenge).toMatchObject({ codeField: "otp", digits: 6, wayField: null, sendable: false, expires_at: "2026-12-10T08:05:00Z" });
  });

  it("takes digits only, verifies a whole code while it lives, and resends only once it ended", () => {
    let entry = codeReducer(startCode(challenge), { type: "code", value: "12a34567" });
    expect(entry.code).toBe("123456");
    const before = new Date("2026-12-10T08:04:00Z");
    const after = new Date("2026-12-10T08:06:00Z");
    expect(secondsLeft(entry, before)).toBe(60);
    expect(canVerify(entry, before)).toBe(true);
    expect(canResend(entry, before)).toBe(false);
    expect(canVerify(entry, after)).toBe(false);
    expect(canResend(entry, after)).toBe(true);
    entry = codeReducer(entry, { type: "refused", error: { code: "CONNECTOR_AUTH_FAILED", message: "the one-time code was rejected", problems: [], retryable: false, command: null } });
    expect(entry).toMatchObject({ wrong: "the one-time code was rejected", code: "", ended: false });
    entry = codeReducer(entry, { type: "refused", error: { code: "CONNECTOR_CHALLENGE_EXPIRED", message: "expired", problems: [], retryable: false, command: null } });
    expect(entry).toMatchObject({ ended: true, wrong: null });
    expect(secondsLeft(entry, before)).toBe(0);
  });
});

describe("Resend", () => {
  it("asks the venue for a new code with `connectors auth KEY --resend` where the step sends one, the way on stdin", async () => {
    const sendable = { ...OTP_STEP, fields: [field("otp", "One-time code", "otp", false, { required: false }), field("otp_type", "Way", "select", false, { options: ["email_otp", "smart_otp"], default: "email_otp" })] };
    pc = freshPc({ auth: (key) => ok({ key, authenticated: false, step: sendable, account: account(key, false) }) });
    const challenge = challengeOf(sendable as Parameters<typeof challengeOf>[0]);
    expect(challenge.sendable).toBe(true);
    const again = await connectorVenuesApi.resend("fake-otp:main", { ...startCode(challenge), way: "smart_otp" });
    expect(again.codeField).toBe("otp");
    expect(callsOf("connectors auth")).toEqual([["connectors", "auth", "fake-otp:main", "--resend", "--fields-file", "-"]]);
    expect(pc.stdin.at(-1)).toBe(JSON.stringify({ otp_type: "smart_otp" }));
  });
});

describe("the form", () => {
  it("names a new connection main, then main-2, and refuses a name in use", () => {
    expect(defaultName("fake", ["fake:main"])).toBe("main-2");
    expect(defaultName("fake-otp", ["fake:main"])).toBe("main");
    const fake = { id: "fake", name: "Fake connector", kind: "test" as const, source: "official" as const, plugin: null, region: "", readiness: "ready" as const, detail: null, package: null, accounts: 1, connectors: [{ connector: "fake", mode: "test" as const, fields: KEY_FIELDS as never, asks: false }], missing: [], readsOnly: [] };
    const add = { ...startAdd("fake", "main", "fake"), values: { api_key: "k", api_secret: "s" } };
    expect(validateAdd(add, fake, ["fake:main"]).map((problem) => problem.field)).toEqual(["name"]);
    expect(validateAdd({ ...add, name: "desk", values: {} }, fake, ["fake:main"]).map((problem) => problem.field)).toEqual(["api_key", "api_secret"]);
  });

  it("drops the values typed when the dialog closes", () => {
    let add = addReducer(startAdd("fake", "main"), { type: "value", field: "api_secret", value: "s3cr3t" });
    add = addReducer(add, { type: "testing" });
    add = addReducer(add, { type: "close" });
    expect(add.values).toEqual({});
  });

  it("lists the test connectors after the venues", () => {
    const rows = [
      { id: "fake", name: "Fake connector", kind: "test" as const },
      { id: "binance", name: "Binance", kind: "crypto_spot" as const },
    ].map((row) => ({ source: "official" as const, plugin: null, region: "", readiness: "ready" as const, detail: null, package: null, accounts: 0, connectors: [], missing: [], readsOnly: [], ...row }));
    expect(visibleVenues(rows, initialVenuesUi).map((row) => row.id)).toEqual(["binance", "fake"]);
  });
});

// -- the page -------------------------------------------------------------------------------------------------------------

describe("the venues", () => {
  it("lists every venue with its kind, source and status in words, and a bundled test connector", async () => {
    open("/live/connectors");
    const table = await screen.findByRole("table", { name: "Venues" });
    expect(within(table).getByText("DNSE")).toBeInTheDocument();
    expect(within(table).getByText("Acme Exchange")).toBeInTheDocument();
    expect(within(table).getByText("Fake connector")).toBeInTheDocument();
    expect(within(table).getAllByText("Community")).toHaveLength(1);
    // DNSE's live package is missing but its sandbox is in the core: a test connection can be added. Acme has no sandbox.
    expect(within(table).getByRole("button", { name: "Add connection DNSE" })).toBeInTheDocument();
    expect(within(table).getByRole("button", { name: "Install Acme Exchange" })).toBeInTheDocument();
    expect(within(table).getByRole("button", { name: "Add connection Binance" })).toBeInTheDocument();
  });

  it("offers the plugin that is missing, says when the catalog does not list it, and marks what only reads", async () => {
    const at = () => screen.getByTestId("address").textContent;
    open("/live/connectors");
    const table = await screen.findByRole("table", { name: "Venues" });
    const row = (name: string) => within(within(table).getByText(name).closest("tr") as HTMLElement);
    expect(row("Binance").getByText("Read only")).toBeInTheDocument();
    expect(row("DNSE").queryByText("Read only")).toBeNull();
    expect(row("Binance").queryByRole("button", { name: /^Install/ })).toBeNull();
    expect(row("OKX").getByText("Not in the catalog yet")).toBeInTheDocument();
    expect(row("OKX").queryByRole("button", { name: /^Install/ })).toBeNull();
    // The address starts the review of that plugin in the install section below (plugin-installs.test.tsx).
    fireEvent.click(row("DNSE").getByRole("button", { name: "Install DNSE" }));
    expect(at()).toContain("install=equitysi.connectors");
  });

  it("a venue whose sandbox works is not called not installed because its live package is missing", async () => {
    open("/live/connectors", { venues: VENUES.map((row) => (row.venue === "dnse" ? { ...row, accounts: 1 } : row)) });
    const table = await screen.findByRole("table", { name: "Venues" });
    const row = within(within(table).getByText("DNSE").closest("tr") as HTMLElement);
    expect(row.getByText("Ready")).toBeInTheDocument();
    expect(row.queryByText("Package not installed")).toBeNull();
    expect(row.getByRole("button", { name: "Install DNSE" })).toBeInTheDocument();
  });

  it("offers every connector the server lists for a venue, the one to install off with its step, and says test or real money", async () => {
    const second = { ...descriptor("binance-demo", "Binance demo", []), kind: "sandbox", venue: "binance" };
    open("/live/connectors?add=binance", { connectors: [...CONNECTORS, second] });
    const dialog = await screen.findByRole("dialog", { name: "Add a connection to Binance" });
    const test = within(within(dialog).getByRole("group", { name: "Sandbox (test money)" }));
    expect(test.getAllByRole("radio").map((radio) => radio.getAttribute("value"))).toEqual(["binance-sandbox", "binance-demo"]);
    expect(within(dialog).getByRole("radio", { name: /binance-sandbox/ })).toBeChecked();
    expect(within(dialog).getByText("Test money. The connector decides it.")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("radio", { name: /binance-demo/ }));
    expect(within(dialog).getByText(/The account's key is binance-demo:main\./)).toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText("API key"), { target: { value: "key-1" } });
    fireEvent.change(within(dialog).getByLabelText("API secret"), { target: { value: "s3cr3t" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await screen.findByText("binance-demo:main is connected");
    expect(callsOf("connectors add")).toEqual([["connectors", "add", "binance-demo", "--account", "main", "--verify", "--fields-file", "-"]]);
  });

  it("a live connector that is missing is off, with the server's own step", async () => {
    open("/live/connectors?add=dnse");
    const dialog = await screen.findByRole("dialog", { name: "Add a connection to DNSE" });
    const live = within(dialog).getByRole("radio", { name: /Live connector: dnse/ });
    expect(live).toBeDisabled();
    expect(within(dialog).getByText(/vth plugins install equitysi\/connectors/)).toBeInTheDocument();
  });

  it("a plugin's own venue is listed from the server's rows, and a plugin that cannot be loaded has a row with its error", async () => {
    const own = { ...descriptor("acme-one", "Acme One", []), kind: "live", venue: "acme-one", tier: "community", owner: "acme-labs", capabilities: { ...descriptor("x", "x", []).capabilities, markets: ["crypto_spot"] } };
    const broken = { ...descriptor("bad-connector:venue", "bad-connector", []), kind: "live", installed: false, error: "ImportError: no module named 'bad'", tier: "community", owner: "bad" };
    open("/live/connectors", { connectors: [...CONNECTORS, own, broken] });
    const table = await screen.findByRole("table", { name: "Venues" });
    const row = (name: string) => within(within(table).getAllByText(name)[0]?.closest("tr") as HTMLElement);
    expect(row("Acme One").getByRole("button", { name: "Add connection Acme One" })).toBeInTheDocument();
    fireEvent.click(row("bad-connector").getByRole("button", { name: "Could not be loaded. Why" }));
    expect(await screen.findByText("ImportError: no module named 'bad'")).toBeInTheDocument();
    expect(row("bad-connector").queryByRole("button", { name: /^(Install|Add connection)/ })).toBeNull();
  });

  it("draws the add form from the venue's fields, and tests with `connectors test`", async () => {
    open("/live/connectors?add=fake");
    const dialog = await screen.findByRole("dialog", { name: "Add a connection to Fake connector" });
    expect(within(dialog).getByLabelText("Account name")).toHaveValue("main-2");
    fireEvent.change(within(dialog).getByLabelText("API key"), { target: { value: "key-1" } });
    fireEvent.change(within(dialog).getByLabelText("API secret"), { target: { value: "s3cr3t-MARKER" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Test" }));
    expect(await within(dialog).findByText("The test passed")).toBeInTheDocument();
    expect(callsOf("connectors test")).toEqual([["connectors", "test", "fake", "--account", "main-2", "--fields-file", "-"]]);
    expect(callsOf("connectors add")).toEqual([]);
    expect(JSON.stringify(localStorage) + JSON.stringify(sessionStorage) + JSON.stringify(screen.getByTestId("address").textContent)).not.toContain("s3cr3t-MARKER");
  });

  it("a test still on its way when the dialog is closed shows nothing and keeps nothing", async () => {
    const gate = gateOf();
    open("/live/connectors?add=fake", { hold: { "connectors test": gate.held } });
    const dialog = await screen.findByRole("dialog", { name: "Add a connection to Fake connector" });
    fireEvent.change(within(dialog).getByLabelText("API key"), { target: { value: "key-1" } });
    fireEvent.change(within(dialog).getByLabelText("API secret"), { target: { value: "s3cr3t" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Test" }));
    await waitFor(() => expect(callsOf("connectors test")).toHaveLength(1));
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await act(async () => gate.release());
    expect(screen.queryByText("The test passed")).not.toBeInTheDocument();
    expect(pc.accounts).toEqual(["fake:main"]);
  });

  it("a refused Save keeps nothing and says the venue's words", async () => {
    open("/live/connectors?add=fake", { auth: () => fail("CONNECTOR_AUTH_FAILED", "invalid api key") });
    const dialog = await screen.findByRole("dialog", { name: "Add a connection to Fake connector" });
    fireEvent.change(within(dialog).getByLabelText("API key"), { target: { value: "key-1" } });
    fireEvent.change(within(dialog).getByLabelText("API secret"), { target: { value: "s3cr3t" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByText("The connection was not saved")).toBeInTheDocument();
    expect(within(dialog).getByText(/invalid api key Nothing was kept/)).toBeInTheDocument();
    expect(pc.accounts).toEqual(["fake:main"]);
  });

  it("saves, asks for the code the venue sent, and says a wrong code before it connects", async () => {
    open("/live/connectors?add=fake-otp");
    const dialog = await screen.findByRole("dialog", { name: "Add a connection to Fake connector with a one-time code" });
    fireEvent.change(within(dialog).getByLabelText("API key"), { target: { value: "key-1" } });
    fireEvent.change(within(dialog).getByLabelText("API secret"), { target: { value: "s3cr3t" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    const confirm = await screen.findByRole("dialog", { name: "Confirm fake-otp:main" });
    fireEvent.change(within(confirm).getByLabelText("Code"), { target: { value: "000000" } });
    fireEvent.click(within(confirm).getByRole("button", { name: "Verify" }));
    expect(await within(confirm).findByText("The code was not accepted")).toBeInTheDocument();
    fireEvent.change(within(confirm).getByLabelText("Code"), { target: { value: "123456" } });
    fireEvent.click(within(confirm).getByRole("button", { name: "Verify" }));
    expect(await screen.findByText("fake-otp:main is connected")).toBeInTheDocument();
    expect(pc.accounts).toEqual(["fake:main", "fake-otp:main"]);
    expect(pc.calls.flat().join(" ")).not.toContain("123456");
  });
});

// -- what changes while the page is open, and a restart ---------------------------------------------------------------------

const RESTARTING = venue("acme", "Acme Exchange", "crypto_exchanges", "not_installed", { tier: "community", owner: "acme-labs", sandbox: null, sandbox_fields: [], restart_pending: true });

describe("a venue that changes while the page is open", () => {
  afterEach(() => vi.useRealTimers());

  it("is told above the list and its row is marked, after the page read the venues again", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    open("/live/connectors");
    const table = await screen.findByRole("table", { name: "Venues" });
    expect(screen.queryByText(/ is now /)).toBeNull();
    pc.venues = VENUES.map((row) => (row.venue === "binance" ? { ...row, readiness: "ready", detail: null, accounts: 1 } : row));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(VENUES_REFRESH_MS + 100);
    });
    expect(await screen.findByText("Binance is now Ready")).toBeInTheDocument();
    expect(within(table).getByTitle("Changed while this page was open").closest("tr")).toHaveTextContent("Binance");
    expect(missing(textsOf(document.body))).toEqual([]);
  });

  it("names only another status of a venue both reads have, and an install by its connectors", () => {
    const row = (id: string, readiness: "ready" | "needs_setup" | "not_installed", connectors: number) =>
      ({ id, name: id, readiness, connectors: Array.from({ length: connectors }, () => ({ connector: id })) }) as unknown as Parameters<typeof changesOf>[0][number];
    const before = [row("a", "ready", 1), row("b", "not_installed", 0), row("c", "needs_setup", 1)];
    const after = [row("a", "ready", 1), row("b", "needs_setup", 1), row("c", "ready", 1), row("new", "ready", 1)];
    expect(changesOf(before, after)).toEqual([
      { id: "b", name: "b", readiness: "needs_setup", installed: true },
      { id: "c", name: "c", readiness: "ready", installed: false },
    ]);
    expect(changesOf([], after)).toEqual([]);
  });
});

describe("a venue that is not ready to connect", () => {
  it("whose package waits for a restart offers no Install, in the list and in the dialog", async () => {
    open("/live/connectors?add=acme", { venues: [RESTARTING] });
    const dialog = await screen.findByRole("dialog", { name: /^Add a connection/ });
    expect(within(dialog).getByText("Installed, restart needed")).toBeInTheDocument();
    expect(within(dialog).getByText("Installed. Restart vth to load it. It lists no fields until then.")).toBeInTheDocument();
    const row = within((await screen.findByRole("table", { name: "Venues", hidden: true })).querySelector("tbody tr") as HTMLElement);
    expect(row.getByText("Installed, restart needed")).toBeInTheDocument();
    expect(row.queryByRole("button", { name: /^Install/, hidden: true })).toBeNull();
    expect(missing(textsOf(document.body))).toEqual([]);
  });

  it("says what else is missing on the PC, and not that it has no connection yet", async () => {
    const needs = (detail: string) => ({ venues: [venue("binance", "Binance", "crypto_exchanges", "needs_setup", { missing: [], detail })] });
    const form = async () => within(await screen.findByRole("dialog", { name: /^Add a connection/ }));
    open("/live/connectors?add=binance", needs("Set the proxy of this venue first."));
    expect((await form()).getByText("Needs setup")).toBeInTheDocument();
    expect((await form()).getByText("Set the proxy of this venue first.")).toBeInTheDocument();
    cleanup();
    open("/live/connectors?add=binance", needs(NO_ACCOUNT));
    expect((await form()).getByLabelText("API key")).toBeInTheDocument();
    expect((await form()).queryByText("Needs setup")).toBeNull();
  });
});

// -- Vietnamese -----------------------------------------------------------------------------------------------------------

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
/** The PC's data is shown as it is: venue and connector names, keys, the venue's own words. */
const DATA = /^(fake|fake-otp|draft|main)[:-]|^(DNSE|Binance|OKX|Acme Exchange|acme-labs|Fake connector.*|global|API key|API secret|One-time code|Enter the code the venue sent\.|Its live package is not installed\.|No account yet\.|vth-connector-(dnse|acme)|\/.*|\d+|0+)$/;
/** A status chip's button reads "<status>. Why", each half translated on its own. */
const chip = (text: string) => text.endsWith(". Why") && held(text.slice(0, -5));
const missing = (texts: readonly string[]) => texts.filter((text) => !exempt(text) && !DATA.test(text) && !chip(text) && !held(text)).sort();

describe("every text of the Connectors page has a Vietnamese entry", () => {
  it("the venues and the add form after a test", async () => {
    open("/live/connectors?add=fake");
    const dialog = await screen.findByRole("dialog", { name: "Add a connection to Fake connector" });
    fireEvent.change(within(dialog).getByLabelText("API key"), { target: { value: "key-1" } });
    fireEvent.change(within(dialog).getByLabelText("API secret"), { target: { value: "s3cr3t" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Test" }));
    await within(dialog).findByText("The test passed");
    expect(missing(textsOf(document.body))).toEqual([]);
  });

  it("the code step and the connection added", async () => {
    open("/live/connectors?add=fake-otp");
    const dialog = await screen.findByRole("dialog", { name: "Add a connection to Fake connector with a one-time code" });
    fireEvent.change(within(dialog).getByLabelText("API key"), { target: { value: "key-1" } });
    fireEvent.change(within(dialog).getByLabelText("API secret"), { target: { value: "s3cr3t" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    const confirm = await screen.findByRole("dialog", { name: "Confirm fake-otp:main" });
    const texts = textsOf(document.body);
    fireEvent.change(within(confirm).getByLabelText("Code"), { target: { value: "123456" } });
    fireEvent.click(within(confirm).getByRole("button", { name: "Verify" }));
    await screen.findByText("fake-otp:main is connected");
    expect(missing([...texts, ...textsOf(document.body)])).toEqual([]);
  });
});
