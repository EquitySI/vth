import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createArgv, parseCreated, parseOrigins } from "../src/api/exportKeys";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import type { ActingCall, ProposalRow } from "../src/design/contract/connections";
import { I18nBridge } from "../src/i18n";
import { TERMS } from "../src/i18n/terms";
import { translate } from "../src/i18n/translate";
import { vi as CATALOG } from "../src/i18n/vi";
import { I18nProvider, LOCALE_KEY } from "../src/lib/i18n";
import { Connections } from "../src/pages/Connections";
import { systemRoutes } from "../src/routes/system";
import { tradingRoutes } from "../src/routes/trading";

const desktop = vi.hoisted(() => ({ on: false }));
vi.mock("../src/api/desktop", () => ({ isDesktop: () => desktop.on }));

// A made-up key in the real format (Spec 38 section 2.1); it never existed on any server.
const KEY = `vtk_${"fake".repeat(9)}abcwxyz`;
const BASE = window.location.origin;
const EVENTS = `${BASE}/api/v1/export/events`;
const MCP = `${BASE}/api/v1/export/mcp`;

const created = (base = BASE, withKeyUrl = true) => ({
  id: "k_3c4d5e6f7a",
  name: "ingest",
  key: KEY,
  hint: "wxyz",
  topics: ["orders", "runs"],
  origins: ["http://localhost:3000"],
  created_at: "2026-11-30T08:00:00Z",
  expires_at: null,
  urls: {
    events: `${base}/api/v1/export/events`,
    ...(withKeyUrl ? { events_with_key: `${base}/api/v1/export/events?key=${KEY}` } : {}),
    mcp: `${base}/api/v1/export/mcp`,
  },
  curl: `curl -N -H "Authorization: Bearer ${KEY}" ${base}/api/v1/export/events`,
  mcp_config: { url: `${base}/api/v1/export/mcp`, headers: { Authorization: `Bearer ${KEY}` } },
});

const ROW = {
  id: "k_0a1b2c3d4e",
  name: "dashboard",
  hint: "wxyz",
  topics: ["orders", "runs"],
  origins: ["http://localhost:3000"],
  created_at: "2026-11-30T08:00:00Z",
  expires_at: "2099-12-30T08:00:00Z",
  state: "active",
  last_used_at: "2026-11-30T09:00:00Z",
  last_ip: "127.0.0.1",
  last_origin: "http://localhost:3000",
  last_user_agent: "curl/8",
  use_count: 7,
};
const OLD = { ...ROW, id: "k_9f8e7d6c5b", name: "old-feed", hint: "q9Zt", state: "revoked", use_count: 0, last_ip: null, last_used_at: null, last_origin: null };

const ok = (data: unknown, schema = "vt.export.keys.v1"): Envelope => ({ ok: true, schema, data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

let seen: string[][] = [];
let onCreate: () => Envelope | Promise<Envelope> = () => ok(created(), "vt.export.key.v1");
let onShow: () => Envelope | Promise<Envelope> = () => showAnswer();
let onRevoke: (argv: string[]) => Envelope | Promise<Envelope> = () => ok({ revoked: 1, ids: [ROW.id] }, "vt.export.revoke.v1");
let listed = [ROW, OLD];
let proposals: ProposalRow[] = [];
let calls: ActingCall[] = [];
let hold: Promise<void> = Promise.resolve();
let failList = false;

const showAnswer = () =>
  ok({ ...ROW, uses: [{ ip: "10.0.0.5", origin: "", user_agent: "mcp-client/1", route: "/api/v1/export/mcp", first_seen: "2026-11-30T08:30:00Z", last_seen: "2026-11-30T09:00:00Z", count: 3 }] }, "vt.export.key.v1");

async function answer(argv: string[]): Promise<Envelope> {
  await hold;
  const path = argv.slice(0, 3).join(" ");
  if (path === "export keys list") return failList ? fail("INTERNAL", "the key store is locked") : ok({ keys: listed });
  if (path === "export keys create") return onCreate();
  if (path === "export keys show") return onShow();
  if (path === "export keys revoke") return onRevoke(argv);
  if (path === "export act list") return ok({ grants: [] }, "vt.export.act.grants.v1");
  if (path === "export actions list") return ok({ proposals }, "vt.export.actions.v1");
  if (path === "export actions log") return ok({ calls }, "vt.export.actions.log.v1");
  return fail("USAGE", "unknown");
}

const transport: Transport = {
  run: async (argv) => {
    seen.push(argv);
    return answer(argv);
  },
  stream: () => ({ cancel() {}, done: Promise.resolve(ok({})) }),
};

const sent = (...prefix: string[]) => seen.filter((argv) => prefix.every((part, i) => argv[i] === part));

function setup(locale: "en" | "vi" = "en", at = "/connections?view=export") {
  localStorage.setItem(LOCALE_KEY, locale);
  const router = createMemoryRouter(
    [{ path: "/connections", element: <Connections /> }, { path: "/", element: <p>home</p> }],
    { initialEntries: [at] },
  );
  const view = render(
    <I18nProvider>
      <I18nBridge>
        <RouterProvider router={router} />
      </I18nBridge>
    </I18nProvider>,
  );
  return { router, view };
}

const flush = () => act(async () => { for (let i = 0; i < 12; i++) await Promise.resolve(); });
const writes = vi.fn(async (_text: string) => undefined);
const console$ = { log: vi.fn(), info: vi.fn(), warn: vi.fn(), error: vi.fn(), debug: vi.fn() };
const idbOpen = vi.fn();

/** Every place outside the dialog where a library or the page could keep the key. */
function keptAnywhere(router: ReturnType<typeof createMemoryRouter>, withDom = true): string[] {
  const places: Record<string, string> = {
    dom: withDom ? document.documentElement.outerHTML : "",
    title: document.title,
    localStorage: JSON.stringify({ ...localStorage }),
    sessionStorage: JSON.stringify({ ...sessionStorage }),
    router: JSON.stringify(router.state.location) + JSON.stringify(window.history.state) + window.location.href,
    console: JSON.stringify(Object.values(console$).flatMap((f) => f.mock.calls)),
    indexedDB: JSON.stringify(idbOpen.mock.calls),
  };
  return Object.entries(places).filter(([, text]) => text.includes(KEY) || text.includes(KEY.slice(4, 30))).map(([name]) => name);
}

beforeEach(() => {
  seen = [];
  desktop.on = false;
  onCreate = () => ok(created(), "vt.export.key.v1");
  onShow = () => showAnswer();
  onRevoke = () => ok({ revoked: 1, ids: [ROW.id] }, "vt.export.revoke.v1");
  listed = [ROW, OLD];
  proposals = [];
  calls = [];
  hold = Promise.resolve();
  failList = false;
  localStorage.clear();
  sessionStorage.clear();
  setTransport(transport);
  writes.mockClear();
  idbOpen.mockClear();
  Object.defineProperty(navigator, "clipboard", { value: { writeText: writes }, configurable: true });
  vi.stubGlobal("indexedDB", { open: idbOpen });
  for (const [name, fn] of Object.entries(console$)) {
    fn.mockClear();
    vi.spyOn(console, name as keyof typeof console$).mockImplementation(fn);
  }
});

afterEach(() => {
  setTransport(null);
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const press = (name: string | RegExp, root: { getByRole: typeof screen.getByRole } = screen) => fireEvent.click(root.getByRole("button", { name }));
const dialogOf = (name: string | RegExp) => screen.findByRole("dialog", { name });

/** Open "Create an export key", fill it and press Create key. */
async function createKey(fill: { name?: string; origins?: string; expires?: string; uncheck?: string[]; double?: boolean } = {}) {
  await screen.findByRole("tab", { name: /Export keys/ });
  press("Create export key");
  const form = within(await dialogOf("Create an export key"));
  fireEvent.change(form.getByLabelText("Name"), { target: { value: fill.name ?? "ingest" } });
  for (const topic of fill.uncheck ?? []) fireEvent.click(form.getByRole("checkbox", { name: new RegExp(`^${topic}`) }));
  if (fill.origins !== undefined) fireEvent.change(form.getByLabelText("Allowed web origins (optional)"), { target: { value: fill.origins } });
  if (fill.expires !== undefined) {
    fireEvent.click(form.getByRole("combobox", { name: /Expires/ }));
    fireEvent.click(await screen.findByRole("option", { name: fill.expires }));
  }
  const button = form.getByRole("button", { name: "Create key" });
  fireEvent.click(button);
  if (fill.double) fireEvent.click(button);
}

const keyDialog = () => dialogOf("Export key ingest");

describe("export key calls", () => {
  it("builds the create argv with each option as one --name=value element", () => {
    expect(createArgv({ name: "dash", topics: ["orders", "runs"], origins: ["http://a.example", "-x"], expiresDays: 30, base: "http://127.0.0.1:8000" })).toEqual([
      "export", "keys", "create", "dash", "--topic=orders", "--topic=runs", "--origin=http://a.example", "--origin=-x", "--expires-days=30", "--base-url=http://127.0.0.1:8000",
    ]);
  });

  it("keeps the name as the positional argument right after create", () => {
    expect(createArgv({ name: "-feed", topics: ["orders"], origins: [], expiresDays: null, base: "http://127.0.0.1:8000" })).toEqual([
      "export", "keys", "create", "-feed", "--topic=orders", "--base-url=http://127.0.0.1:8000",
    ]);
  });

  it("reads one origin per line", () => {
    expect(parseOrigins(" http://a.example \r\n\n http://b.example:3000\n")).toEqual(["http://a.example", "http://b.example:3000"]);
  });

  it("takes every copy text from the create answer", () => {
    const k = parseCreated(created());
    expect(k.eventsWithKey).toBe(`${EVENTS}?key=${KEY}`);
    expect(k.header).toBe(`Authorization: Bearer ${KEY}`);
    expect(k.curl).toBe(`curl -N -H "Authorization: Bearer ${KEY}" ${EVENTS}`);
    expect(JSON.parse(k.mcpConfig)).toEqual({ url: MCP, headers: { Authorization: `Bearer ${KEY}` } });
    expect([k.topics, k.origins, k.created_at, k.expires_at]).toEqual([["orders", "runs"], ["http://localhost:3000"], "2026-11-30T08:00:00Z", null]);
  });

  it.each([
    ["no urls", { ...created(), urls: undefined }],
    ["a malformed key", { ...created(), key: `${KEY}"\n` }],
    ["a config for another key", { ...created(), mcp_config: { url: MCP, headers: { Authorization: "Bearer vtk_other" } } }],
    ["a config for another address", { ...created(), mcp_config: { url: "http://elsewhere.example/mcp", headers: { Authorization: `Bearer ${KEY}` } } }],
  ])("refuses an answer with %s and names no value", (_name, data) => {
    expect(() => parseCreated(data)).toThrowError(/not in the expected shape/);
    try { parseCreated(data); } catch (e) { expect(String((e as Error).message)).not.toContain(KEY.slice(4, 30)); }
  });
});

describe("Connections page", () => {
  it("serves /live/connectors, where the old /connections goes", () => {
    expect(tradingRoutes.map((route) => route.path)).toContain("/live/connectors");
    expect(systemRoutes.map((route) => route.path)).not.toContain("/connections");
  });

  it("draws the loading parts with their names while the first read runs, then the keys", async () => {
    let release: () => void = () => undefined;
    hold = new Promise<void>((done) => { release = done; });
    setup();
    expect(screen.getByRole("status", { name: "Loading the export keys" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading the key list" })).toBeInTheDocument();
    release();
    await flush();
    expect(screen.queryByRole("status", { name: "Loading the export keys" })).toBeNull();
    expect(await screen.findByText("dashboard")).toBeInTheDocument();
  });

  it("lists the keys with their state, topics, origin, last use and count", async () => {
    setup();
    const table = within(await screen.findByRole("table", { name: "Export keys" }));
    const row = within((await table.findByText("dashboard")).closest("tr")!);
    for (const text of ["\u2026wxyz", "Active", "Orders, Runs", "http://localhost:3000", "7"]) expect(row.getAllByText(text).length).toBeGreaterThan(0);
    const old = within(table.getByText("old-feed").closest("tr")!);
    expect(old.getAllByText("Revoked").length).toBeGreaterThan(0);
    expect(old.queryByRole("button", { name: /^Revoke / })).toBeNull();
    expect(screen.getByRole("tab", { name: /Export keys/ })).toHaveAttribute("aria-selected", "true");
    // The first read asks for the keys, the grants, the proposals and the log, and nothing else.
    expect(seen.map((argv) => argv.slice(0, 3).join(" ")).sort()).toEqual(["export act list", "export actions list", "export actions log", "export keys list"]);
    expect(sent("export", "keys", "list")).toEqual([["export", "keys", "list"]]);
  });

  it("says so when there is no key", async () => {
    listed = [];
    setup();
    expect(await screen.findByText("No export keys")).toBeInTheDocument();
    press("Create export key", within(screen.getByText("No export keys").closest("section, div")!.parentElement as HTMLElement));
    expect(await dialogOf("Create an export key")).toBeInTheDocument();
  });

  it("opens a row to read its clients with export keys show, and Loading the clients first", async () => {
    let release: () => void = () => undefined;
    onShow = () => new Promise<Envelope>((done) => { release = () => done(showAnswer()); });
    setup();
    fireEvent.click(await screen.findByRole("button", { name: /Clients of dashboard/ }));
    const box = within(await dialogOf("Clients of dashboard"));
    expect(box.getByRole("status", { name: "Loading the clients" })).toBeInTheDocument();
    await act(async () => release());
    expect(await box.findByText("mcp-client/1")).toBeInTheDocument();
    expect(sent("export", "keys", "show")).toEqual([["export", "keys", "show", "k_0a1b2c3d4e"]]);
  });

  it("says the clients could not be read when export keys show fails", async () => {
    onShow = () => fail("INTERNAL", "the key store is locked");
    setup();
    fireEvent.click(await screen.findByRole("button", { name: /Clients of dashboard/ }));
    const box = within(await dialogOf("Clients of dashboard"));
    expect(await box.findByText("The clients could not be read")).toBeInTheDocument();
    expect(box.getByText(/the key store is locked/)).toBeInTheDocument();
  });

  it("the create form sends the form as argv, in the order of the command", async () => {
    setup();
    await createKey({ origins: "http://localhost:3000, http://127.0.0.1:5173", expires: "30 days", uncheck: ["Accounts", "Executions", "Paper trading"] });
    await keyDialog();
    expect(sent("export", "keys", "create")).toEqual([[
      "export", "keys", "create", "ingest", "--topic=orders", "--topic=runs",
      "--origin=http://localhost:3000", "--origin=http://127.0.0.1:5173", "--expires-days=30", `--base-url=${BASE}`,
    ]]);
  });

  it("sends nothing and says what to fix when the form has a problem", async () => {
    setup();
    await createKey({ name: "", origins: "not an origin" });
    const form = within(await dialogOf("Create an export key"));
    expect(form.getByText("Give the key a name.")).toBeInTheDocument();
    expect(sent("export", "keys", "create")).toEqual([]);
    fireEvent.change(form.getByLabelText("Name"), { target: { value: "dashboard" } });
    expect(form.getByText(/A key named dashboard is already active/)).toBeInTheDocument();
    expect(sent("export", "keys", "create")).toEqual([]);
    fireEvent.change(form.getByLabelText("Name"), { target: { value: "ingest" } });
    fireEvent.change(form.getByLabelText("Allowed web origins (optional)"), { target: { value: "" } });
    press("Create key", form);
    await waitFor(() => expect(sent("export", "keys", "create").length).toBe(1));
  });

  it("a double press on Create key creates one key", async () => {
    let release: (e: Envelope) => void = () => undefined;
    onCreate = () => new Promise<Envelope>((done) => { release = done; });
    setup();
    await createKey({ double: true });
    await waitFor(() => expect(sent("export", "keys", "create").length).toBe(1));
    fireEvent.click(within(await dialogOf("Create an export key")).getByRole("button", { name: "Create key" }));
    await act(async () => release(ok(created(), "vt.export.key.v1")));
    await keyDialog();
    expect(sent("export", "keys", "create").length).toBe(1);
  });

  it("in the desktop app leaves the address to the CLI's default server, and shows what it answered", async () => {
    desktop.on = true;
    onCreate = () => ok(created("http://127.0.0.1:8000"), "vt.export.key.v1");
    setup();
    await createKey();
    const box = within(await keyDialog());
    expect(sent("export", "keys", "create")[0]?.some((arg) => arg.startsWith("--base-url"))).toBe(false);
    expect(box.getByText("http://127.0.0.1:8000/api/v1/export/events")).toBeInTheDocument();
    expect(box.getByText("http://127.0.0.1:8000/api/v1/export/mcp")).toBeInTheDocument();
  });

  it("shows the key once in its dialog, with what it can read, and copies only on a press", async () => {
    const { router } = setup();
    await createKey();
    const box = within(await keyDialog());
    expect(box.getByText(/Shown once\./)).toBeInTheDocument();
    expect(box.getByLabelText("Export key")).toHaveTextContent(KEY);
    expect(box.getByText(EVENTS)).toBeInTheDocument();
    expect(box.getByText(MCP)).toBeInTheDocument();
    expect(box.getByText("k_3c4d5e6f7a")).toBeInTheDocument();
    // Nothing in the page keeps it but the dialog: not the address, the storages, the log or the stores.
    expect(keptAnywhere(router, false)).toEqual([]);
    expect(document.body.textContent).not.toContain(`${EVENTS}?key=`);
    expect(writes).not.toHaveBeenCalled();
    const copies: [string, string][] = [
      ["Copy Export key", KEY],
      ["Copy curl command with the key", `curl -N -H "Authorization: Bearer ${KEY}" ${EVENTS}`],
      ["Copy MCP client settings with the key", JSON.stringify({ url: MCP, headers: { Authorization: `Bearer ${KEY}` } }, null, 2)],
    ];
    for (const [label, text] of copies) {
      writes.mockClear();
      press(label, box);
      await waitFor(() => expect(writes.mock.calls).toEqual([[text]]));
    }
  });

  it("after Done the key is in no DOM, storage, log or address, and the list has the new key", async () => {
    const { router } = setup();
    // The list read after the create finds the new key (it holds its last four characters, never the key).
    await screen.findByText("dashboard");
    listed = [{ ...ROW, id: "k_3c4d5e6f7a", name: "ingest" }, ROW, OLD];
    await createKey();
    const box = within(await keyDialog());
    expect(keptAnywhere(router)).toEqual(["dom"]);
    press("Copy Export key", box);
    await waitFor(() => expect(box.getByRole("button", { name: "Copied Export key" })).toBeInTheDocument());
    press("Done", box);
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Export key ingest" })).toBeNull());
    expect(keptAnywhere(router)).toEqual([]);
    expect(await screen.findByRole("button", { name: /Clients of ingest/ })).toBeInTheDocument();
    expect(sent("export", "keys", "list").length).toBe(2);
  });

  it("warns before it closes a key that was not copied, and Close without copying drops it", async () => {
    const { router } = setup();
    await createKey();
    const box = within(await keyDialog());
    press("Done", box);
    expect(box.getByText("You have not copied the key")).toBeInTheDocument();
    press("Go back", box);
    expect(box.queryByText("You have not copied the key")).toBeNull();
    expect(box.getByLabelText("Export key")).toHaveTextContent(KEY);
    press("Done", box);
    press("Close without copying", box);
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Export key ingest" })).toBeNull());
    expect(keptAnywhere(router)).toEqual([]);
  });

  it("drops the key when the user leaves the page while it is shown", async () => {
    const { router } = setup();
    await createKey();
    await keyDialog();
    await act(() => router.navigate("/"));
    expect(await screen.findByText("home")).toBeInTheDocument();
    expect(keptAnywhere(router)).toEqual([]);
    await act(() => router.navigate("/connections?view=export"));
    await screen.findByText("dashboard");
    expect(keptAnywhere(router)).toEqual([]);
  });

  it("drops a create that answers after the user left", async () => {
    let release: (e: Envelope) => void = () => undefined;
    onCreate = () => new Promise<Envelope>((done) => { release = done; });
    const { router, view } = setup();
    await createKey();
    await waitFor(() => expect(sent("export", "keys", "create").length).toBe(1));
    await act(() => router.navigate("/"));
    await act(async () => release(ok(created(), "vt.export.key.v1")));
    expect(keptAnywhere(router)).toEqual([]);
    view.unmount();
    expect(keptAnywhere(router)).toEqual([]);
  });

  it("a failed create shows the error in the form and no key", async () => {
    onCreate = () => fail("CONFIG_ERROR", "an export key named 'dashboard' already exists");
    const { router } = setup();
    await createKey();
    const form = within(await dialogOf("Create an export key"));
    expect(await form.findByText("The key was not created")).toBeInTheDocument();
    expect(form.getByText(/already exists/)).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Export key ingest" })).toBeNull();
    expect(keptAnywhere(router, false)).toEqual([]);
  });

  it("a malformed create answer shows an error that holds no key", async () => {
    onCreate = () => ok({ ...created(), urls: null }, "vt.export.key.v1");
    const { router } = setup();
    await createKey();
    const form = within(await dialogOf("Create an export key"));
    expect(await form.findByText(/not in the expected shape/)).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Export key ingest" })).toBeNull();
    expect(keptAnywhere(router)).toEqual([]);
  });

  it("a transport failure shows an error and no key", async () => {
    onCreate = () => Promise.reject(new Error("the gateway failed (403)"));
    setup();
    await createKey();
    const form = within(await dialogOf("Create an export key"));
    expect(await form.findByText(/the gateway failed \(403\)/)).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Export key ingest" })).toBeNull();
  });

  it("revoke asks first, sends nothing when cancelled, and revokes that key when confirmed", async () => {
    setup();
    press(await screen.findByRole("button", { name: "Revoke dashboard" }) && "Revoke dashboard");
    let box = within(await dialogOf("Revoke dashboard?"));
    expect(sent("export", "keys", "revoke")).toEqual([]);
    press("Cancel", box);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(sent("export", "keys", "revoke")).toEqual([]);

    press("Revoke dashboard");
    box = within(await dialogOf("Revoke dashboard?"));
    listed = [{ ...ROW, state: "revoked" }, OLD];
    press("Revoke dashboard", box);
    await waitFor(() => expect(sent("export", "keys", "revoke")).toEqual([["export", "keys", "revoke", "k_0a1b2c3d4e"]]));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(sent("export", "keys", "list").length).toBe(2));
  });

  it("revoke all asks first and sends nothing when cancelled", async () => {
    setup();
    await screen.findByText("dashboard");
    press("Revoke all keys");
    const box = within(await dialogOf("Revoke all 1 active keys?"));
    press("Cancel", box);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(sent("export", "keys", "revoke")).toEqual([]);
    press("Revoke all keys");
    press("Revoke all keys", within(await dialogOf("Revoke all 1 active keys?")));
    await waitFor(() => expect(sent("export", "keys", "revoke")).toEqual([["export", "keys", "revoke", "--all"]]));
  });

  it("a failed revoke says the change was not made and claims no success", async () => {
    onRevoke = () => fail("CONFIG_ERROR", "export key 'k_0a1b2c3d4e' not found");
    setup();
    press(await screen.findByRole("button", { name: "Revoke dashboard" }) && "Revoke dashboard");
    press("Revoke dashboard", within(await dialogOf("Revoke dashboard?")));
    expect(await screen.findByText("The change was not made")).toBeInTheDocument();
    expect(screen.getByText(/not found/)).toBeInTheDocument();
  });

  it("a second read keeps the keys and says Updating, then shows the new answer", async () => {
    setup();
    expect(await screen.findByText("dashboard")).toBeInTheDocument();
    let release: () => void = () => undefined;
    hold = new Promise<void>((done) => { release = done; });
    vi.useFakeTimers({ toFake: ["setTimeout"] });
    press("Refresh");
    act(() => { vi.advanceTimersByTime(300); });
    expect(screen.getByText("dashboard")).toBeInTheDocument();
    expect(screen.getByText("Updating")).toBeInTheDocument();
    listed = [{ ...ROW, name: "renamed-feed" }, OLD];
    vi.useRealTimers();
    release();
    await flush();
    expect(screen.queryByText("Updating")).toBeNull();
    expect(await screen.findByText("renamed-feed")).toBeInTheDocument();
  });

  it("shows the error and Try again when the first read fails, and recovers", async () => {
    failList = true;
    setup();
    expect(await screen.findByText("Connections did not load")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("the key store is locked");
    failList = false;
    press("Try again");
    expect(await screen.findByText("dashboard")).toBeInTheDocument();
  });

  it("keeps the open tab in the address, and ?tab= opens it", async () => {
    const { router } = setup("en", "/connections?view=export&tab=activity");
    expect(await screen.findByRole("tab", { name: /Activity/ })).toHaveAttribute("aria-selected", "true");
    fireEvent.click(screen.getByRole("tab", { name: /Export keys/ }));
    await waitFor(() => expect(router.state.location.search).toBe("?view=export"));
    fireEvent.click(screen.getByRole("tab", { name: /Acting/ }));
    await waitFor(() => expect(router.state.location.search).toBe("?view=export&tab=acting"));
  });
});

// Every text of the screen has a Vietnamese entry unless it is a quant, trading or platform term or data.
const NAMED = ["aria-label", "title", "placeholder", "alt", "data-label"];
const PHRASES = [...TERMS].sort((a, b) => b.length - a.length).map((term) => new RegExp(`(?<![\\p{L}\\p{N}_-])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_-])`, "giu"));

function textsOf(root: ParentNode): string[] {
  const found = new Set<string>();
  const walker = document.createTreeWalker(root as Node, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = (node.textContent ?? "").replace(/\s+/g, " ").trim();
    if (text !== "" && !node.parentElement?.closest("[translate=no], script, style")) found.add(text);
  }
  for (const element of root.querySelectorAll<HTMLElement>("*")) {
    if (element.closest("[translate=no]")) continue;
    for (const name of NAMED) {
      const value = element.getAttribute(name)?.trim();
      if (value) found.add(value);
    }
  }
  return [...found];
}

// A key's last four characters, and its topics joined (each topic is translated before the join).
const DATA = /^(\u2026\w{4}|(Orders|Accounts|Executions|Paper trading|Runs)(, (Orders|Accounts|Executions|Paper trading|Runs))+|wxyz|scheme:\/\/host:port|[a-z]+:\/\/[\w.]+(\/path)?: .*|k_[0-9a-f]{10}|dashboard|ingest|old-feed|Ends in \w+|Export key ingest|Revoke dashboard|Clients of dashboard|[\d,.]+|\d+ of \d+.*|http:\/\/.*|mcp-client\/1|\/api\/v1\/.*|Copy Export key|Copied Export key)$/;
function missing(texts: readonly string[]): string[] {
  const exempt = (text: string) => {
    const rest = PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text);
    return !/\p{L}/u.test(rest) || text === "Tiếng Việt" || text in CATALOG || DATA.test(text);
  };
  return texts.filter((text) => !exempt(text) && translate(text, "vi") === text).sort();
}

const PROPOSAL: ProposalRow = {
  id: "p_5a6b7c8d9e", key_id: ROW.id, key_name: "dashboard", grant_id: "g_1", account: "fake:main", action: "order", symbol: "BTC", qty: "0.01", limit_price: "50000", tif: "GTC",
  order_value: "500", quote: "USDT", target: null, state: "SENT", created_at: "2026-11-30T08:00:00Z", expires_at: "2026-11-30T08:05:00Z", decided_at: "2026-11-30T08:01:00Z", decided_by: "terminal", outcome: null,
};
const REFUSED: ProposalRow = { ...PROPOSAL, id: "p_0f1e2d3c4b", state: "FAILED", outcome: { code: "REJECTED", message: "the balance is too small" } };
const CALL: ActingCall = { seq: 1, at: "2026-11-30T08:00:00Z", key_id: ROW.id, key_name: "dashboard", tool: "propose_order", proposal_id: PROPOSAL.id, result: "ok", peer: "127.0.0.1" };

describe("the tables of what the keys did", () => {
  it("counts the earlier proposals, lets a person choose the columns, and opens one with all its facts", async () => {
    proposals = [PROPOSAL, REFUSED];
    setup("en", "/connections?view=export&tab=acting");
    const table = await screen.findByRole("table", { name: "Earlier proposals" });
    expect(screen.getAllByText("2 proposals").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: /Columns/ })).toBeInTheDocument();
    fireEvent.click(within(table).getAllByRole("button", { name: `Open proposal ${REFUSED.id}` })[0]!);
    const dialog = await dialogOf(`Proposal ${REFUSED.id}`);
    expect(dialog).toHaveTextContent("the balance is too small");
    expect(missing(textsOf(document.body)).filter((text) => !ACTING_DATA.test(text))).toEqual([]);
    fireEvent.click(within(dialog).getAllByRole("button", { name: "Close" }).at(-1)!);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("draws the log as a table with its count below", async () => {
    calls = [CALL, { ...CALL, seq: 2, result: "GRANT_LIMIT" }];
    setup("en", "/connections?view=export&tab=activity");
    expect(await screen.findByText("2 rows")).toBeInTheDocument();
    expect(missing(textsOf(document.body)).filter((text) => !ACTING_DATA.test(text))).toEqual([]);
  });

  it("draws the clients of a key as a table with their count below", async () => {
    setup();
    fireEvent.click(await screen.findByRole("button", { name: /Clients of dashboard/ }));
    expect(await screen.findByText("1 row")).toBeInTheDocument();
  });
});

/** The PC's own data in the acting tabs: an account, an order, a tool, an error code and its words. */
const ACTING_DATA = /fake:main|p_[0-9a-f]{10}$|^propose_order$|^GRANT_LIMIT$|^REJECTED|the balance is too small/;

describe("words", () => {
  it("every text of the keys tab and its dialogs has a Vietnamese entry", async () => {
    setup();
    await screen.findByText("dashboard");
    const seenTexts = new Set(textsOf(document.body));
    const open = async (start: () => void, name: string | RegExp) => {
      start();
      const dialog = await dialogOf(name);
      for (const text of textsOf(dialog)) seenTexts.add(text);
      return dialog;
    };
    await open(() => press("Create export key"), "Create an export key");
    // Every problem the form can name.
    for (const origins of ["*", "null", "localhost", "ftp://x.example", "http://x.example/path", "http://x_y.example"]) {
      fireEvent.change(screen.getByLabelText("Allowed web origins (optional)"), { target: { value: origins } });
      press("Create key");
      for (const text of textsOf(document.body)) seenTexts.add(text);
    }
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "-x" } });
    press("Create key");
    for (const text of textsOf(document.body)) seenTexts.add(text);
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "dashboard" } });
    fireEvent.click(screen.getByRole("checkbox", { name: /^Orders/ }));
    for (const topic of ["Accounts", "Executions", "Paper trading", "Runs"]) fireEvent.click(screen.getByRole("checkbox", { name: new RegExp(`^${topic}`) }));
    press("Create key");
    for (const text of textsOf(document.body)) seenTexts.add(text);
    press("Cancel");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await open(() => press("Revoke dashboard"), "Revoke dashboard?");
    press("Cancel");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await open(() => press("Revoke all keys"), /^Revoke all/);
    press("Cancel");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await open(() => fireEvent.click(screen.getByRole("button", { name: /Clients of dashboard/ })), "Clients of dashboard");
    await screen.findByText("mcp-client/1");
    for (const text of textsOf(document.body)) seenTexts.add(text);
    fireEvent.click(within(screen.getByRole("dialog")).getAllByRole("button", { name: "Close" }).at(-1)!);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await createKey();
    for (const text of textsOf(await keyDialog())) seenTexts.add(text);
    press("Copy Export key");
    for (const text of textsOf(document.body)) seenTexts.add(text);
    press("Done", within(screen.getByRole("dialog")));
    const found = missing([...seenTexts]).filter((text) => !text.includes(KEY) && !text.includes("curl -N") && !text.includes('"Authorization"') && !text.includes("the key store"));
    expect(found).toEqual([]);
  });

  it("the page is in Vietnamese", async () => {
    setup("vi");
    expect(await screen.findByRole("button", { name: /Làm mới/ })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Đặt lệnh/ })).toBeInTheDocument();
  });
});
