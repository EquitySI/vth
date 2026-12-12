import { describe, expect, it } from "vitest";
import { routeTableOf } from "../../components/workspace/routeTable";
import { areaRoutes } from "../../routes";
import { placeOf, sectionsOf, SECTION_IDS } from "./places";
import { entryMark } from "./sidebar";

describe("the active row follows the address", () => {
  const sections = sectionsOf(routeTableOf(areaRoutes).views);
  const marks = (address: string) => {
    const place = placeOf(sections, address);
    const path = address.split("?")[0] ?? address;
    const rows: string[] = [];
    for (const id of ["research", "live", "bots"] as const) {
      for (const view of sections[id].views) {
        // The views of the three sections are marked as the shell marks them: by the place of the address.
        if (place.view === view.id && place.section === id) rows.push(`${id}:${view.id}`);
      }
    }
    for (const entry of ["home", "schedules"] as const) {
      if (entryMark(place, path, entry, sections[entry].address)) rows.push(`entry:${entry}`);
    }
    return rows;
  };

  it("marks no row on Settings, the system pages and an address nobody has", () => {
    for (const address of ["/settings", "/settings/data", "/devices", "/connections", "/plugins", "/tutorial", "/setup", "/no-such-page", "/orders"]) {
      expect(marks(address), address).toEqual([]);
    }
  });

  it("marks Home on / and on Generate examples, which opens from it", () => {
    expect(marks("/")).toHaveLength(1);
    expect(marks("/")[0]).toMatch(/home/);
    expect(marks("/examples")).toEqual(["entry:home"]);
  });

  it("marks exactly the row of each view, and of an address under it", () => {
    for (const id of SECTION_IDS) {
      for (const view of sections[id].views) {
        const found = marks(view.address);
        expect(found, view.address).toHaveLength(1);
        const row = id === "home" || id === "schedules" ? `entry:${id}` : `${id}:${view.id}`;
        expect(found[0], view.address).toBe(row);
        if (id !== "home") {
          expect(marks(`${view.address}/some-id`), `${view.address}/some-id`).toEqual([row]);
        }
      }
    }
  });

  it("marks the bots list on a bot's page and Schedules on its own page", () => {
    expect(marks("/bots/analyst")).toEqual(["bots:" + (sections.bots.views[0]?.id ?? "")]);
    expect(marks("/bots/schedules")).toEqual(["entry:schedules"]);
  });

  it("marks nothing for an entry whose section is another's", () => {
    expect(entryMark({ section: "research", view: "runs" }, "/runs", "home", "/")).toBe(false);
    expect(entryMark({ section: "home", view: null }, "/settings", "home", "/")).toBe(false);
    expect(entryMark({ section: "home", view: "overview" }, "/", "home", "/")).toBe("page");
  });
});

