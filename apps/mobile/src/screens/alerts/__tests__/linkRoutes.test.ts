import { existsSync } from "node:fs";
import { join } from "node:path";
import { appRouteOf } from "../../../features/alerts/links";

// The link table of Spec 30 section 14.9: every route it names is a file of the app, so no link opens nothing.

const APP = join(__dirname, "../../../../app");

const FILES: Record<string, string[]> = {
  "/(tabs)/index": ["(tabs)/index.tsx"],
  "/(tabs)/paper": ["(tabs)/paper.tsx"],
  "/(tabs)/connectors": ["(tabs)/connectors.tsx"],
  "/(tabs)/runs/[id]": ["(tabs)/runs/[id].tsx", "(tabs)/runs/[id]/index.tsx"],
};

describe("the link table of 14.9", () => {
  it.each([
    ["/", "/(tabs)/index"],
    ["/paper", "/(tabs)/paper"],
    ["/connectors?account=binance:main", "/(tabs)/connectors"],
    ["/runs/r_5a0b9c12", "/(tabs)/runs/[id]"],
  ])("%s opens %s, and that route is a file of the app", (link, pathname) => {
    const route = appRouteOf(link);
    expect(route?.pathname).toBe(pathname);
    expect(FILES[pathname]!.some((file) => existsSync(join(APP, file)))).toBe(true);
  });

  it.each(["/trading", "/orders", "/positions", "/logs", "/files/EXAMPLES.md", ""])("%s has no route: it says Open this on the PC", (link) => {
    expect(appRouteOf(link)).toBeNull();
  });

  it("keeps the routes of today: live, connectors, paper and alerts", () => {
    for (const file of ["(tabs)/live.tsx", "(tabs)/connectors.tsx", "(tabs)/paper.tsx", "alerts.tsx"]) {
      expect(existsSync(join(APP, file))).toBe(true);
    }
  });
});
