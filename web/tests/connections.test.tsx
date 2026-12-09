import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createArgv, parseCreated, parseOrigins } from "../src/api/exportKeys";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { Layout } from "../src/components/Layout";
import { I18nProvider, LOCALE_KEY } from "../src/lib/i18n";
import { en } from "../src/locales/en";
import { vi as viMessages } from "../src/locales/vi";
import { Connections } from "../src/pages/Connections";

const desktop = vi.hoisted(() => ({ on: false }));
vi.mock("../src/api/desktop", () => ({ isDesktop: () => desktop.on }));

// A made-up key in the real format (Spec 38 section 2.1); it never existed on any server.
const KEY = `vtk_${"fake".repeat(9)}abcwxyz`;
const BASE = window.location.origin;
const EVENTS = `${BASE}/api/v1/export/events`;
const MCP = `${BASE}/api/v1/export/mcp`;

const created = (base = BASE, withKeyUrl = true) => ({
  id: "k_0a1b2c3d4e",
  name: "dashboard",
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
  expires_at: "2026-12-30T08:00:00Z",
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
let listed = [ROW, OLD];

function answer(argv: string[]): Envelope | Promise<Envelope> {
  const path = argv.slice(0, 3).join(" ");
  if (path === "export keys list") return ok({ keys: listed });
  if (path === "export keys create") return onCreate();
  if (path === "export keys show") return ok({ ...ROW, uses: [{ ip: "10.0.0.5", origin: "", user_agent: "mcp-client/1", route: "/api/v1/export/mcp", first_seen: "2026-11-30T08:30:00Z", last_seen: "2026-11-30T09:00:00Z", count: 3 }] }, "vt.export.key.v1");
  if (path === "export keys revoke") return ok({ revoked: 1, ids: [ROW.id] }, "vt.export.revoke.v1");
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

function setup(locale: "en" | "vi" = "en", staleTime = 0) {
  localStorage.setItem(LOCALE_KEY, locale);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime } } });
  const router = createMemoryRouter(
    [{ element: <Layout />, children: [{ path: "/connections", element: <Connections /> }, { path: "/", element: <p>home</p> }] }],
    { initialEntries: ["/connections"] },
  );
  const view = render(
    <I18nProvider>
      <QueryClientProvider client={qc}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    </I18nProvider>,
  );
  return { qc, router, view };
}

const writes = vi.fn(async (_text: string) => undefined);
const console$ = { log: vi.fn(), info: vi.fn(), warn: vi.fn(), error: vi.fn(), debug: vi.fn() };
const idbOpen = vi.fn();

/** Every place outside the panel where a library or the page could keep the key. */
function keptAnywhere(qc: QueryClient, router: ReturnType<typeof createMemoryRouter>): string[] {
  const places: Record<string, string> = {
    dom: document.documentElement.outerHTML,
    title: document.title,
    localStorage: JSON.stringify({ ...localStorage }),
    sessionStorage: JSON.stringify({ ...sessionStorage }),
    queryCache: JSON.stringify(qc.getQueryCache().getAll().map((q) => [q.queryKey, q.state])),
    mutationCache: JSON.stringify(qc.getMutationCache().getAll().map((m) => m.state)),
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
  listed = [ROW, OLD];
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
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

async function createKey(fill: { name?: string; origins?: string; days?: string; uncheck?: string[] } = {}) {
  const form = within(await screen.findByRole("form", { name: "New key" }));
  fireEvent.change(form.getByLabelText("Name"), { target: { value: fill.name ?? "dashboard" } });
  for (const topic of fill.uncheck ?? []) fireEvent.click(form.getByRole("checkbox", { name: topic }));
  if (fill.origins !== undefined) fireEvent.change(form.getByLabelText("Web origins"), { target: { value: fill.origins } });
  if (fill.days !== undefined) fireEvent.change(form.getByLabelText("Expires after (days)"), { target: { value: fill.days } });
  fireEvent.click(form.getByRole("button", { name: "Create key" }));
}

const panel = () => screen.findByRole("region", { name: "New key, shown once" });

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
  it("is in the menu and lists the keys with their usage", async () => {
    const { router } = setup();
    // The page is an entry of the System menu at the bottom of the sidebar (Spec 16 section 13.1).
    fireEvent.click(screen.getByRole("button", { name: /^System/ }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Connections" }));
    expect(router.state.location.pathname).toBe("/connections");
    const table = within(await screen.findByRole("table", { name: "Keys" }));
    const row = within((await table.findByText("dashboard")).closest("tr")!);
    for (const cell of ["vtk_…wxyz", "orders, runs", "http://localhost:3000", "active", "127.0.0.1", "7"]) expect(row.getAllByText(cell).length).toBeGreaterThan(0);
    expect(within(table.getByText("old-feed").closest("tr")!).getByText("revoked")).toBeInTheDocument();
    expect(within(table.getByText("old-feed").closest("tr")!).queryByRole("button", { name: /Revoke/ })).toBeNull();
    expect(sent("export", "keys", "list")).toEqual([["export", "keys", "list"]]);
  });

  it("opens a row to show its clients", async () => {
    setup();
    fireEvent.click(await screen.findByRole("button", { name: "Clients of dashboard" }));
    expect(await screen.findByText("mcp-client/1")).toBeInTheDocument();
    expect(sent("export", "keys", "show")).toEqual([["export", "keys", "show", "k_0a1b2c3d4e"]]);
  });

  it("shows the addresses built from this page's origin, without the desktop note", async () => {
    setup();
    const box = within(await screen.findByRole("region", { name: "Addresses" }));
    expect(box.getByText(EVENTS)).toBeInTheDocument();
    expect(box.getByText(MCP)).toBeInTheDocument();
    expect(screen.queryByText(/start the server with/i)).toBeNull();
    fireEvent.click(box.getByRole("button", { name: "Copy SSE URL" }));
    fireEvent.click(box.getByRole("button", { name: "Copy MCP URL" }));
    await waitFor(() => expect(writes.mock.calls).toEqual([[EVENTS], [MCP]]));
  });

  it("in the desktop app points every address at vth serve and says to start it", async () => {
    desktop.on = true;
    onCreate = () => ok(created("http://127.0.0.1:8000"), "vt.export.key.v1");
    setup();
    const box = within(await screen.findByRole("region", { name: "Addresses" }));
    expect(box.getByText("http://127.0.0.1:8000/api/v1/export/events")).toBeInTheDocument();
    expect(box.getByText("http://127.0.0.1:8000/api/v1/export/mcp")).toBeInTheDocument();
    expect(box.getByText(/start the server with/i)).toBeInTheDocument();
    await createKey();
    await panel();
    expect(sent("export", "keys", "create")[0]).toContain("--base-url=http://127.0.0.1:8000");
  });

  it("create sends the form as argv and shows the key once, masked until Reveal", async () => {
    const { qc, router } = setup();
    await createKey({ origins: "http://localhost:3000\nhttp://127.0.0.1:5173\n", days: "30", uncheck: ["accounts", "executions", "paper"] });
    const box = within(await panel());
    expect(sent("export", "keys", "create")).toEqual([[
      "export", "keys", "create", "dashboard", "--topic=orders", "--topic=runs",
      "--origin=http://localhost:3000", "--origin=http://127.0.0.1:5173", "--expires-days=30", `--base-url=${BASE}`,
    ]]);
    expect(box.getByText("Shown once. The app keeps only its hash.")).toBeInTheDocument();
    expect(box.getByText(/for EventSource; do not open it in a tab/i)).toBeInTheDocument();
    expect(box.getAllByText(/vtk_…wxyz/).length).toBeGreaterThan(1);
    expect(keptAnywhere(qc, router)).toEqual([]);
    expect(writes).not.toHaveBeenCalled();

    fireEvent.click(box.getByRole("button", { name: "Reveal" }));
    expect(document.body.textContent).toContain(`${EVENTS}?key=${KEY}`);
    expect(document.body.textContent).toContain(`curl -N -H "Authorization: Bearer ${KEY}" ${EVENTS}`);
    fireEvent.click(box.getByRole("button", { name: "Hide" }));
    expect(document.body.innerHTML).not.toContain(KEY);
    expect(writes).not.toHaveBeenCalled();
  });

  it("copies each text only when its button is pressed", async () => {
    setup();
    await createKey();
    const box = within(await panel());
    const copies: [string, string][] = [
      ["Copy SSE URL with the key", `${EVENTS}?key=${KEY}`],
      ["Copy SSE URL", EVENTS],
      ["Copy header line", `Authorization: Bearer ${KEY}`],
      ["Copy curl line", `curl -N -H "Authorization: Bearer ${KEY}" ${EVENTS}`],
      ["Copy MCP client config", JSON.stringify({ url: MCP, headers: { Authorization: `Bearer ${KEY}` } }, null, 2)],
    ];
    for (const [label, text] of copies) {
      writes.mockClear();
      fireEvent.click(box.getByRole("button", { name: label }));
      await waitFor(() => expect(writes.mock.calls).toEqual([[text]]));
    }
  });

  it("offers no URL with the key when the answer has none", async () => {
    onCreate = () => ok(created(BASE, false), "vt.export.key.v1");
    setup();
    await createKey();
    const box = within(await panel());
    expect(box.queryByRole("button", { name: "Copy SSE URL with the key" })).toBeNull();
    expect(box.getByRole("button", { name: "Copy curl line" })).toBeInTheDocument();
  });

  it("after the panel closes the key is in no DOM, storage, cache, log or address", async () => {
    const { qc, router } = setup();
    await createKey();
    const box = within(await panel());
    fireEvent.click(box.getByRole("button", { name: "Reveal" }));
    expect(keptAnywhere(qc, router)).toEqual(["dom"]);
    fireEvent.click(box.getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("region", { name: "New key, shown once" })).toBeNull();
    await waitFor(() => expect(sent("export", "keys", "list").length).toBe(2));
    expect(keptAnywhere(qc, router)).toEqual([]);
  });

  it("drops the key when the user leaves the page while it is shown", async () => {
    const { qc, router } = setup();
    await createKey();
    fireEvent.click(within(await panel()).getByRole("button", { name: "Reveal" }));
    await act(() => router.navigate("/"));
    expect(await screen.findByText("home")).toBeInTheDocument();
    expect(keptAnywhere(qc, router)).toEqual([]);
  });

  it("starts every new key masked, with no state of the panel it replaces", async () => {
    const KEY2 = `vtk_${"made".repeat(9)}upqrst9`;
    setup();
    await createKey();
    const first = within(await panel());
    fireEvent.click(first.getByRole("button", { name: "Reveal" }));
    fireEvent.click(first.getByRole("button", { name: "Copy curl line" }));
    await waitFor(() => expect(first.getByText("Copied")).toBeInTheDocument());
    const second = created();
    onCreate = () => ok({ ...JSON.parse(JSON.stringify(second).split(KEY).join(KEY2)), id: "k_1111111111", name: "second", hint: "rst9" }, "vt.export.key.v1");
    await createKey({ name: "second" });
    await waitFor(() => expect(screen.getByText("Key second")).toBeInTheDocument());
    const box = within(await panel());
    expect(box.getByRole("button", { name: "Reveal" })).toBeInTheDocument();
    expect(box.queryByRole("button", { name: "Hide" })).toBeNull();
    expect(box.queryByText("Copied")).toBeNull();
    expect(document.body.innerHTML).not.toContain(KEY2);
    expect(document.body.innerHTML).not.toContain(KEY);
    expect(box.getAllByText(/vtk_…rst9/).length).toBeGreaterThan(1);
  });

  it("lists a key whose create answered after the user left, so it can be revoked", async () => {
    let release: (e: Envelope) => void = () => {};
    onCreate = () => new Promise<Envelope>((resolve) => { release = resolve; });
    const { router } = setup("en", 5000);
    await createKey({ name: "late-key" });
    await waitFor(() => expect(sent("export", "keys", "create").length).toBe(1));
    await act(() => router.navigate("/"));
    listed = [{ ...ROW, id: "k_2222222222", name: "late-key" }, ROW, OLD];
    await act(async () => release(ok(created(), "vt.export.key.v1")));
    await act(() => router.navigate("/connections"));
    expect(await screen.findByRole("button", { name: "Revoke late-key" })).toBeInTheDocument();
    expect(document.body.innerHTML).not.toContain(KEY);
  });

  it("drops a create that answers after the user left", async () => {
    let release: (e: Envelope) => void = () => {};
    onCreate = () => new Promise<Envelope>((resolve) => { release = resolve; });
    const { qc, router, view } = setup();
    await createKey();
    await waitFor(() => expect(sent("export", "keys", "create").length).toBe(1));
    await act(() => router.navigate("/"));
    await act(async () => release(ok(created(), "vt.export.key.v1")));
    expect(keptAnywhere(qc, router)).toEqual([]);
    view.unmount();
    expect(keptAnywhere(qc, router)).toEqual([]);
  });

  it("a failed create shows the error and no key panel", async () => {
    onCreate = () => fail("CONFIG_ERROR", "an export key named 'dashboard' already exists");
    const { qc, router } = setup();
    await createKey();
    expect(await screen.findByText(/already exists/)).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "New key, shown once" })).toBeNull();
    expect(screen.queryByText("Shown once. The app keeps only its hash.")).toBeNull();
    expect(keptAnywhere(qc, router)).toEqual([]);
  });

  it("a malformed create answer shows an error that holds no key", async () => {
    onCreate = () => ok({ ...created(), urls: null }, "vt.export.key.v1");
    const { qc, router } = setup();
    await createKey();
    expect(await screen.findByText(/not in the expected shape/)).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "New key, shown once" })).toBeNull();
    expect(keptAnywhere(qc, router)).toEqual([]);
  });

  it("a transport failure shows an error and no key panel", async () => {
    onCreate = () => Promise.reject(new Error("the gateway failed (403)"));
    setup();
    await createKey();
    expect(await screen.findByText("the gateway failed (403)")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "New key, shown once" })).toBeNull();
  });

  it("revoke asks first and sends nothing when cancelled", async () => {
    const ask = vi.spyOn(window, "confirm").mockReturnValue(false);
    setup();
    const row = within((await screen.findByText("dashboard")).closest("tr")!);
    fireEvent.click(row.getByRole("button", { name: "Revoke dashboard" }));
    expect(ask).toHaveBeenCalledWith(expect.stringContaining("dashboard"));
    expect(sent("export", "keys", "revoke")).toEqual([]);

    ask.mockReturnValue(true);
    fireEvent.click(row.getByRole("button", { name: "Revoke dashboard" }));
    await waitFor(() => expect(sent("export", "keys", "revoke")).toEqual([["export", "keys", "revoke", "k_0a1b2c3d4e"]]));
    expect(await screen.findByText(/Revoked 1 key/)).toBeInTheDocument();
  });

  it("revoke all asks first and sends nothing when cancelled", async () => {
    const ask = vi.spyOn(window, "confirm").mockReturnValue(false);
    setup();
    await screen.findByText("dashboard");
    fireEvent.click(screen.getByRole("button", { name: "Revoke all" }));
    expect(ask).toHaveBeenCalledTimes(1);
    expect(sent("export", "keys", "revoke")).toEqual([]);

    ask.mockReturnValue(true);
    fireEvent.click(screen.getByRole("button", { name: "Revoke all" }));
    await waitFor(() => expect(sent("export", "keys", "revoke")).toEqual([["export", "keys", "revoke", "--all"]]));
  });

  it("a failed revoke shows the error and claims no success", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const base = transport.run;
    setTransport({ ...transport, run: async (argv) => (argv[2] === "revoke" ? (seen.push(argv), fail("CONFIG_ERROR", "export key 'k_0a1b2c3d4e' not found")) : base(argv)) });
    setup();
    fireEvent.click(await screen.findByRole("button", { name: "Revoke dashboard" }));
    expect(await screen.findByText(/not found/)).toBeInTheDocument();
    expect(screen.queryByText(/Revoked/)).toBeNull();
  });

  it("speaks Vietnamese and has every key in both languages", async () => {
    setup("vi");
    expect(await screen.findByRole("heading", { level: 1, name: viMessages["connections.title"] })).toBeInTheDocument();
    const own = (o: object) => Object.keys(o).filter((k) => k.startsWith("connections.") || k === "nav.connections").sort();
    expect(own(viMessages)).toEqual(own(en));
    expect(own(en).length).toBeGreaterThan(20);
  });
});
