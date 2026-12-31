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

describe("a list that breaks a rule", () => {
  const routes: RouteObject[] = [{ path: "/research/runs" }, { path: "/research/runs/:id" }, { path: "/settings", children: [{ path: "tabs" }] }, { path: "/runs/*" }];
  const whole: ScreenList = {
    screens: [
      { screen: "runs", at: "/research/runs?kind=paper", parts: [["heading", "Runs"]] },
      { screen: "run", at: "/research/runs/{run}", parts: [["table", "Trades"]] },
      { screen: "settings", at: "/settings", parts: [["heading", "Settings"]] },
    ],
    skipped: [{ path: "/settings/tabs", reason: "below 1,024 px" }],
    open: [{ row: "LV-16", issue: 1308, what: "a portfolio" }],
  };
  const problems = (change: Partial<ScreenList>) => problemsOf({ ...whole, ...change }, routes, ["/runs/*"]);
  const [runs, run, settings] = whole.screens as [ScreenList["screens"][number], ScreenList["screens"][number], ScreenList["screens"][number]];

  it("is not this one: an old address needs no line, a skipped route no entry", () => {
    expect(problems({})).toEqual([]);
  });

  it("lacks a route: the line says what to add", () => {
    expect(problemsOf(whole, [...routes, { path: "/research/new-page" }], ["/runs/*"])).toEqual(["/research/new-page has no line in web/e2e/screens.json. Add its heading and its main parts."]);
    expect(problems({ screens: [runs, settings] })).toEqual(["/research/runs/:id has no line in web/e2e/screens.json. Add its heading and its main parts."]);
    // A route under another one is a page of its own.
    expect(problems({ skipped: [] })).toEqual(["/settings/tabs has no line in web/e2e/screens.json. Add its heading and its main parts."]);
  });

  it("names a route that is gone, or an old address", () => {
    for (const at of ["/research/gone", "/runs/1"]) {
      expect(problems({ screens: [runs, run, settings, { screen: "gone", at, parts: [["heading", "Gone"]] }] })).toEqual([
        `gone opens ${at}, which is no route of the web. Take its line out of web/e2e/screens.json, or write the new address.`,
      ]);
    }
    expect(problems({ skipped: [...whole.skipped, { path: "/gone", reason: "a reason" }] })).toEqual(["/gone is skipped in web/e2e/screens.json, and is no route of the web. Take its line out."]);
  });

  it("has an entry without a part, or with half of one", () => {
    for (const parts of [[], [["heading"]], [["heading", ""]]]) {
      expect(problems({ screens: [runs, { ...run, parts }, settings] })).toEqual(["run has no part to look for in web/e2e/screens.json. Add its heading: a role and a name."]);
    }
  });

  it("skips a route without a reason", () => {
    expect(problems({ skipped: [{ path: "/settings/tabs", reason: " " }] })).toEqual(["/settings/tabs is skipped in web/e2e/screens.json without a reason. Say why."]);
  });

  it("holds an open row without the number of its issue", () => {
    expect(problems({ open: [{ row: "LV-16", issue: 0, what: "a portfolio" }] })).toEqual(["LV-16 is open in web/e2e/screens.json without the number of its issue. Add it."]);
  });
});
