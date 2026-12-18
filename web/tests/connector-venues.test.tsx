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
import { connectorVenuesApi, draftName } from "../src/screens/connectors/venues/api";
import { addReducer, defaultName, startAdd, validateAdd } from "../src/screens/connectors/venues/addConnection";
import { visibleVenues, initialVenuesUi } from "../src/screens/connectors/venues/venues";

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
  venue("dnse", "DNSE", "stock_brokers", "not_installed"),
  venue("binance", "Binance", "crypto_exchanges", "needs_setup"),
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
  /** `connectors auth KEY` with what came on stdin (null: none). */
  auth: (key: string, inputs: Record<string, string> | null) => Envelope;
  /** `connectors remove KEY --yes`. */
  remove: (key: string) => Envelope;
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
        return ok({ venues: VENUES });
      case "connectors list":
        return ok({ connectors: CONNECTORS, venues: [] });
      case "connectors accounts":
        return ok({ accounts: pc.accounts.map((key) => account(key, true)) });
      case "connectors add": {
        const key = `${argv[2]}:${argv[4]}`;
        if (pc.accounts.includes(key)) {
          return fail("CONNECTOR_ACCOUNT_EXISTS", `account ${key} already exists`);
        }
        pc.accounts = [...pc.accounts, key];
        return ok({ action: "add", key, account: account(key, false) });
      }
      case "connectors auth":
        return pc.auth(String(argv[2]), stdin ? (JSON.parse(stdin) as Record<string, string>) : null);
      case "connectors remove": {
        const answer = pc.remove(String(argv[2]));
        if (answer.ok) {
          pc.accounts = pc.accounts.filter((key) => key !== argv[2]);
        }
        return answer;
      }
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
  return { calls: [], stdin: [], accounts: ["fake:main"], auth: fakeAuth, remove: () => ok({ action: "remove", key: "" }), hold: {}, ...partial };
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

// -- Test before Save: the draft account ----------------------------------------------------------------------------------

describe("Test before Save", () => {
  it("removes its draft when the venue refuses, and says the venue's words", async () => {
    pc = freshPc({ auth: (key) => fail("CONNECTOR_AUTH_FAILED", `${key}: invalid api key`) });
    const result = await connectorVenuesApi.test(REQUEST, "draft-00000001");
    expect(result).toEqual({ ok: false, message: "fake:draft-00000001: invalid api key", draft: "fake:draft-00000001", left: false });
    expect(callsOf("connectors remove")).toEqual([["connectors", "remove", "fake:draft-00000001", "--yes"]]);
    expect(pc.accounts).toEqual(["fake:main"]);
  });

  it("removes its draft when the venue accepts: nothing is kept until Save", async () => {
    const result = await connectorVenuesApi.test(REQUEST, "draft-00000002");
    expect(result.ok).toBe(true);
    expect(callsOf("connectors auth")).toEqual([["connectors", "auth", "fake:draft-00000002"]]);
    expect(callsOf("connectors remove")).toEqual([["connectors", "remove", "fake:draft-00000002", "--yes"]]);
    expect(pc.accounts).toEqual(["fake:main"]);
  });

  it("never touches an account that exists: a draft name in use is skipped, and a refused add signs in or removes nothing", async () => {
    expect(draftName(["fake:draft-00000000"], "fake", (() => { const draws = [0, 1.5 / 36 ** 8]; return () => draws.shift() ?? 0; })())).toBe("draft-00000001");
    pc = freshPc({ accounts: ["fake:main", "fake:draft-00000003"] });
    await expect(connectorVenuesApi.test(REQUEST, "draft-00000003")).rejects.toThrow(/already exists/);
    expect(callsOf("connectors auth")).toEqual([]);
    expect(callsOf("connectors remove")).toEqual([]);
    expect(pc.accounts).toEqual(["fake:main", "fake:draft-00000003"]);
  });

  it("saves the connection and keeps it: no remove", async () => {
    const outcome = await connectorVenuesApi.save(REQUEST);
    expect(outcome).toMatchObject({ kind: "saved", refused: null, account: { key: "fake:main-2" } });
    expect(callsOf("connectors remove")).toEqual([]);
    expect(pc.accounts).toEqual(["fake:main", "fake:main-2"]);
  });

  it("sends the secrets on stdin only, never in the arguments", async () => {
    await connectorVenuesApi.test(REQUEST, "draft-00000004");
    await connectorVenuesApi.save(REQUEST);
    expect(pc.calls.flat().join(" ")).not.toContain("s3cr3t-MARKER");
    expect(pc.stdin.filter((text) => text?.includes("s3cr3t-MARKER"))).toHaveLength(2);
  });
});

describe("draft names", () => {
  it("draws again until the name is not in use", () => {
    const draws = [0, 0, 1.5 / 36 ** 8];
    const next = () => draws.shift() ?? 0;
    expect(draftName(["fake:draft-00000000"], "fake", next)).toBe("draft-00000001");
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

describe("the form", () => {
  it("names a new connection main, then main-2, and refuses a name in use", () => {
    expect(defaultName("fake", ["fake:main"])).toBe("main-2");
    expect(defaultName("fake-otp", ["fake:main"])).toBe("main");
    const fake = { id: "fake", name: "Fake connector", kind: "test" as const, source: "official" as const, plugin: null, region: "", readiness: "ready" as const, detail: null, package: null, accounts: 1, test_mode: "Test", modes: { live: null, test: { connector: "fake", fields: KEY_FIELDS as never, asks: false } } };
    const add = { ...startAdd("fake", "main"), values: { api_key: "k", api_secret: "s" } };
    expect(validateAdd(add, fake, ["fake:main"]).map((problem) => problem.field)).toEqual(["name"]);
    expect(validateAdd({ ...add, name: "desk", values: {} }, fake, ["fake:main"]).map((problem) => problem.field)).toEqual(["api_key", "api_secret"]);
  });

  it("drops the values typed when the dialog closes, and keeps a draft it could not remove named", () => {
    let add = addReducer(startAdd("fake", "main"), { type: "value", field: "api_secret", value: "s3cr3t" });
    add = addReducer(add, { type: "testing" });
    add = addReducer(add, { type: "close" });
    expect(add.values).toEqual({});
    add = addReducer(add, { type: "lateTest", result: { ok: true, message: "", draft: "fake:draft-1", left: true } });
    expect(add.left).toEqual(["fake:draft-1"]);
    expect(addReducer(add, { type: "removed", draft: "fake:draft-1" }).left).toEqual([]);
  });

  it("lists the test connectors after the venues", () => {
    const rows = [
      { id: "fake", name: "Fake connector", kind: "test" as const },
      { id: "binance", name: "Binance", kind: "crypto_spot" as const },
    ].map((row) => ({ source: "official" as const, plugin: null, region: "", readiness: "ready" as const, detail: null, package: null, accounts: 0, test_mode: null, modes: { live: null, test: null }, ...row }));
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

  it("draws the add form from the venue's fields, and tests on a draft it removes", async () => {
    open("/live/connectors?add=fake");
    const dialog = await screen.findByRole("dialog", { name: "Add a connection to Fake connector" });
    expect(within(dialog).getByLabelText("Account name")).toHaveValue("main-2");
    fireEvent.change(within(dialog).getByLabelText("API key"), { target: { value: "key-1" } });
    fireEvent.change(within(dialog).getByLabelText("API secret"), { target: { value: "s3cr3t-MARKER" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Test" }));
    expect(await within(dialog).findByText("The test passed")).toBeInTheDocument();
    const [draft] = callsOf("connectors add");
    expect(draft?.[4]).toMatch(/^draft-[0-9a-z]{8}$/);
    expect(callsOf("connectors remove")).toEqual([["connectors", "remove", `fake:${draft?.[4]}`, "--yes"]]);
    expect(JSON.stringify(localStorage) + JSON.stringify(sessionStorage) + JSON.stringify(screen.getByTestId("address").textContent)).not.toContain("s3cr3t-MARKER");
  });

  it("removes the draft of a test still on its way when the dialog is closed without Save", async () => {
    const gate = gateOf();
    open("/live/connectors?add=fake", { hold: { "connectors auth": gate.held } });
    const dialog = await screen.findByRole("dialog", { name: "Add a connection to Fake connector" });
    fireEvent.change(within(dialog).getByLabelText("API key"), { target: { value: "key-1" } });
    fireEvent.change(within(dialog).getByLabelText("API secret"), { target: { value: "s3cr3t" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Test" }));
    await waitFor(() => expect(callsOf("connectors auth")).toHaveLength(1));
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await act(async () => gate.release());
    await waitFor(() => expect(callsOf("connectors remove")).toHaveLength(1));
    expect(pc.accounts).toEqual(["fake:main"]);
  });

  it("names a draft it could not remove, and deletes it on a press", async () => {
    let refuse = true;
    open("/live/connectors?add=fake", { remove: () => (refuse ? fail("CONNECTOR_ERROR", "the store is busy") : ok({ action: "remove", key: "" })) });
    const dialog = await screen.findByRole("dialog", { name: "Add a connection to Fake connector" });
    fireEvent.change(within(dialog).getByLabelText("API key"), { target: { value: "key-1" } });
    fireEvent.change(within(dialog).getByLabelText("API secret"), { target: { value: "s3cr3t" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Test" }));
    const left = await within(dialog).findByText(/^Draft left: fake:draft-/);
    expect(left).toBeInTheDocument();
    refuse = false;
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete it" }));
    await waitFor(() => expect(within(dialog).queryByText(/^Draft left:/)).not.toBeInTheDocument());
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
    expect(callsOf("connectors remove")).toEqual([]);
    expect(pc.calls.flat().join(" ")).not.toContain("123456");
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
const DATA = /^(fake|fake-otp|draft|main)[:-]|^(DNSE|Binance|Acme Exchange|acme-labs|Fake connector.*|global|API key|API secret|One-time code|Enter the code the venue sent\.|Its live package is not installed\.|No account yet\.|vth-connector-(dnse|acme)|\/.*|\d+|0+)$/;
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
