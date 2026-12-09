import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { createMemoryRouter, MemoryRouter, RouterProvider, type RouteObject } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { liveAccounts, readSidebarBots } from "../src/api/shell";
import { keys as connectorKeys, type AccountView } from "../src/api/connectors";
import { setTransport, type Envelope, type Transport } from "../src/api/transport";
import { Layout } from "../src/components/Layout";
import { routeTableOf, hasScreen } from "../src/components/workspace/routeTable";
import { useAddressState } from "../src/components/workspace/useAddressState";
import { inEditor, isTyping, shortcutOf } from "../src/components/workspace/useShortcuts";
import { loadSession, WORKSPACE_KEY } from "../src/components/workspace/useWorkspace";
import { loadSidebar, SIDEBAR_KEY } from "../src/components/workspace/useSidebar";
import { I18nProvider } from "../src/lib/i18n";
import { areaRoutes } from "../src/routes";
import { FIXTURE_BOTS_LIST } from "./fixtures/bots";

// The workspace shell (Spec 16 sections 13.1, 14.2, 14.7 and 18.1): a sidebar of five sections taken from the routes'
// handles, a System menu, a top bar, and one address per view.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const transport: Transport = {
  async run(argv) {
    const [a, b, c] = argv;
    if (a === "version") return ok({ version: "0.3.0", engine: "x", python: "3" });
    if (a === "bots" && b === "list") return ok(FIXTURE_BOTS_LIST);
    if (a === "chat" && b === "sessions" && c === "list") return ok({ items: [] });
    if (a === "bots" && b === "schedules" && c === "list") return ok({ items: [] });
    return { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
  },
  stream() {
    return { cancel() {}, done: Promise.resolve(ok({})) };
  },
};

/** The app's routes with their handles and a plain page for each: the shell lists what the handles name. */
const pages: RouteObject[] = areaRoutes
  .filter((route) => route.path !== undefined)
  .map((route) => ({ path: route.path, handle: route.handle, element: <p>page {route.path}</p> }));
const withSystem: RouteObject[] = [...pages, ...["/settings", "/devices", "/connections", "/plugins", "/tutorial"].map((path) => ({ path, element: <p>page {path}</p> }))];

function renderShell(initial = "/", routes: RouteObject[] = withSystem) {
  const router = createMemoryRouter([{ element: <Layout />, children: routes }], { initialEntries: [initial] });
  const view = render(
    <I18nProvider>
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    </I18nProvider>,
  );
  return { router, ...view };
}

const nav = () => within(screen.getByRole("navigation", { name: "Main navigation" }));
const header = (name: string) => nav().getByRole("button", { name });
const SECTIONS = ["Home", "Research", "Live trading", "Bots", "Schedules"];

beforeEach(() => {
  localStorage.clear();
  setTransport(transport);
});
afterEach(() => setTransport(null));

describe("the sidebar's sections", () => {
  it("lists five sections taken from the route handles", () => {
    renderShell();
    const names = [...nav().getAllByRole("button"), ...nav().getAllByRole("link")]
      .map((element) => element.textContent?.trim() ?? "")
      .filter((text) => SECTIONS.includes(text));
    expect([...new Set(names)].sort()).toEqual([...SECTIONS].sort());
    expect(nav().getByRole("link", { name: "Home" })).toHaveAttribute("href", "/");
    expect(nav().getByRole("link", { name: "Schedules" })).toHaveAttribute("href", "/bots/schedules");
  });

  it("builds the table from the handles and nothing else", () => {
    const table = routeTableOf(areaRoutes);
    expect(table.views.map((view) => view.section).sort()).toEqual(expect.arrayContaining(["home", "research", "live", "bots", "schedules"]));
    expect(table.views.find((view) => view.view === "alphas")).toMatchObject({ section: "research", address: "/alphas" });
    expect(hasScreen(table, "/runs/abc")).toBe(true);
    expect(hasScreen(table, "/no/such/page")).toBe(false);
  });

  it("opens Bots by default and the others closed", () => {
    renderShell();
    expect(header("Bots")).toHaveAttribute("aria-expanded", "true");
    expect(header("Research")).toHaveAttribute("aria-expanded", "false");
    expect(header("Live trading")).toHaveAttribute("aria-expanded", "false");
    expect(nav().getByRole("link", { name: "All bots" })).toBeInTheDocument();
    expect(nav().queryByRole("link", { name: "Alphas" })).toBeNull();
  });

  it("only opens and closes on a press of a header: the address does not change", () => {
    const { router } = renderShell("/");
    fireEvent.click(header("Research"));
    expect(header("Research")).toHaveAttribute("aria-expanded", "true");
    expect(nav().getByRole("link", { name: "Alphas" })).toHaveAttribute("href", "/alphas");
    expect(router.state.location.pathname).toBe("/");
    fireEvent.click(header("Research"));
    expect(header("Research")).toHaveAttribute("aria-expanded", "false");
    expect(router.state.location.pathname).toBe("/");
  });

  it("opens a closed section when the address moves into it", async () => {
    renderShell("/alphas");
    await waitFor(() => expect(header("Research")).toHaveAttribute("aria-expanded", "true"));
    expect(nav().getByRole("link", { name: "Alphas" })).toHaveAttribute("aria-current", "page");
  });

  it("keeps what was opened and closed across a reload", () => {
    const first = renderShell();
    fireEvent.click(header("Research"));
    fireEvent.click(header("Bots"));
    expect(JSON.parse(localStorage.getItem(SIDEBAR_KEY) ?? "{}").sections).toEqual({ research: true, bots: false });
    first.unmount();
    renderShell();
    expect(header("Research")).toHaveAttribute("aria-expanded", "true");
    expect(header("Bots")).toHaveAttribute("aria-expanded", "false");
    expect(loadSidebar().sections).toEqual({ research: true, bots: false });
  });
});

describe("the bots of the sidebar", () => {
  it("loads them as rows of the tree", async () => {
    renderShell();
    expect(await nav().findByRole("link", { name: /Analyst/ })).toHaveAttribute("href", "/bots/analyst");
    expect(nav().getByRole("link", { name: /Father/ })).toBeInTheDocument();
    expect(nav().queryByRole("status", { name: /Loading bots/ })).toBeNull();
  });

  it("reads each bot with its chats and schedules in one tree", async () => {
    const rows = await readSidebarBots();
    expect(rows.map((row) => row.id)).toEqual(FIXTURE_BOTS_LIST.items.map((bot) => bot.id));
    expect(rows[0]).toMatchObject({ chats: [], schedules: [], busy: false });
  });

  it("says when the bots cannot be read, and the rest of the shell still draws", async () => {
    setTransport({ ...transport, run: async (argv) => (argv[0] === "bots" ? { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } } : transport.run(argv)) });
    renderShell();
    expect(await screen.findByText(/Could not read the bots|offline/i)).toBeInTheDocument();
    expect(nav().getByRole("link", { name: "Home" })).toBeInTheDocument();
  });
});

describe("the accounts of the top bar", () => {
  const account = (key: string, patch: Partial<AccountView> = {}) =>
    ({ key, connector: "fake", account: key, environment: "SANDBOX", halted: false, session: { present: true }, live_enabled: false, ...patch }) as AccountView;

  it("counts the accounts by status", () => {
    const found = liveAccounts([account("a"), account("b", { halted: true }), account("c", { session: { present: false } }), account("d", { environment: "LIVE", live_enabled: true })]);
    expect(found.accounts.map((row) => row.key)).toEqual(["a", "b", "c", "d"]);
    expect(found.live).toEqual({ live: 1, halted: 1, needs_auth: 1 });
  });

  it("shares the list the Connectors page reads: the cache entry holds the list, not the top bar's view of it", async () => {
    setTransport({
      ...transport,
      run: async (argv) => (argv[0] === "connectors" && argv[1] === "accounts" ? ok({ accounts: [account("fake:one")] }) : transport.run(argv)),
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const router = createMemoryRouter([{ element: <Layout />, children: withSystem }], { initialEntries: ["/"] });
    render(
      <I18nProvider>
        <QueryClientProvider client={client}>
          <RouterProvider router={router} />
        </QueryClientProvider>
      </I18nProvider>,
    );
    await waitFor(() => expect(client.getQueryData(connectorKeys.accounts())).toBeDefined());
    expect(client.getQueryData(connectorKeys.accounts())).toEqual([account("fake:one")]);
  });
});

describe("the System menu", () => {
  const open = () => {
    const trigger = screen.getByRole("button", { name: /^System/ });
    if (trigger.getAttribute("aria-expanded") !== "true") fireEvent.click(trigger);
  };

  it("lists the pages, the palette, the theme and the language", () => {
    renderShell();
    open();
    const items = screen.getAllByRole("menuitem").map((item) => item.textContent ?? "");
    for (const label of ["Settings", "Devices", "Connections", "Plugins", "Tutorial", "Command palette"]) {
      expect(items.some((text) => text.startsWith(label)), label).toBe(true);
    }
    expect(screen.getByRole("group", { name: "Theme" })).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Language" })).toBeInTheDocument();
  });

  it("has no Design review aid", () => {
    renderShell();
    open();
    expect(screen.queryByText("Design review aid")).toBeNull();
    expect(screen.queryByText("Slow answers")).toBeNull();
  });

  it("leaves out a page whose screen is not built", () => {
    renderShell("/", pages.filter((page) => page.path !== "/plugins"));
    open();
    expect(screen.queryByRole("menuitem", { name: /^Plugins/ })).toBeNull();
    expect(screen.getByRole("menuitem", { name: /^Command palette/ })).toBeInTheDocument();
  });

  it("changes the theme and keeps it", async () => {
    renderShell();
    open();
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: "Dark" }));
    expect(localStorage.getItem("vt-theme")).toBe("dark");
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
    open();
    await waitFor(() => expect(screen.getByRole("menuitemcheckbox", { name: "Dark" })).toHaveAttribute("aria-checked", "true"));
  });

  it("opens a page by its address", () => {
    const { router } = renderShell();
    open();
    fireEvent.click(screen.getByRole("menuitem", { name: /^Plugins/ }));
    expect(router.state.location.pathname).toBe("/plugins");
  });
});

describe("the top bar and one address per view", () => {
  it("has no status bar and no bottom panel, and no language switch", () => {
    renderShell();
    expect(screen.queryByRole("status", { name: /status bar/i })).toBeNull();
    expect(document.querySelector("footer")).toBeNull();
    expect(within(document.querySelector("header")!).queryByRole("group", { name: "Language" })).toBeNull();
  });

  it("opens each view at its own address, and back and forward follow", async () => {
    const { router } = renderShell("/");
    fireEvent.click(header("Research"));
    fireEvent.click(nav().getByRole("link", { name: "Alphas" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/alphas"));
    expect(await screen.findByText("page /alphas")).toBeInTheDocument();
    fireEvent.click(nav().getByRole("link", { name: "Runs" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/runs"));
    await act(async () => router.navigate(-1));
    expect(router.state.location.pathname).toBe("/alphas");
    await act(async () => router.navigate(1));
    expect(router.state.location.pathname).toBe("/runs");
  });

  it("copies the address of the view", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    renderShell("/alphas");
    fireEvent.click(screen.getByRole("button", { name: "Copy address" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(expect.stringContaining("/alphas")));
  });

  it("opens the jobs list on Ctrl+J", async () => {
    renderShell();
    fireEvent.keyDown(document.body, { code: "KeyJ", ctrlKey: true });
    expect(await screen.findByRole("dialog", { name: /jobs/i })).toBeInTheDocument();
  });
});

describe("the workspace session of this device", () => {
  const keep = (value: unknown) => localStorage.setItem(WORKSPACE_KEY, typeof value === "string" ? value : JSON.stringify(value));

  it("starts with nothing under Recent", () => {
    expect(loadSession()).toEqual({ version: 3, recent: [] });
  });

  it("restores a session of version 3", () => {
    keep({ version: 3, recent: ["screen:alphas", "screen:runs"] });
    expect(loadSession().recent).toEqual(["screen:alphas", "screen:runs"]);
  });

  it("reads a session of version 2 for its recent entries and writes it back as version 3", () => {
    keep({ version: 2, recent: ["screen:runs"], panes: [] });
    renderShell();
    expect(loadSession()).toEqual({ version: 3, recent: ["screen:runs"] });
    expect(JSON.parse(localStorage.getItem(WORKSPACE_KEY) ?? "{}").version).toBe(3);
  });

  it("reads a session of version 1 once and writes it back as version 3 without its tabs", () => {
    keep({ version: 1, panes: [{ tabs: [{ address: "/runs" }], active: 0 }], focused: 0 });
    renderShell();
    expect(JSON.parse(localStorage.getItem(WORKSPACE_KEY) ?? "{}")).toEqual({ version: 3, recent: [] });
  });

  it.each([["not json{"], [JSON.stringify([1, 2])], [JSON.stringify({ version: 9, recent: 5 })], [JSON.stringify(null)]])(
    "opens Home with no error on a broken value %s",
    (value) => {
      keep(value);
      expect(() => renderShell("/")).not.toThrow();
      expect(loadSession()).toEqual({ version: 3, recent: [] });
      expect(nav().getByRole("link", { name: "Home" })).toHaveAttribute("aria-current", "page");
    },
  );

  it("works when the browser blocks storage", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    expect(() => renderShell()).not.toThrow();
    vi.restoreAllMocks();
  });
});

describe("a view's state in its address", () => {
  const wrapper = (initial: string) => ({ children }: { children: React.ReactNode }) => <MemoryRouter initialEntries={[initial]}>{children}</MemoryRouter>;
  const DEFAULTS = { q: "", page: 1, open: false, tags: [] as string[] };

  it("reads each key with the type of its default, and the default when the key is missing or wrong", () => {
    const { result } = renderHook(() => useAddressState(DEFAULTS), { wrapper: wrapper("/x?q=abc&page=3&open=1&tags=a,b") });
    expect(result.current[0]).toEqual({ q: "abc", page: 3, open: true, tags: ["a", "b"] });
    const bad = renderHook(() => useAddressState(DEFAULTS), { wrapper: wrapper("/x?page=zz") });
    expect(bad.result.current[0]).toEqual(DEFAULTS);
  });

  it("leaves a default out of the address, keeps keys it does not name, and can replace the entry", () => {
    const { result } = renderHook(() => ({ state: useAddressState(DEFAULTS), params: new URLSearchParams(window.location.search) }), { wrapper: wrapper("/x?other=1") });
    act(() => result.current.state[1]({ page: 2, q: "x" }));
    expect(result.current.state[0]).toMatchObject({ page: 2, q: "x" });
    act(() => result.current.state[1]({ page: 1 }, { replace: true }));
    expect(result.current.state[0].page).toBe(1);
    act(() => result.current.state[1]((now) => ({ q: `${now.q}y` })));
    expect(result.current.state[0].q).toBe("xy");
  });
});

describe("the shortcuts", () => {
  const key = (code: string, extra: Partial<KeyboardEvent> = {}) => shortcutOf({ code, ctrlKey: true, metaKey: false, shiftKey: false, altKey: false, ...extra });

  it("maps Ctrl or Cmd with K, J, B and Shift+D, on the key's code", () => {
    expect([key("KeyK"), key("KeyJ"), key("KeyB"), key("KeyD", { shiftKey: true })]).toEqual(["palette", "jobs", "sidebar", "dock"]);
    expect(shortcutOf({ code: "KeyK", ctrlKey: false, metaKey: true, shiftKey: false, altKey: false })).toBe("palette");
  });

  it("ignores a key without Ctrl or Cmd, with Alt, or another key", () => {
    expect(shortcutOf({ code: "KeyK", ctrlKey: false, metaKey: false, shiftKey: false, altKey: false })).toBeNull();
    expect(key("KeyK", { altKey: true })).toBeNull();
    expect(key("KeyX")).toBeNull();
    expect(key("KeyK", { shiftKey: true })).toBeNull();
  });

  it("knows a field and the code editor", () => {
    const input = document.createElement("input");
    const editor = document.createElement("div");
    editor.className = "monaco-editor";
    const inner = document.createElement("textarea");
    editor.append(inner);
    expect(isTyping(input)).toBe(true);
    expect(isTyping(document.createElement("div"))).toBe(false);
    expect(inEditor(inner)).toBe(true);
    expect(inEditor(input)).toBe(false);
  });
});
