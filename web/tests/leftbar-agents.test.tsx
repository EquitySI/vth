import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider, type RouteObject } from "react-router-dom";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { setTransport, type Envelope, type Transport } from "../src/api/transport";
import { Layout } from "../src/components/Layout";
import { SIDEBAR_KEY } from "../src/components/workspace/useSidebar";
import { I18nProvider } from "../src/lib/i18n";
import { areaRoutes } from "../src/routes";
import { FIXTURE_BOTS_LIST } from "./fixtures/bots";

// The left bar of UX11-17: Home, Research, Live and Schedules, then Agents with its Search, Filter (Sort, Hide off
// agents, Hide paused agents) and New agent, over one two-line row per agent from `bots list` (its name, what it is
// doing or what it is for, and when it last spoke); then the installed JS plugins under a "Plugins" label, each by
// the title and the icon of its manifest. The arrow keys move between every entry of the bar.

vi.setConfig({ testTimeout: 30_000 });

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const NOW = Date.parse("2026-12-19T10:00:00Z");
const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });

// `bots list` with the fields of UX11-12: replying, paused and last_spoke_at.
const BOTS = {
  ...FIXTURE_BOTS_LIST,
  items: FIXTURE_BOTS_LIST.items.map((bot) => ({
    ...bot,
    replying: bot.id === "scout",
    paused: bot.id === "analyst",
    last_spoke_at: bot.id === "father" ? "2026-12-19T09:56:00Z" : bot.id === "analyst" ? "2026-12-19T07:00:00Z" : null,
  })),
};

const PLUGINS = {
  changes: "terminal",
  cli: "vth",
  installed: [],
  reviews: [],
  items: [
    { id: "equitysi/market-board", name: "market-board", title: "Market board", icon: "chart", status: "ok", error: null },
    { id: "acme/odd", name: "odd", title: "Odd one", icon: "no-such-icon", status: "ok", error: null },
    { id: "acme/broken", name: "broken", title: "Broken one", icon: "chart", status: "broken", error: "bad" },
  ],
};

const transport: Transport = {
  async run(argv) {
    const [a, b, c] = argv;
    if (a === "version") return ok({ version: "0.3.0", engine: "x", python: "3" });
    if (a === "bots" && b === "list") return ok(BOTS);
    if (a === "chat" && b === "sessions" && c === "list") return ok({ items: [] });
    if (a === "bots" && b === "schedules" && c === "list") return ok({ items: [] });
    return { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
  },
  stream() {
    return { cancel() {}, done: Promise.resolve(ok({})) };
  },
};

const pages: RouteObject[] = [
  ...areaRoutes.filter((route) => route.path !== undefined).map((route) => ({ path: route.path, handle: route.handle, element: <p>page {route.path}</p> })),
  ...["/settings", "/devices", "/plugins", "/plugins/:owner/:name", "/tutorial"].map((path) => ({ path, element: <p>page {path}</p> })),
];

function renderShell(initial = "/") {
  const router = createMemoryRouter([{ element: <Layout />, children: pages }], { initialEntries: [initial] });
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
const agents = () => within(screen.getByRole("group", { name: "Agents" }));
const rowNames = () => agents().getAllByRole("link").filter((link) => link.hasAttribute("data-agent")).map((link) => link.querySelector("[dir=auto]")?.textContent);

beforeAll(() => configure({ asyncUtilTimeout: 5000 }));

beforeEach(() => {
  localStorage.clear();
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
  vi.stubGlobal("innerWidth", 1280);
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(PLUGINS), { status: 200 })));
  window.dispatchEvent(new Event("resize"));
  setTransport(transport);
});

afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("the Agents group of the left bar", () => {
  it("has its link, Collapse, Search, Filter and New agent after its label", async () => {
    renderShell();
    await agents().findByRole("link", { name: /Father/ });
    expect(agents().getByRole("link", { name: "Agents" })).toHaveAttribute("href", "/agents");
    expect(agents().getByRole("button", { name: "Collapse Agents" })).toHaveAttribute("aria-expanded", "true");
    expect(agents().getByRole("button", { name: "Search agents" })).toBeInTheDocument();
    expect(agents().getByRole("button", { name: "Filter agents" })).toBeInTheDocument();
    expect(agents().getByRole("link", { name: "New agent" })).toHaveAttribute("href", "/agents?new=1");
    // No folding tree any more: no chats, schedules or All agents row under an agent.
    expect(nav().queryByRole("link", { name: "All agents" })).toBeNull();
    expect(nav().queryByText("No chats or schedules yet")).toBeNull();
  });

  it("draws one two-line row per agent: the name, what it does or is doing, and when it last spoke", async () => {
    renderShell();
    const father = await agents().findByRole("link", { name: /Father/ });
    expect(father).toHaveAttribute("href", "/agents/father");
    expect(father).toHaveTextContent("Manages every bot and department and can run the platform.");
    expect(father).toHaveTextContent("4m");
    expect(agents().getByRole("link", { name: /Analyst/ })).toHaveTextContent("3h");
    // A turn of the agent runs on the PC (`replying`): the line says so, and so does the hidden word.
    const scout = agents().getByRole("link", { name: /Scout/ });
    expect(scout).toHaveTextContent("Replying");
    expect(scout).toHaveTextContent(", replying");
    expect(agents().getByRole("link", { name: /Helper/ })).toHaveTextContent("Off");
    expect(rowNames()).toEqual(["Father", "Analyst", "Scout", "Helper"]);
  });

  it("marks the agent whose page is open", async () => {
    renderShell("/agents/analyst");
    expect(await agents().findByRole("link", { name: /Analyst/ })).toHaveAttribute("aria-current");
    expect(agents().getByRole("link", { name: /Father/ })).not.toHaveAttribute("aria-current");
    expect(agents().getByRole("link", { name: "Agents" })).toHaveAttribute("aria-current", "true");
  });

  it("searches the agents by name", async () => {
    renderShell();
    await agents().findByRole("link", { name: /Father/ });
    fireEvent.click(agents().getByRole("button", { name: "Search agents" }));
    fireEvent.change(agents().getByRole("searchbox", { name: "Search agents" }), { target: { value: "sco" } });
    expect(rowNames()).toEqual(["Scout"]);
    fireEvent.change(agents().getByRole("searchbox", { name: "Search agents" }), { target: { value: "nobody" } });
    expect(agents().getByText("No agent matches")).toBeInTheDocument();
  });

  it("sorts by name and hides the off and the paused agents from Filter, and keeps the choice across a reload", async () => {
    const first = renderShell();
    await agents().findByRole("link", { name: /Father/ });
    const pick = (name: string) => {
      fireEvent.click(agents().getByRole("button", { name: "Filter agents" }));
      fireEvent.click(screen.getByRole("menuitemcheckbox", { name }));
    };
    pick("Name");
    expect(rowNames()).toEqual(["Analyst", "Father", "Helper", "Scout"]);
    pick("Hide off agents");
    expect(rowNames()).toEqual(["Analyst", "Father", "Scout"]);
    pick("Hide paused agents");
    expect(rowNames()).toEqual(["Father", "Scout"]);
    expect(JSON.parse(localStorage.getItem(SIDEBAR_KEY) ?? "{}")).toMatchObject({ sort: "name", hideOff: true, hidePaused: true });
    first.unmount();
    renderShell();
    await agents().findByRole("link", { name: /Father/ });
    expect(rowNames()).toEqual(["Father", "Scout"]);
  });

  it("folds the list from its chevron, the address unchanged", async () => {
    const { router } = renderShell("/");
    await agents().findByRole("link", { name: /Father/ });
    fireEvent.click(agents().getByRole("button", { name: "Collapse Agents" }));
    expect(agents().getByRole("button", { name: "Expand Agents" })).toHaveAttribute("aria-expanded", "false");
    expect(agents().queryByRole("link", { name: /Father/ })).toBeNull();
    expect(router.state.location.pathname).toBe("/");
    await act(async () => router.navigate("/agents/scout"));
    await waitFor(() => expect(agents().getByRole("button", { name: "Collapse Agents" })).toBeInTheDocument());
  });
});

describe("the plugin entries of the left bar", () => {
  it("lists each working plugin under a Plugins label by the title of its manifest, opening its own page", async () => {
    renderShell("/plugins/equitysi/market-board");
    const list = await screen.findByRole("list", { name: "Plugins" });
    const links = within(list).getAllByRole("link");
    expect(links.map((link) => link.textContent)).toEqual(["Market board", "Odd one"]);
    expect(links[0]).toHaveAttribute("href", "/plugins/equitysi/market-board");
    expect(links[0]).toHaveAttribute("aria-current", "page");
    expect(links[1]).not.toHaveAttribute("aria-current");
    // The manifest's icon where the design has it, a puzzle piece for an unknown name.
    expect(links[0]?.querySelector("svg")).not.toBeNull();
    expect(links[1]?.querySelector("svg")).not.toBeNull();
  });
});

describe("the name of a plugin in the left bar", () => {
  const catalog = { kind: "catalog", id: "github", url: "https://github.com/EquitySI/vth-community", index_commit: "3f9a7c1" };
  const page = (id: string, title: string, source: unknown = catalog) => ({ id, name: id.split("/")[1], title, icon: "chart", status: "ok", error: null, source });
  const named = async (items: unknown[]) => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ ...PLUGINS, items }), { status: 200 })));
    renderShell();
    const links = within(await screen.findByRole("list", { name: "Plugins" })).getAllByRole("link");
    return links.map((link) => [link.textContent, link.getAttribute("href")]);
  };

  it("is the shown name in place of a title two installed plugins have, or of an empty one", async () => {
    expect(await named([page("equitysi/demo", "Demo"), page("kimnt93/demo", "Demo"), page("equitysi/board", "Board"), page("equitysi/blank", ""), page("kimnt93/blank", " ")])).toEqual([
      ["demo", "/plugins/equitysi/demo"],
      ["kimnt93/demo", "/plugins/kimnt93/demo"],
      ["Board", "/plugins/equitysi/board"],
      ["blank", "/plugins/equitysi/blank"],
      ["kimnt93/blank", "/plugins/kimnt93/blank"],
    ]);
  });

  it("is the full id for an equitysi plugin installed by hand", async () => {
    expect(await named([page("equitysi/demo", "Demo", { kind: "folder", path: "x" }), page("kimnt93/demo", "Demo")])).toEqual([
      ["equitysi/demo", "/plugins/equitysi/demo"],
      ["kimnt93/demo", "/plugins/kimnt93/demo"],
    ]);
  });
});

describe("the keyboard in the left bar", () => {
  it("moves between the entries with the arrow keys, Home and End", async () => {
    renderShell();
    await screen.findByRole("list", { name: "Plugins" });
    await agents().findByRole("link", { name: /Father/ });
    const home = nav().getByRole("link", { name: "Home" });
    home.focus();
    fireEvent.keyDown(home, { key: "ArrowDown" });
    expect(document.activeElement).toBe(nav().getByRole("link", { name: "Research" }));
    fireEvent.keyDown(document.activeElement as Element, { key: "ArrowUp" });
    expect(document.activeElement).toBe(home);
    fireEvent.keyDown(home, { key: "End" });
    expect(document.activeElement).toHaveTextContent("Odd one");
    fireEvent.keyDown(document.activeElement as Element, { key: "Home" });
    expect(document.activeElement).toBe(home);
  });
});
