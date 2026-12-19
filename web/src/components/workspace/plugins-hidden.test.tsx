import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { routeTableOf } from "./routeTable";
import { areaRoutes } from "../../routes";
import { screenEntries } from "./paletteEntries";
import { withoutPlugins, hasScreen } from "./routeTable";
import { LeftBarPlugins } from "./sidebarPlugins";
import { systemMenu } from "../../screens/workspace/systemMenu";

const link = (to: string) => ({ href: to, onPress: () => undefined });
const ITEM = { id: "equitysi/yahoo-chart", name: "yahoo-chart", title: "Yahoo chart", icon: "chart", status: "ok", error: null };

function sidebar(width: number) {
  vi.stubGlobal("innerWidth", width);
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ items: [ITEM] }), { status: 200 })));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <LeftBarPlugins address="/" link={link} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => window.dispatchEvent(new Event("resize")));
afterEach(() => vi.unstubAllGlobals());

describe("the left bar's plugin entries", () => {
  it("are drawn at 1280 px under a Plugins label, one per installed JS plugin by its title, opening its own page", async () => {
    sidebar(1280);
    expect(await screen.findByRole("link", { name: "Yahoo chart" })).toHaveAttribute("href", "/plugins/equitysi/yahoo-chart");
    expect(screen.getByRole("list", { name: "Plugins" })).toBeInTheDocument();
  });

  for (const [label, width] of [["phone", 390], ["tablet", 820]] as const) {
    it(`is not drawn on a ${label} (${width} px), and no plugin is read`, async () => {
      const { container } = sidebar(width);
      expect(container).toBeEmptyDOMElement();
      expect(screen.queryByText("Plugins")).toBeNull();
      expect(fetch).not.toHaveBeenCalled();
    });
  }
});

describe("the route table without Plugins", () => {
  const table = routeTableOf(areaRoutes);

  it("has the plugin pages in the full table, and none without", () => {
    expect(hasScreen(table, "/plugins")).toBe(true);
    expect(hasScreen(table, "/plugins/js/yahoo-chart")).toBe(true);
    const hidden = withoutPlugins(table);
    expect(hasScreen(hidden, "/plugins")).toBe(false);
    expect(hasScreen(hidden, "/plugins/js/yahoo-chart")).toBe(false);
    expect(hasScreen(hidden, "/settings")).toBe(true);
    expect(hasScreen(hidden, "/pluginsx")).toBe(false);
  });

  it("gives the command palette no Plugins entry, and keeps the other system pages", () => {
    expect(screenEntries(table).map((item) => item.label)).toContain("Plugins");
    const labels = screenEntries(withoutPlugins(table)).map((item) => item.label);
    expect(labels).not.toContain("Plugins");
    expect(screenEntries(withoutPlugins(table)).map((item) => item.address)).not.toContain("/plugins");
    expect(labels).toEqual(expect.arrayContaining(["Settings", "Devices", "Tutorial", "Connectors"]));
  });

  it("gives the system menu no Plugin manager item", () => {
    const labels = (has: (address: string) => boolean) =>
      systemMenu(null, "auto", "en", "pc", undefined, has).groups.flatMap((group) => group.items.map((item) => item.label));
    expect(labels((address) => hasScreen(table, address))).toContain("Plugin manager");
    expect(labels((address) => hasScreen(withoutPlugins(table), address))).not.toContain("Plugin manager");
  });
});
