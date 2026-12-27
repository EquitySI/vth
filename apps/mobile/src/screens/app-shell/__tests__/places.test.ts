import { existsSync, readFileSync, readdirSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { DEFAULT_TABS } from "../../../design/contract/appPrefs";
import { appRouteOf } from "../../../features/alerts/links";
import { APP_PLACES, appAddressOf, appPlaceOf, landingOf, splitPlaces } from "../places";

// The places and their addresses, and the routes of the app that stand behind them.

const APP = join(__dirname, "..", "..", "..", "..", "app");
const TABS = join(APP, "(tabs)");

const fileOf = (pathname: string) => {
  const name = pathname.replace(/^\//, "");
  return [join(APP, `${name}.tsx`), join(APP, name, "index.tsx")].find(existsSync);
};
const filesUnder = (dir: string): string[] =>
  readdirSync(dir, { withFileTypes: true }).flatMap((item) => (item.isDirectory() ? filesUnder(join(dir, item.name)) : [join(dir, item.name)]));
const routeName = (file: string) => relative(TABS, file).split(sep).join("/").replace(/\.tsx$/, "");

describe("the places of the app", () => {
  it("are eight, the Feed first, and Plugins is none of them", () => {
    expect(DEFAULT_TABS.map((id) => APP_PLACES[id].label)).toEqual(["Feed", "Agents", "Chats", "Live", "Activity", "Schedules", "Usage", "Settings"]);
    expect(Object.keys(APP_PLACES)).toHaveLength(8);
  });

  it("splits an order into the bar and More", () => {
    const { bar, more } = splitPlaces(["feed", "usage", "live", "settings", "agents", "chats", "activity", "schedules"]);
    expect(bar.map(({ id }) => id)).toEqual(["feed", "usage", "live", "settings"]);
    expect(more.map(({ id }) => id)).toEqual(["agents", "chats", "activity", "schedules"]);
  });

  it.each(Object.values(APP_PLACES).map(({ address }) => address))("%s is a route of the tabs", (address) => {
    expect(fileOf(`/(tabs)${address === "/" ? "/index" : address}`)).toBeDefined();
  });
});

describe("the place an address belongs to", () => {
  it.each([
    ["/", "feed"],
    ["/agents", "agents"],
    ["/agents/father", "agents"],
    ["/agents/schedules", "schedules"],
    ["/chat?session=s_1", "chats"],
    ["/chat/s_1", "chats"],
    ["/live", "live"],
    ["/live?account=demo%3Amain", "live"],
    ["/activity", "activity"],
    ["/usage", "usage"],
    ["/settings/look", "settings"],
    ["/computers/c_1", "settings"],
  ])("%s is in %s", (address, place) => {
    expect(appPlaceOf(address)).toBe(place);
  });

  it.each(["/pair", "/research", "/runs/r_1", "/bots/father", "/livestock"])("%s is in none", (address) => {
    expect(appPlaceOf(address)).toBeNull();
  });
});

describe("the address the app opens", () => {
  it.each([
    ["/feed", "/"],
    ["/bots", "/agents"],
    ["/alerts?alert=al_1", "/activity?alert=al_1"],
    ["/schedules", "/agents/schedules"],
    ["/trading", "/live"],
    ["/live/accounts?account=demo%3Amain", "/live?account=demo%3Amain"],
    ["/connectors?account=demo%3Amain", "/live?account=demo%3Amain"],
    ["/connectors", "/live"],
    ["/paper", "/live"],
    ["/bots/father", "/agents/father"],
    ["/bots/father/chat", "/agents/father?tab=chats"],
    ["/bots/father/memory", "/agents/father?tab=memory"],
    ["/bots/father/schedules", "/agents/father?tab=schedules"],
    ["/bots/father/schedule/morning", "/agents/schedules?schedule=father%3Amorning"],
    ["/bots/schedules", "/agents/schedules"],
    ["/bots/%E0%A4%A", "/agents/%25E0%25A4%25A"],
  ])("%s opens %s, the same page under the app's name", (address, own) => {
    expect(appAddressOf(address)).toBe(own);
  });

  it.each(["/", "/chat?new=1", "/agents/father?tab=soul", "/live?account=demo%3Amain", "/pair?link=x", "/settings"])("%s opens as it is", (address) => {
    expect(appAddressOf(address)).toBe(address);
  });

  it.each(["/research", "/runs", "/runs/r_1", "/runs/compare", "/alphas", "/alphas/mom", "/datasets", "/datasets/d", "/plugins", "/plugins/a/b", "/devices", "/trading/orders", "/nothing-here"])("%s, which the app does not have, opens the Feed", (address) => {
    expect(appAddressOf(address)).toBe("/");
  });
});

describe("where an address leads that no route has", () => {
  it.each([
    ["/alerts?alert=al_1", "/activity?alert=al_1"],
    ["/runs/r_1", "/"],
    ["/agents/scout/files", "/agents"],
    ["/agents/schedules/morning", "/agents/schedules"],
    ["/computers/c_1/x", "/settings"],
    ["/chat/s_1/x", "/chat"],
    ["/pair/x", "/"],
    ["/usage", "/"],
  ])("%s leads to %s, never to itself", (address, leads) => {
    expect(landingOf(address)).toBe(leads);
  });
});

describe("the link table of Spec 30 section 14.9", () => {
  it.each([
    ["/connectors?account=demo%3Amain", "/(tabs)/live"],
    ["/bots/schedules", "/(tabs)/agents/schedules"],
    ["/", "/(tabs)"],
  ])("opens %s at %s, a file that exists", (link, pathname) => {
    expect(appRouteOf(link)?.pathname).toBe(pathname);
    expect(fileOf(pathname)).toBeDefined();
  });

  it("has no route for any other link", () => {
    expect(appRouteOf("/runs/r_1")).toBeNull();
    expect(appRouteOf("/paper")).toBeNull();
    expect(appRouteOf("/orders")).toBeNull();
  });
});

describe("the routes", () => {
  it.each(["pair", "+not-found"])("keeps %s outside the tabs", (name) => {
    expect(existsSync(join(APP, `${name}.tsx`))).toBe(true);
  });

  const layout = readFileSync(join(TABS, "_layout.tsx"), "utf8");
  const names = filesUnder(TABS)
    .map(routeName)
    .filter((name) => name !== "_layout");

  it.each(names)("declares (tabs)/%s in the navigator, without a button of its own", (name) => {
    const declared = layout.split("\n").find((line) => line.includes(`name="${name}"`)) ?? "";
    expect(declared).toContain("place(");
  });

  it("draws no bar of the navigator, and hides no route in a way that cannot be opened", () => {
    expect(layout).toContain("tabBar={() => null}");
    // `place` is the one place that hides them, and it is not `href: null`, which expo-router 58 cannot open
    // (tabs.test.tsx opens every one of them).
    expect(layout).toContain("const place = (title: string) => ({ tabBarButton: () => null, title });");
    expect(layout.replace(/^\s*\/\/.*$/gm, "")).not.toContain("href: null");
  });
});
