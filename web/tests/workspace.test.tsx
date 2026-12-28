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
import { Screen } from "../src/design/primitives";
import { I18nProvider } from "../src/lib/i18n";
import { areaRoutes } from "../src/routes";
import { FIXTURE_BOTS_LIST } from "./fixtures/bots";
import { tradingText } from "../src/screens/workspace/topbar";
import { translate } from "../src/i18n/translate";

// The workspace shell (Spec 16 sections 13.1, 14.2, 14.7 and 18.1, as UX-08c and UX11 changed it): a left bar of five entries
// whose views, taken from the routes' handles, are the tabs of the pages; a System menu, a top bar, and one address per view.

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

/** The app's routes with their handles and a plain page for each: the shell lists what the handles name, and the
 * page (a `Screen`) draws the tabs of its section under its title. */
const pages: RouteObject[] = areaRoutes
  .filter((route) => route.path !== undefined)
  .map((route) => ({
    path: route.path,
    handle: route.handle,
    element: (
      <Screen title={`Title of ${route.path}`} subtitle="the meta line" aside={<button type="button">Act</button>}>
        <p>page {route.path}</p>
      </Screen>
    ),
  }));
const withSystem: RouteObject[] = [...pages, ...["/settings", "/devices", "/plugins", "/tutorial"].map((path) => ({ path, element: <p>page {path}</p> }))];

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
const tabs = (section: string) => within(screen.getByRole("navigation", { name: `${section} views` }));
const ENTRIES = ["Home", "Research", "Live", "Schedules", "Agents"];

beforeEach(() => {
  localStorage.clear();
  setTransport(transport);
});
afterEach(() => setTransport(null));

describe("the left bar", () => {
  it("has Home, Research, Live and Schedules as links and Agents over its list, from the route handles", () => {
    renderShell();
    expect(nav().getByRole("link", { name: "Home" })).toHaveAttribute("href", "/");
    expect(nav().getByRole("link", { name: "Research" })).toHaveAttribute("href", "/research/summary");
    expect(nav().getByRole("link", { name: "Live" })).toHaveAttribute("href", "/live");
    expect(nav().getByRole("link", { name: "Schedules" })).toHaveAttribute("href", "/schedules");
    expect(header("Collapse Agents")).toHaveAttribute("aria-expanded", "true");
    expect(nav().getByRole("link", { name: "Agents" })).toHaveAttribute("href", "/agents");
    const words = [...nav().getAllByRole("button"), ...nav().getAllByRole("link")].map((element) => element.textContent?.trim() ?? "");
    expect(ENTRIES.filter((entry) => words.includes(entry))).toEqual(ENTRIES);
    // The views are tabs of the pages, not rows of the left bar.
    for (const view of ["Alphas", "Runs", "Accounts", "Live trading", "Bots"]) {
      expect(nav().queryByRole("link", { name: view }), view).toBeNull();
    }
  });

  it("builds the table from the handles and nothing else", () => {
    const table = routeTableOf(areaRoutes);
    expect([...new Set(table.views.map((view) => view.section))].sort()).toEqual(["agents", "home", "live", "research", "schedules"]);
    expect(table.views.find((view) => view.view === "alphas")).toMatchObject({ section: "research", address: "/research/alphas" });
    expect(hasScreen(table, "/research/runs/abc")).toBe(true);
    expect(hasScreen(table, "/no/such/page")).toBe(false);
  });

  it("marks the entry of the open address's section", () => {
    renderShell("/research/alphas");
    expect(nav().getByRole("link", { name: "Research" })).toHaveAttribute("aria-current", "true");
    expect(nav().getByRole("link", { name: "Home" })).not.toHaveAttribute("aria-current");
  });

  it("opens and closes Agents on a press of its chevron, the address unchanged, and keeps it across a reload", () => {
    const first = renderShell("/");
    fireEvent.click(header("Collapse Agents"));
    expect(header("Expand Agents")).toHaveAttribute("aria-expanded", "false");
    expect(first.router.state.location.pathname).toBe("/");
    expect(JSON.parse(localStorage.getItem(SIDEBAR_KEY) ?? "{}").sections).toEqual({ agents: false });
    first.unmount();
    renderShell();
    expect(header("Expand Agents")).toHaveAttribute("aria-expanded", "false");
    expect(loadSidebar().sections).toEqual({ agents: false });
  });

  it("opens a closed Agents when the address moves into it", async () => {
    localStorage.setItem(SIDEBAR_KEY, JSON.stringify({ sections: { agents: false } }));
    const { router } = renderShell("/");
    expect(header("Expand Agents")).toHaveAttribute("aria-expanded", "false");
    await act(async () => router.navigate("/agents/analyst"));
    await waitFor(() => expect(header("Collapse Agents")).toHaveAttribute("aria-expanded", "true"));
  });
});

describe("the tabs of a section", () => {
  it("are drawn by the page under its title, its meta line and its actions", () => {
    renderShell("/research/runs");
    const title = screen.getByRole("heading", { level: 1, name: "Title of /research/runs" });
    const row = screen.getByRole("navigation", { name: "Research views" });
    const meta = screen.getByText("the meta line");
    const act = screen.getByRole("button", { name: "Act" });
    // In the order of the document: the title, the meta line, the actions, then the tabs, all in the page.
    for (const [before, after] of [[title, meta], [meta, act], [act, row]] as const) {
      expect(before.compareDocumentPosition(after) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    }
    expect(title.closest("main")?.contains(row)).toBe(true);
  });

  it("are drawn over the page of each view of Research, Live and Schedules, the open one marked", () => {
    renderShell("/research/runs");
    expect(tabs("Research").getAllByRole("link").map((link) => link.textContent)).toEqual(["Summary", "Alphas", "Runs", "Optimize", "Strategies", "Datasets", "Profiles"]);
    expect(tabs("Research").getByRole("link", { name: "Runs" })).toHaveAttribute("aria-current", "page");
  });

  it("mark the list of a detail, and are not drawn on Home or Settings", () => {
    const live = renderShell("/live/accounts?account=binance:main");
    expect(tabs("Live").getAllByRole("link").map((link) => link.textContent)).toEqual(["Summary", "Accounts", "Connectors", "Orders", "Positions", "Logs", "Alerts"]);
    expect(tabs("Live").getByRole("link", { name: "Accounts" })).toHaveAttribute("aria-current", "page");
    live.unmount();
    const first = renderShell("/research/runs/r_1");
    expect(tabs("Research").getByRole("link", { name: "Runs" })).toHaveAttribute("aria-current", "true");
    first.unmount();
    const home = renderShell("/");
    expect(screen.queryByRole("navigation", { name: /views$/ })).toBeNull();
    home.unmount();
    renderShell("/settings");
    expect(screen.queryByRole("navigation", { name: /views$/ })).toBeNull();
  });

  it("list Schedules and Runs for the schedules, and none for Agents, whose one view needs no row, or on Chat", () => {
    const first = renderShell("/schedules/runs");
    expect(tabs("Schedules").getAllByRole("link").map((link) => link.textContent)).toEqual(["Schedules", "Runs"]);
    expect(tabs("Schedules").getByRole("link", { name: "Runs" })).toHaveAttribute("aria-current", "page");
    expect(nav().getByRole("link", { name: "Schedules" })).toHaveAttribute("aria-current", "true");
    first.unmount();
    const agents = renderShell("/agents");
    expect(screen.queryByRole("navigation", { name: /views$/ })).toBeNull();
    agents.unmount();
    renderShell("/chat");
    expect(screen.queryByRole("navigation", { name: /views$/ })).toBeNull();
  });
});

describe("the period of Research in the tabs", () => {
  it("keeps ?period= on the tabs of the views that have it, not on Datasets or Profiles", () => {
    renderShell("/research/runs?period=30d");
    const href = (name: string) => tabs("Research").getByRole("link", { name }).getAttribute("href");
    for (const name of ["Summary", "Alphas", "Runs", "Optimize", "Strategies"]) {
      expect(href(name), name).toContain("period=30d");
    }
    expect(href("Datasets")).toBe("/research/datasets");
    expect(href("Profiles")).toBe("/research/profiles");
  });

  it("draws the period picker at the end of the actions of Summary, Alphas, Runs and Strategies only", () => {
    for (const [address, shown] of [
      ["/research/summary", true],
      ["/research/runs", true],
      ["/research/optimize", false],
      ["/research/strategies", true],
      ["/research/alphas", true],
      ["/research/datasets", false],
      ["/research/runs/r_1", false],
      ["/live/accounts", false],
    ] as const) {
      const view = renderShell(address);
      const picker = screen.queryByRole("button", { name: /change the period/ });
      expect(Boolean(picker), address).toBe(shown);
      if (picker) {
        expect(screen.getByRole("button", { name: "Act" }).compareDocumentPosition(picker) & Node.DOCUMENT_POSITION_FOLLOWING, address).toBeTruthy();
      }
      view.unmount();
    }
  });
});

describe("the bots of the sidebar", () => {
  it("loads them as rows of the tree", async () => {
    renderShell();
    expect(await nav().findByRole("link", { name: /Analyst/ })).toHaveAttribute("href", "/agents/analyst");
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
    // The Agent Dock reads the bots too and says the same: the left bar's own notice is the one asked for.
    const side = within(await screen.findByRole("navigation", { name: "Main navigation" }));
    expect(await side.findByText(/Could not read the bots|offline/i)).toBeInTheDocument();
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
    for (const label of ["Settings", "Devices", "Plugin manager", "Tutorial", "Command palette"]) {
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
    expect(screen.queryByRole("menuitem", { name: /^Plugin manager/ })).toBeNull();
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
    fireEvent.click(screen.getByRole("menuitem", { name: /^Plugin manager/ }));
    expect(router.state.location.pathname).toBe("/plugins");
  });
});

describe("the top bar and one address per view", () => {
  it("names the dock the Agent Dock", () => {
    renderShell("/research/runs");
    expect(screen.getByRole("button", { name: "Agent Dock" })).toHaveAttribute("aria-pressed");
    expect(screen.queryByRole("button", { name: /Bot Dock/ })).toBeNull();
  });

  it("draws Halt at the default size beside the one account that trades live", async () => {
    const live = { key: "binance:main", connector: "binance", account: "main", environment: "LIVE", halted: false, session: { present: true }, live_enabled: true };
    setTransport({ ...transport, run: async (argv) => (argv[0] === "connectors" && argv[1] === "accounts" ? ok({ accounts: [live] }) : transport.run(argv)) });
    renderShell();
    const halt = await screen.findByRole("button", { name: /^Halt/ });
    expect(halt).toHaveAttribute("data-size", "md");
  });

  it("never calls a sandbox account live: it says what trades, and with which money", () => {
    const row = (key: string, environment: "LIVE" | "SANDBOX") => ({ key, environment, status: "live" as const });
    expect(tradingText([row("binance:main", "LIVE")])).toBe("binance:main live");
    expect(tradingText([row("dnse-sandbox:demo", "SANDBOX")])).toBe("dnse-sandbox:demo trading, sandbox");
    expect(tradingText([row("a:x", "LIVE"), row("b:y", "LIVE")])).toBe("2 live");
    expect(tradingText([row("a:x", "LIVE"), row("b:y", "SANDBOX")])).toBe("2 trading");
    expect(translate("dnse-sandbox:demo trading, sandbox", "vi")).toBe("dnse-sandbox:demo đang giao dịch, sandbox");
  });

  it("has no status bar and no bottom panel, and no language switch", () => {
    renderShell();
    expect(screen.queryByRole("status", { name: /status bar/i })).toBeNull();
    expect(document.querySelector("footer")).toBeNull();
    expect(within(document.querySelector("header")!).queryByRole("group", { name: "Language" })).toBeNull();
  });

  it("opens each view at its own address, and back and forward follow", async () => {
    const { router } = renderShell("/");
    fireEvent.click(nav().getByRole("link", { name: "Research" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/research/summary"));
    fireEvent.click(tabs("Research").getByRole("link", { name: "Alphas" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/research/alphas"));
    expect(await screen.findByText("page /research/alphas")).toBeInTheDocument();
    fireEvent.click(tabs("Research").getByRole("link", { name: "Runs" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/research/runs"));
    await act(async () => router.navigate(-1));
    expect(router.state.location.pathname).toBe("/research/alphas");
    await act(async () => router.navigate(1));
    expect(router.state.location.pathname).toBe("/research/runs");
  });

  it("copies the address of the view", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    renderShell("/research/alphas");
    fireEvent.click(screen.getByRole("button", { name: "Copy address" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(expect.stringContaining("/research/alphas")));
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
    keep({ version: 1, panes: [{ tabs: [{ address: "/research/runs" }], active: 0 }], focused: 0 });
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
