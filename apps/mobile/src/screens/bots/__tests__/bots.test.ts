import type { BotListItem, BotsView } from "../../../design/contract/bots";
import { PAGE, botAddress, botsReducer, groupBots, initialBotsUi, matches, pageOf } from "../bots";

const bot = (id: string, overrides: Partial<BotListItem> = {}): BotListItem => ({
  id,
  name: id.toUpperCase(),
  description: `The ${id} bot`,
  kind: "bot",
  enabled: true,
  department: null,
  is_head: false,
  harness: { name: "claude", model: null },
  latest_session: null,
  ...overrides,
} as BotListItem);

const view: BotsView = {
  items: [bot("father", { kind: "father" }), bot("b", { department: "d1" }), bot("a", { department: "d1", is_head: true }), bot("c", { department: "gone" }), bot("e")],
  departments: [
    { id: "d1", name: "Research", head: "a" },
    { id: "d2", name: "Empty", head: null },
  ],
} as BotsView;

describe("the groups", () => {
  it("lists the chief first, each department with its head first, then the bots with no department", () => {
    const groups = groupBots(view);

    expect(groups.map((group) => [group.title, group.items.map((item) => item.id)])).toEqual([
      ["Chief of staff", ["father"]],
      ["Research", ["a", "b"]],
      ["No department", ["c", "e"]],
    ]);
    expect(groups[1]?.head).toBe("A");
  });
});

describe("the search and the page", () => {
  it("matches the name, the id and the description", () => {
    expect(matches(bot("scout", { name: "Finder" }), "find")).toBe(true);
    expect(matches(bot("scout"), "SCO")).toBe(true);
    expect(matches(bot("scout", { description: "Watches markets" }), "markets")).toBe(true);
    expect(matches(bot("scout"), "zzz")).toBe(false);
    expect(matches(bot("scout"), "  ")).toBe(true);
  });

  it("cuts the rows to the page in display order and counts what matched", () => {
    const page = pageOf(view, "", 2);

    expect(page.shown).toBe(2);
    expect(page.matched).toBe(5);
    expect(page.groups.flatMap((group) => group.items.map((item) => item.id))).toEqual(["father", "a"]);
    expect(pageOf(view, "FATHER", PAGE).groups.flatMap((group) => group.items.map((item) => item.id))).toEqual(["father"]);
  });

  it("starts again from the first page on a new search and adds a page on Show more", () => {
    const more = botsReducer(initialBotsUi, { type: "more" });
    expect(more.limit).toBe(PAGE * 2);
    expect(botsReducer(more, { type: "query", value: "x" })).toEqual({ query: "x", limit: PAGE });
  });

  it("addresses a bot by its id, encoded", () => {
    expect(botAddress("a b")).toBe("/bots/a%20b");
  });
});
