import { matchRoutes, type RouteObject } from "react-router-dom";
import { describe, expect, it } from "vitest";
import list from "../e2e/screens.json";
import { areaRoutes } from "../src/routes";
import { RENAMED_PATHS } from "../src/screens/workspace/renamed";

// The list of screens (`web/e2e/screens.json`, Spec 26 section 9.4) without a browser: it names every route of the web, no
// route that is gone, and what must stand on each page. `web/e2e/screens.spec.ts` opens the list.

interface ScreenList {
  screens: { screen: string; at: string; fake?: string; parts: string[][] }[];
  skipped: { path: string; reason: string }[];
  open: { row: string; issue: number; what: string }[];
}

const FILE = "web/e2e/screens.json";

/** Every route that draws a page with its full path, its children after it. */
function pagesOf(routes: readonly RouteObject[], parent = ""): { path: string; route: RouteObject }[] {
  return routes.flatMap((route) => {
    const path = route.path === undefined ? parent : route.path.startsWith("/") ? route.path : `${parent}/${route.path}`;
    return [...(route.path === undefined ? [] : [{ path, route }]), ...pagesOf(route.children ?? [], path)];
  });
}

/** What is wrong with a list, one line for each problem, with what to do. */
function problemsOf({ screens, skipped, open }: ScreenList, routes: RouteObject[], old: readonly string[]): string[] {
  // An old address only sends on to its new one: it is no page of the list.
  const pages = pagesOf(routes).filter(({ path }) => !old.includes(path));
  const known = pages.map(({ path }) => path);
  const routeOf = (address: string) => {
    const [path = ""] = address.replace(/\{\w+\}/g, "id").split("?");
    const drawn = matchRoutes(routes, path)?.at(-1)?.route;
    return pages.find(({ route }) => route === drawn)?.path;
  };
  const opened = new Set(screens.map((entry) => routeOf(entry.at)));
  const left = new Set(skipped.map((entry) => entry.path));
  return [
    ...known.filter((path) => !opened.has(path) && !left.has(path)).map((path) => `${path} has no line in ${FILE}. Add its heading and its main parts.`),
    ...screens.filter((entry) => routeOf(entry.at) === undefined).map((entry) => `${entry.screen} opens ${entry.at}, which is no route of the web. Take its line out of ${FILE}, or write the new address.`),
    ...skipped.filter((entry) => !known.includes(entry.path)).map((entry) => `${entry.path} is skipped in ${FILE}, and is no route of the web. Take its line out.`),
    ...screens.filter((entry) => entry.parts.length === 0 || entry.parts.some((part) => part.length !== 2 || part.includes(""))).map((entry) => `${entry.screen} has no part to look for in ${FILE}. Add its heading: a role and a name.`),
    ...skipped.filter((entry) => entry.reason.trim() === "").map((entry) => `${entry.path} is skipped in ${FILE} without a reason. Say why.`),
    ...open.filter((entry) => !(Number.isInteger(entry.issue) && entry.issue > 0)).map((entry) => `${entry.row} is open in ${FILE} without the number of its issue. Add it.`),
  ];
}

describe("the list of screens", () => {
  it("names every route of the web, and only those", () => {
    expect(problemsOf(list, areaRoutes, RENAMED_PATHS)).toEqual([]);
  });
});
