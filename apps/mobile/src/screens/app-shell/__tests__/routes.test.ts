import { existsSync, readFileSync, readdirSync, statSync } from "fs";
import { join, relative } from "path";
import { appRouteOf } from "../../../features/alerts/links";
import { designAddressOf, routeOfAddress, TAB_OPEN } from "../routes";

// Every route of today stays (Spec 30 section 14.9, the pairing links): the shell adds tabs and removes none.

const APP = join(__dirname, "..", "..", "..", "..", "app");
const TABS = join(APP, "(tabs)");

function filesUnder(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? filesUnder(path) : [path];
  });
}

/** The route a file under `app/` is, as expo-router names it: no extension. */
const routeName = (base: string, file: string) => relative(base, file).replace(/\.tsx$/, "");

const fileOfRoute = (pathname: string) => {
  const name = pathname.replace(/^\//, "");
  return [join(APP, `${name}.tsx`), join(APP, name, "index.tsx")].find(existsSync);
};

describe("the link table of Spec 30 section 14.9", () => {
  it.each([
    ["/connectors?account=demo%3Amain", "/(tabs)/connectors"],
    ["/paper", "/(tabs)/paper"],
    ["/runs/r_20261201_1", "/(tabs)/runs/[id]"],
    ["/", "/(tabs)/index"],
  ])("opens %s at %s, a file that exists", (link, pathname) => {
    const route = appRouteOf(link);
    expect(route?.pathname).toBe(pathname);
    expect(fileOfRoute(pathname)).toBeDefined();
  });

  it("has no route for any other link", () => {
    expect(appRouteOf("/trading")).toBeNull();
    expect(appRouteOf("/orders")).toBeNull();
  });
});

describe("the routes of today", () => {
  it.each(["alphas/index", "alphas/[name]", "datasets/index", "datasets/[id]", "pair", "alerts"])("keeps /%s outside the tabs", (name) => {
    expect(existsSync(join(APP, `${name}.tsx`))).toBe(true);
  });

  it.each([
    "index",
    "research",
    "live",
    "menu",
    "settings",
    "paper",
    "connectors",
    "runs/index",
    "runs/[id]",
    "runs/compare",
    "bots/index",
    "bots/[id]/index",
    "bots/[id]/memory",
    "bots/[id]/schedules",
    "bots/[id]/schedule/[sid]",
    "bots/[id]/chat",
    "chat/index",
    "chat/[session]",
  ])("keeps (tabs)/%s", (name) => {
    expect(existsSync(join(TABS, `${name}.tsx`))).toBe(true);
  });

  const layout = readFileSync(join(TABS, "_layout.tsx"), "utf8");
  const names = filesUnder(TABS)
    .map((file) => routeName(TABS, file))
    .filter((name) => name !== "_layout");

  it.each(names)("declares (tabs)/%s in the navigator", (name) => {
    expect(layout).toContain(`name="${name}"`);
  });

  it("draws no navigator bar of its own: the shell draws the tab bar and the rail", () => {
    expect(layout).toContain("tabBar={() => null}");
  });

  it("hides every route that is not one of the four tabs from the bar", () => {
    const tabs = new Set(["index", "research", "live", "bots/index"]);
    for (const name of names.filter((n) => !tabs.has(n))) {
      const declared = layout.split("\n").find((line) => line.includes(`name="${name}"`)) ?? "";
      expect(declared).toMatch(/\.\.\.hidden|legacy\(/);
    }
    // `hidden` is the one place that hides them, and it is not `href: null`, which expo-router 58 cannot open
    // (legacyRoutes.test.tsx opens every one of them).
    expect(layout).toContain("const hidden = { tabBarButton: () => null };");
    expect(layout.replace(/^\s*\/\/.*$/gm, "")).not.toContain("href: null");
  });
});

describe("the addresses of the design", () => {
  it("opens the PC's Live trading as the Live tab and keeps a query", () => {
    expect(routeOfAddress("/trading")).toBe("/live");
    expect(routeOfAddress("/connectors?account=demo%3Amain")).toBe("/connectors?account=demo%3Amain");
    expect(routeOfAddress("/runs/r1")).toBe("/runs/r1");
  });

  it("names a tab's route by the design's address", () => {
    expect(designAddressOf("/research")).toBe("/alphas");
    expect(designAddressOf("/live")).toBe("/trading");
    expect(designAddressOf("/menu")).toBe("/");
    expect(designAddressOf("/runs")).toBe("/runs");
  });

  it("opens each tab at a route that exists", () => {
    for (const address of Object.values(TAB_OPEN)) {
      const pathname = address === "/" ? "/(tabs)/index" : `/(tabs)${address}`;
      expect(fileOfRoute(pathname) ?? existsSync(join(TABS, address.slice(1), "index.tsx"))).toBeTruthy();
    }
  });
});
