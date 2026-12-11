import type { Alert, AlertsList } from "../../../api/types";
import { countsOf, largeAlerts, newAlert, readyAlerts } from "../../../features/alerts/__tests__/fixtures";
import {
  PAGE_SIZE,
  appendPage,
  applyRead,
  countsDiffer,
  detailOf,
  markRead,
  mergeRefresh,
  modelOf,
  newestShown,
  queryOf,
  restoreRead,
  seqOf,
  shownLine,
  worstOf,
} from "../alertsModel";

function listOf(rows: Alert[], options: { unread?: boolean; limit?: number } = {}): AlertsList {
  const matching = options.unread ? rows.filter((alert) => !alert.read) : rows;
  const items = matching.slice(0, options.limit ?? PAGE_SIZE);
  return { ...countsOf(rows), total: matching.length, next: matching.length > items.length ? (items[items.length - 1]?.id ?? null) : null, items };
}

const ready = () => modelOf(listOf(readyAlerts()), "all");

describe("the query", () => {
  it("asks for 50 to a page, unread only with the Unread filter, and the page before an id", () => {
    expect(queryOf("all")).toEqual({ unread: false, limit: 50 });
    expect(queryOf("unread")).toEqual({ unread: true, limit: 50 });
    expect(queryOf("all", "al_1045")).toEqual({ unread: false, limit: 50, before: "al_1045" });
    expect(seqOf("al_1047")).toBe(1047);
  });
});

describe("the model", () => {
  it("holds the list and the counts of the PC, with nothing selected and nothing new", () => {
    expect(ready()).toMatchObject({ filter: "all", unread: 5, total: 8, worst: "critical", newest: "al_1047", next: null, selected: null, fresh: [] });
    expect(ready().items).toHaveLength(8);
  });

  it("finds the worst severity among the unread alerts only", () => {
    expect(worstOf(readyAlerts())).toBe("critical");
    expect(worstOf(readyAlerts().filter((alert) => alert.severity !== "critical"))).toBe("warning");
    expect(worstOf(readyAlerts().map((alert) => ({ ...alert, read: true })))).toBeNull();
  });

  it("shows the selected alert in the detail, else the first, and says how many are shown", () => {
    expect(detailOf(ready())?.id).toBe("al_1047");
    expect(detailOf({ ...ready(), selected: "al_1046" })?.id).toBe("al_1046");
    expect(detailOf({ ...ready(), selected: "al_9999" })?.id).toBe("al_1047");
    expect(detailOf(modelOf(listOf([]), "all"))).toBeNull();
    expect(shownLine(modelOf(listOf(largeAlerts()), "all"))).toBe("Showing 50 of 240");
  });
});

describe("a read, shown before the PC answers", () => {
  it("turns one alert read and lowers the count; the worst follows what is left", () => {
    const { model, marked } = markRead(ready(), "al_1046", false);
    expect(marked).toEqual(["al_1046"]);
    expect(model.items.find((alert) => alert.id === "al_1046")?.read).toBe(true);
    expect(model).toMatchObject({ unread: 4, worst: "warning" });
  });

  it("changes nothing for an alert that is already read", () => {
    const model = ready();
    const result = markRead(model, "al_1042", false);
    expect(result.marked).toEqual([]);
    expect(result.model).toBe(model);
  });

  it("with through marks that alert and every older unread one, and keeps the newer unread ones", () => {
    const { model, marked } = markRead(ready(), "al_1045", true);
    expect(marked).toEqual(["al_1045", "al_1044", "al_1043"]);
    expect(model.items.filter((alert) => !alert.read).map((alert) => alert.id)).toEqual(["al_1047", "al_1046"]);
    expect(model).toMatchObject({ unread: 2, worst: "critical" });
  });

  it("with through on the newest id shown leaves nothing unread and no worst", () => {
    const model = ready();
    const { model: after } = markRead(model, newestShown(model) ?? "", true);
    expect(after).toMatchObject({ unread: 0, worst: null });
    expect(after.items.every((alert) => alert.read)).toBe(true);
  });

  it("puts the rows and the counts back when the PC refuses", () => {
    const model = ready();
    const before = { unread: model.unread, worst: model.worst };
    const { model: read, marked } = markRead(model, "al_1046", false);
    expect(restoreRead(read, marked, before)).toEqual(model);
  });

  it("takes the counts of the PC's answer as the truth", () => {
    const { model } = markRead(ready(), "al_1046", false);
    expect(applyRead(model, { marked: 1, unread: 4, worst: "info", newest: "al_1047" })).toMatchObject({ unread: 4, worst: "info" });
  });
});

describe("the next page", () => {
  it("joins the end of the list, once, and follows the counts of the PC but keeps the head's newest", () => {
    const rows = largeAlerts();
    const first = modelOf(listOf(rows), "all");
    expect(first.next).toBe(first.items[49]?.id);
    const page: AlertsList = { ...listOf(rows.slice(50)), unread: 120, worst: "warning", newest: "al_1600" };
    const joined = appendPage(first, page);
    expect(joined.items).toHaveLength(100);
    expect(joined.items.map((alert) => alert.id)).toEqual(rows.slice(0, 100).map((alert) => alert.id));
    expect(joined).toMatchObject({ unread: 120, worst: "warning", newest: first.newest });
    expect(appendPage(joined, page).items).toHaveLength(100);
  });
});

describe("a refresh", () => {
  it("replaces the head and keeps the older pages already loaded", () => {
    const rows = largeAlerts();
    const open = appendPage(modelOf(listOf(rows), "all"), listOf(rows.slice(50, 100)));
    const merged = mergeRefresh(open, listOf(rows), "all");
    expect(merged.items.map((alert) => alert.id)).toEqual(rows.slice(0, 100).map((alert) => alert.id));
    expect(merged.fresh).toEqual([]);
  });

  it("marks the alerts newer than the top of the open list as new, and keeps them marked", () => {
    const before = ready();
    const rows = [newAlert(1047), ...readyAlerts()];
    const merged = mergeRefresh(before, listOf(rows), "all");
    expect(merged.items[0]?.id).toBe("al_1048");
    expect(merged.fresh).toEqual(["al_1048"]);
    expect(merged).toMatchObject({ unread: 6, newest: "al_1048", total: 9 });
    expect(mergeRefresh(merged, listOf(rows), "all").fresh).toEqual(["al_1048"]);
  });

  it("keeps the selection while the alert is still there, and drops it when it is gone", () => {
    const selected = { ...ready(), selected: "al_1044" };
    expect(mergeRefresh(selected, listOf(readyAlerts()), "all").selected).toBe("al_1044");
    const without = readyAlerts().filter((alert) => alert.id !== "al_1044");
    expect(mergeRefresh(selected, listOf(without), "all").selected).toBeNull();
  });

  it("starts again for another filter, and with nothing loaded", () => {
    const unread = mergeRefresh(ready(), listOf(readyAlerts(), { unread: true }), "unread");
    expect(unread).toMatchObject({ filter: "unread", total: 5, fresh: [] });
    expect(mergeRefresh(null, listOf(readyAlerts()), "all").items).toHaveLength(8);
  });

  it("shows an empty answer as an empty list", () => {
    expect(mergeRefresh(ready(), listOf([]), "all")).toMatchObject({ items: [], total: 0, next: null, newest: null });
  });
});

describe("the poll's counts", () => {
  it("differ when there is a newer alert, or when alerts were read elsewhere, and not after a read of this screen", () => {
    const model = ready();
    expect(countsDiffer(model, countsOf(readyAlerts()))).toBe(false);
    expect(countsDiffer(model, countsOf([newAlert(1047), ...readyAlerts()]))).toBe(true);
    expect(countsDiffer(model, { unread: 3, worst: "critical", newest: "al_1047" })).toBe(true);
    const { model: read } = markRead(model, "al_1046", false);
    expect(countsDiffer(read, { unread: 4, worst: "warning", newest: "al_1047" })).toBe(false);
  });
});
