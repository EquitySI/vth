import { describe, expect, it } from "vitest";
import { routeTableOf } from "../../components/workspace/routeTable";
import { areaRoutes } from "../../routes";
import { placeOf, pluginOf, sectionsOf, SECTION_IDS, tabsOf } from "./places";
import { entryMark } from "./sidebar";

describe("the marked entry and tab follow the address", () => {
  const sections = sectionsOf(routeTableOf(areaRoutes).views);
  const marks = (address: string) => {
    const place = placeOf(sections, address);
    const path = address.split("?")[0] ?? address;
    const rows: string[] = [];
    for (const id of SECTION_IDS) {
      if (entryMark(place, path, id, sections[id].address)) rows.push(`entry:${id}`);
      for (const view of tabsOf(sections, id)) {
        // The tabs are marked as the shell marks them: by the place of the address.
        if (place.view === view.id && place.section === id) rows.push(`${id}:${view.id}`);
      }
    }
    return rows;
  };

  it("has the left bar's four entries and the tabs of the design, in order", () => {
    expect(SECTION_IDS).toEqual(["home", "research", "live", "agents"]);
    expect(tabsOf(sections, "research").map((view) => view.label)).toEqual(["Summary", "Alphas", "Runs", "Optimize", "Strategies", "Datasets", "Profiles"]);
    expect(tabsOf(sections, "live").map((view) => view.label)).toEqual(["Summary", "Accounts", "Connectors", "Orders", "Positions", "Logs", "Alerts"]);
    expect(tabsOf(sections, "agents").map((view) => view.label)).toEqual(["Agents", "Schedules"]);
    expect(tabsOf(sections, "home")).toEqual([]);
    expect(sections.research.address).toBe("/research/summary");
    expect(sections.live.address).toBe("/live");
    expect(sections.agents.address).toBe("/agents");
  });

  it("marks no row on Settings, the system pages and an address nobody has", () => {
    for (const address of ["/settings", "/settings/data", "/devices", "/plugins", "/tutorial", "/setup", "/no-such-page", "/orders"]) {
      expect(marks(address), address).toEqual([]);
    }
  });

  it("marks Home on / and on Generate examples, which opens from it", () => {
    expect(marks("/")).toEqual(["entry:home"]);
    expect(marks("/examples")).toEqual(["entry:home"]);
  });

  it("marks the entry of the section and exactly the tab of each view, and of an address under it", () => {
    for (const id of SECTION_IDS.filter((section) => section !== "home")) {
      for (const view of tabsOf(sections, id)) {
        expect(marks(view.address), view.address).toEqual([`entry:${id}`, `${id}:${view.id}`]);
        expect(marks(`${view.address}/some-id`), `${view.address}/some-id`).toEqual([`entry:${id}`, `${id}:${view.id}`]);
      }
    }
  });

  it("marks the Agents list on an agent's page, Schedules on its own page and no tab on Chat", () => {
    expect(marks("/agents/analyst")).toEqual(["entry:agents", "agents:agents"]);
    expect(marks("/agents/schedules")).toEqual(["entry:agents", "agents:schedules"]);
    expect(marks("/agents/schedules/runs")).toEqual(["entry:agents", "agents:schedules"]);
    expect(marks("/chat?session=s1")).toEqual(["entry:agents"]);
  });

  it("marks the list of a detail: a run, an alpha, an account", () => {
    expect(marks("/research/runs/r_1")).toEqual(["entry:research", "research:runs"]);
    expect(marks("/research/alphas/mom_demo?tab=setup")).toEqual(["entry:research", "research:alphas"]);
    expect(marks("/live/accounts?account=binance:main")).toEqual(["entry:live", "live:accounts"]);
  });

  it("marks nothing for an entry whose section is another's", () => {
    expect(entryMark({ section: "research", view: "runs" }, "/research/runs", "home", "/")).toBe(false);
    expect(entryMark({ section: "home", view: null }, "/settings", "home", "/")).toBe(false);
    expect(entryMark({ section: "home", view: "overview" }, "/", "home", "/")).toBe("page");
    expect(entryMark({ section: "research", view: "summary" }, "/research/summary", "research", "/research/summary")).toBe("page");
    expect(entryMark({ section: "research", view: "runs" }, "/research/runs", "research", "/research/summary")).toBe("true");
  });

  it("names the plugin whose own page an address is, and no other", () => {
    expect(pluginOf("/plugins/equitysi/yahoo-chart?x=1")).toBe("equitysi/yahoo-chart");
    expect(pluginOf("/plugins/js/yahoo-chart")).toBeNull();
    expect(pluginOf("/plugins")).toBeNull();
    expect(pluginOf("/research/runs")).toBeNull();
  });
});
