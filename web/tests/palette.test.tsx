import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider, type RouteObject } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setTransport, type Envelope, type Transport } from "../src/api/transport";
import { Layout } from "../src/components/Layout";
import { actionEntries, cachedEntries, paletteEntries, screenEntries } from "../src/components/workspace/paletteEntries";
import { routeTableOf } from "../src/components/workspace/routeTable";
import { WORKSPACE_KEY } from "../src/components/workspace/useWorkspace";
import { I18nProvider } from "../src/lib/i18n";
import { areaRoutes } from "../src/routes";
import { resultsOf } from "../src/screens/command-palette/palette";
import { FIXTURE_BOTS_LIST } from "./fixtures/bots";

// The Command palette (Spec 16 section 18.31): it finds the views of the sidebar, the pages of the System menu, the actions
// and what the pages cached, and it remembers the addresses it opened.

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
    if (argv[0] === "version") return ok({ version: "0.3.0", engine: "x", python: "3" });
    if (argv[0] === "bots" && argv[1] === "list") return ok(FIXTURE_BOTS_LIST);
    if (argv[0] === "chat" && argv[1] === "sessions" && argv[2] === "list") return ok({ items: [] });
    if (argv[0] === "bots" && argv[1] === "schedules" && argv[2] === "list") return ok({ items: [] });
    return { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
  },
  stream() {
    return { cancel() {}, done: Promise.resolve(ok({})) };
  },
};

const table = routeTableOf(areaRoutes);
const pages: RouteObject[] = areaRoutes.filter((route) => route.path !== undefined).map((route) => ({ path: route.path, handle: route.handle, element: <p>page {route.path}</p> }));

function renderShell(client = new QueryClient({ defaultOptions: { queries: { retry: false } } }), initial = "/") {
  const router = createMemoryRouter([{ element: <Layout />, children: pages }], { initialEntries: [initial] });
  render(
    <I18nProvider>
      <QueryClientProvider client={client}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    </I18nProvider>,
  );
  return { router, client };
}

const openPalette = async () => {
  fireEvent.keyDown(document.body, { code: "KeyK", ctrlKey: true });
  return screen.findByRole("dialog", { name: "Command palette" });
};

beforeEach(() => {
  localStorage.clear();
  setTransport(transport);
});
afterEach(() => setTransport(null));

describe("the entries", () => {
  it("has a view for each route handle, with its section and address", () => {
    const views = screenEntries(table).filter((entry) => entry.id.startsWith("screen:"));
    const alphas = views.find((entry) => entry.id === "screen:alphas");
    expect(alphas).toMatchObject({ label: "Alphas", address: "/research/alphas", kind: "screen", detail: "Research" });
    for (const view of table.views) expect(views.some((entry) => entry.address === view.address), view.view).toBe(true);
  });

  it("offers an action only when its screen exists", () => {
    const withDevices = routeTableOf([...areaRoutes, { path: "/devices" }]);
    const without = routeTableOf(areaRoutes.filter((route) => route.path !== "/devices"));
    expect(actionEntries(withDevices).some((entry) => entry.id === "action:pair_phone")).toBe(true);
    expect(actionEntries(without).some((entry) => entry.id === "action:pair_phone")).toBe(false);
    expect(actionEntries(table).map((entry) => entry.id)).toEqual(expect.arrayContaining(["action:toggle_theme", "action:show_jobs"]));
  });

  it("has no halt entry: Halt is not in the palette of this shell", () => {
    const all = paletteEntries(table, [{ key: "acct", environment: "LIVE", status: "live" }], new QueryClient());
    expect(all.some((entry) => /halt/i.test(entry.id) || /halt/i.test(entry.label))).toBe(false);
  });

  it("lists what the pages cached and loads nothing itself", () => {
    const client = new QueryClient();
    expect(cachedEntries(client)).toEqual([]);
    client.setQueryData(["library"], [{ name: "momentum", best_sharpe: 1.234 }, { name: "broken", error: "x" }, 7]);
    client.setQueryData(["runs", "all"], { runs: [{ id: "run-42", alpha: "momentum", created_at: "2026-12-01T10:00:00Z" }] });
    client.setQueryData(["datasets"], [{ id: "btc-1d", venue: "binance" }]);
    client.setQueryData(["bots"], { items: [{ id: "analyst", name: "Analyst", enabled: false }] });
    const found = cachedEntries(client);
    expect(found.map((entry) => entry.address)).toEqual(["/research/alphas/momentum", "/research/runs/run-42", "/research/datasets/btc-1d", "/agents/analyst"]);
    expect(found[0]?.detail).toBe("Sharpe 1.23");
    expect(found[3]?.detail).toBe("Analyst, off");
  });

  it("ignores a cache entry of a shape it does not know", () => {
    const client = new QueryClient();
    client.setQueryData(["library"], "nope");
    client.setQueryData(["runs", "x"], { runs: "nope" });
    client.setQueryData(["bots"], null);
    expect(cachedEntries(client)).toEqual([]);
  });

  it("finds a view by a part of its name and puts a recent one first", () => {
    const all = paletteEntries(table, [], new QueryClient());
    expect(resultsOf(all, [], "alph").flatMap((group) => group.entries).map((entry) => entry.id)).toContain("screen:alphas");
    const recent = resultsOf(all, ["screen:runs"], "");
    expect(recent[0]).toMatchObject({ id: "recent" });
    expect(recent[0]?.entries.map((entry) => entry.id)).toEqual(["screen:runs"]);
  });
});

describe("the palette in the shell", () => {
  it("opens on Ctrl+K and from the System menu, and closes on Escape", async () => {
    renderShell();
    const dialog = await openPalette();
    expect(within(dialog).getByRole("combobox")).toBeInTheDocument();
    fireEvent.keyDown(within(dialog).getByRole("combobox"), { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Command palette" })).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: /^System/ }));
    fireEvent.click(screen.getByRole("menuitem", { name: /^Command palette/ }));
    expect(await screen.findByRole("dialog", { name: "Command palette" })).toBeInTheDocument();
  });

  it("finds a view and opens it at its address", async () => {
    const { router } = renderShell();
    const dialog = await openPalette();
    const field = within(dialog).getByRole("combobox");
    fireEvent.change(field, { target: { value: "optimiz" } });
    const option = await within(dialog).findByRole("option", { name: /Optimize/ });
    fireEvent.click(option);
    await waitFor(() => expect(router.state.location.pathname).toBe("/research/optimize"));
    expect(screen.queryByRole("dialog", { name: "Command palette" })).toBeNull();
  });

  it("finds a recent address the pages cached, opens it and offers it first the next time", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(["runs", "all"], { runs: [{ id: "run-42", alpha: "momentum", created_at: "2026-12-01T10:00:00Z" }] });
    const { router } = renderShell(client);
    let dialog = await openPalette();
    fireEvent.change(within(dialog).getByRole("combobox"), { target: { value: "run-42" } });
    fireEvent.click(await within(dialog).findByRole("option", { name: /run-42/ }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/research/runs/run-42"));
    expect(JSON.parse(localStorage.getItem(WORKSPACE_KEY) ?? "{}")).toEqual({ version: 3, recent: ["run:run-42"] });

    dialog = await openPalette();
    const groups = within(dialog).getAllByRole("group");
    expect(within(groups[0]!).getByRole("option", { name: /run-42/ })).toBeInTheDocument();
  });

  it("says so when nothing matches", async () => {
    renderShell();
    const dialog = await openPalette();
    fireEvent.change(within(dialog).getByRole("combobox"), { target: { value: "zzzz-nothing" } });
    expect(await within(dialog).findByText(/No result for "zzzz-nothing"/)).toBeInTheDocument();
  });
});
