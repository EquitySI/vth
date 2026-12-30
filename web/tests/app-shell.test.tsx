import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider, type RouteObject } from "react-router-dom";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import indexHtml from "../index.html?raw";
import { setTransport, type Envelope } from "../src/api/transport";
import { Layout } from "../src/components/Layout";
import { DEFAULT_TABS, orderedTabs } from "../src/design/contract/appPrefs";
import { Screen } from "../src/design/primitives";
import { I18nBridge } from "../src/i18n";
import { I18nProvider } from "../src/lib/i18n";
import { systemRoutes } from "../src/routes/system";
import { RECONNECT_MS } from "../src/screens/app-shell/AppShellView";
import { APP_PLACES, appAddressOf } from "../src/screens/app-shell/places";
import { withNotFound } from "../src/screens/not-found/routes";

// The web below 1 024 px (FINAL-6901): three places in the person's own order in a bottom bar with More or a side rail with
// Arrange, the addresses and where they land, and rows K7 to K11 of what stays reachable. K1 to K6 and the way back to a
// chat need the real pages and a reload: they are in e2e/app-shell.spec.ts.

vi.setConfig({ testTimeout: 30_000 });
beforeAll(() => configure({ asyncUtilTimeout: 5000 }));

const desktop = vi.hoisted(() => ({ on: false }));
vi.mock("../src/api/desktop", async (load) => ({
  ...(await load<typeof import("../src/api/desktop")>()),
  isDesktop: () => desktop.on,
  appStatus: vi.fn(async () => ({ home: "/tmp/vt-home", version: null })),
  appCheckUpdate: vi.fn(async () => ({ current_version: "0.3.0", version: null, available: false, body: null, date: null })),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const down: Envelope = { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
const server = { answers: true, reads: [] as string[] };

function setWidth(width: number) {
  Object.defineProperty(window, "innerWidth", { configurable: true, writable: true, value: width });
  act(() => void window.dispatchEvent(new Event("resize")));
}

/** A page that says its own address, for the parts that this change does not touch. */
const page = (path: string): RouteObject => ({
  path,
  element: (
    <Screen title={`Title of ${path}`} large host>
      page {path}
    </Screen>
  ),
});

const settings = systemRoutes.filter((route) => route.path === "/settings");
const OTHERS = ["/", "/chat", "/agents", "/agents/schedules", "/agents/:id", "/research/alphas", "/research/datasets", "/live", "/devices", "/plugins"];

function open(...addresses: string[]) {
  const router = createMemoryRouter(withNotFound([{ element: <Layout />, children: [...OTHERS.map(page), ...settings] }]), { initialEntries: addresses, initialIndex: addresses.length - 1 });
  render(
    <I18nProvider>
      <I18nBridge>
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <RouterProvider router={router} />
        </QueryClientProvider>
      </I18nBridge>
    </I18nProvider>,
  );
  const where = () => `${router.state.location.pathname}${router.state.location.search}`;
  return { router, where };
}

const nav = () => screen.findByRole("navigation", { name: "Main navigation" });
const names = async () => within(await nav()).getAllByRole("button").map((button) => button.textContent);
const press = (name: string | RegExp, root = screen as Pick<typeof screen, "getByRole">) => fireEvent.click(root.getByRole("button", { name }));
const title = (name: string) => screen.findByRole("heading", { level: 1, name });

beforeEach(() => {
  localStorage.clear();
  server.answers = true;
  server.reads = [];
  desktop.on = false;
  setTransport({
    async run(argv) {
      server.reads.push(argv.join(" "));
      if (!server.answers) return down;
      if (argv[0] === "version") return ok({ version: "0.3.0", engine: "0.3.0", python: "3.12.3" });
      if (argv.join(" ") === "remote status") return ok({ running: true, server: { name: "desk" }, devices: { active: 0 }, pending_codes: 0 });
      return down;
    },
    stream: () => ({ cancel() {}, done: Promise.resolve(ok({})) }),
  });
});
afterEach(() => {
  vi.restoreAllMocks();
  // Row K9 takes the network away: the next test has it again. The queries listen only while something is drawn.
  act(() => void window.dispatchEvent(new Event("online")));
  cleanup();
  vi.useRealTimers();
  setTransport(null);
  setWidth(1024);
});

describe("the places by width", () => {
  it.each([360, 390, 699])("at %s px a bottom bar has the three places and More", async (width) => {
    setWidth(width);
    open("/chat");
    expect(await names()).toEqual(["Chat", "Agents", "Settings", "More"]);
    expect((await nav()).closest("[data-platform='app']")).toHaveAttribute("data-width", "phone");
  });

  it.each([700, 768, 820, 1023])("at %s px a side rail has the three places and Arrange", async (width) => {
    setWidth(width);
    open("/chat");
    expect(await names()).toEqual(["Chat", "Agents", "Settings", "Arrange"]);
    expect((await nav()).closest("[data-platform='app']")).toHaveAttribute("data-width", "tablet");
  });

  it("at 1 024 px the PC workspace is drawn", async () => {
    setWidth(1024);
    open("/chat");
    expect(await screen.findByText("page /chat")).toBeInTheDocument();
    expect(document.querySelector("[data-platform='app'][data-width]")).toBeNull();
    expect(screen.getByRole("button", { name: /^System/ })).toBeInTheDocument();
  });

  it.each([390, 820])("at %s px names no place that does not exist here, and has no Menu", async (width) => {
    setWidth(width);
    open("/settings");
    await title("Settings");
    press(width < 700 ? "More" : "Arrange");
    for (const name of ["Menu", "Feed", "Activity", "Live", "Schedules", "Usage", "Computers", "Notifications", "Voice"]) {
      expect(screen.queryByText(name)).toBeNull();
      expect(screen.queryByRole("button", { name })).toBeNull();
    }
    expect(Object.keys(APP_PLACES)).toEqual(["chat", "agents", "settings"]);
  });
});

describe("More and Arrange", () => {
  it.each([
    [390, "More"],
    [820, "Arrange"],
  ])("at %s px %s lists every place, opens one by its name and closes", async (width, name) => {
    setWidth(width);
    const { where } = open("/chat");
    await nav();
    press(name);
    const sheet = within(screen.getByRole("dialog", { name }));
    expect(sheet.getByRole("button", { name: "Chat" })).toHaveAttribute("aria-current", "page");
    // Nothing is under More with three places, and the default order has nothing to put back.
    expect(sheet.queryByText("Under More")).toBeNull();
    expect(sheet.queryByText("Under the line")).toBeNull();
    expect(sheet.getByRole("button", { name: "Reset the order" })).toBeDisabled();
    press("Settings", sheet);
    await title("Settings");
    expect(where()).toBe("/settings");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("closes on Escape and on Done, and gives the focus back", async () => {
    setWidth(390);
    open("/chat");
    const more = within(await nav()).getByRole("button", { name: "More" });
    for (const leave of [() => fireEvent.keyDown(document.body, { key: "Escape" }), () => press("Done")]) {
      more.focus();
      fireEvent.click(more);
      expect(screen.getByRole("dialog", { name: "More" })).toBeInTheDocument();
      leave();
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(more).toHaveFocus();
    }
  });
});

describe("the person's own order", () => {
  it("changed in More shows at once, is there after a new mount, and Reset puts it back", async () => {
    setWidth(390);
    open("/chat");
    await nav();
    press("More");
    press("Move Settings up");
    press("Move Settings up");
    expect(await names()).toEqual(["Settings", "Chat", "Agents", "More"]);
    // No place is fixed as the first: Chat has left it.
    cleanup();
    open("/chat");
    expect(await names()).toEqual(["Settings", "Chat", "Agents", "More"]);
    press("More");
    press("Reset the order");
    expect(await names()).toEqual(["Chat", "Agents", "Settings", "More"]);
    expect(screen.getByRole("button", { name: "Reset the order" })).toBeDisabled();
  });

  it("changed in Tabs shows at once and after a new mount, in More too", async () => {
    setWidth(820);
    open("/settings/tabs");
    await title("Tabs");
    press("Move Agents up");
    expect(await names()).toEqual(["Agents", "Chat", "Settings", "Arrange"]);
    cleanup();
    open("/chat");
    expect(await names()).toEqual(["Agents", "Chat", "Settings", "Arrange"]);
    press("Arrange");
    const rows = within(screen.getByRole("dialog")).getAllByRole("listitem");
    expect(rows.map((row) => row.getAttribute("data-row"))).toEqual(["agents", "chat", "settings"]);
  });

  it.each([
    ["damaged", "{not json"],
    ["not an object", '"chat"'],
    ["no list", '{"tabs":{"chat":1}}'],
    ["doubled", '{"tabs":["settings","settings","chat","settings"]}'],
    ["unknown", '{"tabs":["feed","settings",null,7,"live","toString"]}'],
    ["short", '{"tabs":["settings"]}'],
    ["null", "null"],
  ])("a kept entry that is %s gives each place once", async (_name, kept) => {
    localStorage.setItem("vt-app", kept);
    setWidth(390);
    open("/chat");
    const drawn = (await names()).slice(0, -1);
    expect([...drawn].sort()).toEqual(["Agents", "Chat", "Settings"]);
    expect(drawn[0]).toBe(kept.includes('"settings"') ? "Settings" : "Chat");
  });

  it("orders any value into the places, each once", () => {
    expect(orderedTabs(undefined)).toEqual([...DEFAULT_TABS]);
    expect(orderedTabs(["agents", "nothing", "agents"])).toEqual(["agents", "chat", "settings"]);
  });

  it("with the storage blocked the order still changes, and lasts until the page closes", async () => {
    const refuse = () => {
      throw new DOMException("blocked", "SecurityError");
    };
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(refuse);
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(refuse);
    vi.spyOn(Storage.prototype, "removeItem").mockImplementation(refuse);
    setWidth(390);
    open("/chat");
    await nav();
    press("More");
    press("Move Agents up");
    expect(await names()).toEqual(["Agents", "Chat", "Settings", "More"]);
    cleanup();
    open("/agents");
    expect(await names()).toEqual(["Agents", "Chat", "Settings", "More"]);
    press("More");
    press("Reset the order");
    expect(await names()).toEqual(["Chat", "Agents", "Settings", "More"]);
  });

  it("never changes the start: with Settings first `/` still opens Chat", async () => {
    localStorage.setItem("vt-app", '{"tabs":["settings","agents","chat"]}');
    setWidth(390);
    const { where } = open("/");
    expect(await screen.findByText("page /chat")).toBeInTheDocument();
    expect(where()).toBe("/chat");
  });
});

describe("the addresses below 1 024 px", () => {
  const LANDS: [string, string][] = [
    ...["/", "/research/alphas/new", "/research/runs?state=failed", "/live", "/live/accounts", "/alerts", "/schedules", "/agents/schedules", "/agents/schedules/runs", "/plugins", "/plugins/acme/nothing", "/devices", "/workers", "/welcome", "/feed", "/activity", "/usage", "/setup", "/tutorial", "/nothing-here", "/settingsx", "/bots/ada"].map(
      (address): [string, string] => [address, "/chat"],
    ),
    ...["/chat", "/chat?session=s_1", "/chat?bot=ada&draft=hello&context=x", "/agents", "/agents/ada?tab=skills", "/pair", "/settings", "/settings/appearance", "/settings/tabs", "/settings/troubleshooting", "/settings/about"].map((address): [string, string] => [address, address]),
    ["/settings?tab=theme", "/settings/appearance"],
    ["/settings?tab=language", "/settings/appearance"],
    ["/settings?tab=general", "/settings/about"],
    ["/settings?tab=harnesses", "/settings"],
    ["/settings?tab=harnesses&harness=codex", "/settings"],
    ["/settings?tab=examples", "/settings"],
    ["/settings/nothing", "/settings"],
    ["/settings/toString", "/settings"],
    ["/settings/about/deeper", "/settings"],
    // The old `?section=` first becomes what it becomes today: the data of the old Settings is a page of Research.
    ["/settings?section=theme", "/settings/appearance"],
    ["/settings?section=harnesses&harness=codex", "/settings"],
    ["/settings?section=data", "/chat"],
  ];

  it.each(LANDS)("%s lands on %s", (address, lands) => {
    expect(appAddressOf(address)).toBe(lands);
    expect(appAddressOf(lands)).toBe(lands);
  });

  it.each([
    ["/research/alphas", "/chat"],
    ["/devices", "/chat"],
    ["/nothing-here", "/chat"],
    ["/settings?tab=language", "/settings/appearance"],
    ["/settings?section=theme", "/settings/appearance"],
    ["/settings/nothing", "/settings"],
  ])("%s is replaced by %s in the history, so Back does not return to it", async (address, lands) => {
    setWidth(390);
    const { router, where } = open("/agents", address);
    await waitFor(() => expect(where()).toBe(lands));
    await act(async () => void (await router.navigate(-1)));
    expect(where()).toBe("/agents");
  });

  it.each([
    ["/settings", "Settings"],
    ["/settings/appearance", "Appearance"],
    ["/settings/tabs", "Tabs"],
    ["/settings/troubleshooting", "Troubleshooting"],
    ["/settings/about", "About"],
  ])("%s opens %s, in the place Settings", async (address, name) => {
    setWidth(390);
    const { where } = open(address);
    expect(await title(name)).toBeInTheDocument();
    expect(where()).toBe(address);
    expect(within(await nav()).getByRole("button", { name: "Settings" })).toHaveAttribute("aria-current", "page");
  });

  it("/pair and /devices end on Chat, as today", async () => {
    for (const address of ["/pair", "/devices"]) {
      setWidth(390);
      const router = createMemoryRouter([{ element: <Layout />, children: [page("/chat"), ...systemRoutes] }], { initialEntries: [address] });
      render(
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <RouterProvider router={router} />
        </QueryClientProvider>,
      );
      expect(await screen.findByText("page /chat")).toBeInTheDocument();
      expect(router.state.location.pathname).toBe("/chat");
      cleanup();
    }
  });
});

describe("the addresses from 1 024 px up", () => {
  const WIDER: [string, string][] = [
    ["/settings/appearance", "/settings?tab=theme"],
    ["/settings/tabs", "/settings"],
    ["/settings/troubleshooting", "/settings"],
    ["/settings/about", "/settings"],
  ];

  it.each(WIDER)("%s becomes %s, and opens the Settings of the PC", async (address, lands) => {
    setWidth(1024);
    const { where } = open(address);
    await waitFor(() => expect(where()).toBe(lands));
    expect(await screen.findByRole("tab", { name: "Harnesses" }).catch(() => screen.findByText("Settings did not load"))).toBeInTheDocument();
  });

  it.each(WIDER)("%s becomes %s when the window is made wider, and Back does not return to it", async (address, lands) => {
    setWidth(820);
    const { router, where } = open("/agents", address);
    await nav();
    expect(where()).toBe(address);
    setWidth(1100);
    await waitFor(() => expect(where()).toBe(lands));
    await act(async () => void (await router.navigate(-1)));
    expect(where()).toBe("/agents");
  });

  it("a theme picked in Appearance is at work on the PC, when the window is made wider", async () => {
    setWidth(820);
    open("/settings/appearance");
    fireEvent.click(await screen.findByRole("radio", { name: "Dark" }));
    expect(document.documentElement).toHaveAttribute("data-theme", "dark");
    setWidth(1100);
    await waitFor(() => expect(document.querySelector("[data-platform='app'][data-width]")).toBeNull());
    expect(document.documentElement).toHaveAttribute("data-theme", "dark");
    expect(localStorage.getItem("vt-theme")).toBe("dark");
    document.documentElement.removeAttribute("data-theme");
  });

  it("an unknown page of Settings is not found, as today", async () => {
    setWidth(1024);
    const { where } = open("/settings/nothing");
    expect(await screen.findByRole("heading", { level: 1, name: "Page not found" })).toBeInTheDocument();
    expect(where()).toBe("/settings/nothing");
  });
});

describe.each([390, 820])("what stays reachable at %s px", (width) => {
  beforeEach(() => setWidth(width));

  it("K7: the server's name and version", async () => {
    open("/chat");
    press("Settings", within(await nav()));
    await title("Settings");
    press(/^Troubleshooting/);
    await title("Troubleshooting");
    expect(await within(screen.getByRole("list", { name: "Connection" })).findByText("desk")).toBeInTheDocument();
    press("Back to Settings");
    await title("Settings");
    press(/^About/);
    await title("About");
    expect((await screen.findAllByText("0.3.0")).length).toBeGreaterThan(0);
  });

  it("K8: the server's name and state under a large title", async () => {
    open("/chat");
    const line = async () => (await screen.findByText("desk", { selector: "header span" })).closest("header") as HTMLElement;
    expect(within(await line()).getByText("Connected")).toBeInTheDocument();
    // It is a line and not a button: there is no switch between computers.
    expect(within(await line()).queryByRole("button")).toBeNull();
    press("Settings", within(await nav()));
    await title("Settings");
    expect(within(await line()).getByText("Connected")).toBeInTheDocument();
  });

  it.each(["/chat", "/agents", "/agents/ada", "/settings", "/settings/tabs"])("K9: the banners on %s", async (address) => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    server.answers = false;
    open(address);
    expect(await screen.findByText("Reconnecting to localhost...")).toBeInTheDocument();
    await act(async () => void (await vi.advanceTimersByTimeAsync(RECONNECT_MS + 1000)));
    expect(await screen.findByText(`Cannot reach localhost at ${window.location.host}`)).toBeInTheDocument();
    server.answers = true;
    press("Retry");
    await waitFor(() => expect(screen.queryByText(/^Cannot reach/)).toBeNull());
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    act(() => void window.dispatchEvent(new Event("offline")));
    expect(await screen.findByText("No network on this phone")).toBeInTheDocument();
  });
});

describe("what stays reachable at every width", () => {
  it.each([390, 820, 1280])("K10: the setup of the desktop app is drawn without the shell at %s px", async (width) => {
    desktop.on = true;
    setWidth(width);
    const router = createMemoryRouter([{ element: <Layout />, children: [{ path: "/setup", element: <p>the setup</p> }] }], { initialEntries: ["/setup"] });
    render(
      <QueryClientProvider client={new QueryClient()}>
        <RouterProvider router={router} />
      </QueryClientProvider>,
    );
    expect(await screen.findByText("the setup")).toBeInTheDocument();
    expect(screen.queryByRole("navigation")).toBeNull();
  });

  it("K11: the loading placeholder has the shape of the new bar and rail", () => {
    const boot = new DOMParser().parseFromString(indexHtml, "text/html").getElementById("boot");
    // Three places and More; three places and Arrange, which stands at the foot.
    expect(boot?.querySelectorAll(".tabs > i")).toHaveLength(DEFAULT_TABS.length + 1);
    expect(boot?.querySelectorAll(".rail > i")).toHaveLength(DEFAULT_TABS.length + 1);
    expect(boot?.querySelector(".rail > i:last-child")?.className).toBe("foot");
    expect(boot?.querySelector("[role='status']")?.textContent?.trim()).toBe("Loading");
  });
});
