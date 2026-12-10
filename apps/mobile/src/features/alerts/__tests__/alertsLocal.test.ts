import { alertsReducer, initialLocal } from "../alertsLocal";

describe("what the Alerts screen keeps beside the list", () => {
  it("starts with the filter it is given and nothing said", () => {
    expect(initialLocal()).toEqual({
      filter: "all",
      failed: null,
      markingAll: false,
      markAllFailed: null,
      cleared: null,
      replaced: null,
      loadingMore: false,
      moreFailed: false,
    });
    expect(initialLocal("unread").filter).toBe("unread");
  });

  it("forgets what was said when the filter changes", () => {
    const said = alertsReducer(initialLocal(), { type: "readFailed", id: "al_1046", message: "Cannot reach the server." });
    expect(alertsReducer(said, { type: "filter", filter: "unread" })).toEqual(initialLocal("unread"));
  });

  it("remembers the last read the PC refused, and clears it when the next read starts", () => {
    const failed = alertsReducer(initialLocal(), { type: "readFailed", id: "al_1046", message: "Cannot reach the server." });
    expect(failed.failed).toEqual({ id: "al_1046", message: "Cannot reach the server." });
    expect(alertsReducer(failed, { type: "readStarted" }).failed).toBeNull();
  });

  it("tells a replaced alert apart from a refused read: one at a time", () => {
    const failed = alertsReducer(initialLocal(), { type: "readFailed", id: "al_1046", message: "x" });
    const replaced = alertsReducer(failed, { type: "replaced", id: "al_1044" });
    expect(replaced).toMatchObject({ replaced: "al_1044", failed: null });
    expect(alertsReducer(replaced, { type: "readFailed", id: "al_1046", message: "x" }).replaced).toBeNull();
  });

  it("goes through Mark all read: busy, then how many it cleared, or why it failed", () => {
    const busy = alertsReducer(initialLocal(), { type: "markAllStarted" });
    expect(busy.markingAll).toBe(true);
    expect(alertsReducer(busy, { type: "markAllDone", cleared: 5 })).toMatchObject({ markingAll: false, cleared: 5 });
    expect(alertsReducer(busy, { type: "markAllFailed", message: "Cannot reach the server." })).toMatchObject({
      markingAll: false,
      markAllFailed: "Cannot reach the server.",
    });
    expect(alertsReducer(alertsReducer(busy, { type: "markAllFailed", message: "x" }), { type: "markAllStarted" }).markAllFailed).toBeNull();
  });

  it("loads the next page: busy, done, or failed with the way to try again", () => {
    const busy = alertsReducer(initialLocal(), { type: "moreStarted" });
    expect(busy.loadingMore).toBe(true);
    expect(alertsReducer(busy, { type: "moreDone" }).loadingMore).toBe(false);
    expect(alertsReducer(busy, { type: "moreFailed" })).toMatchObject({ loadingMore: false, moreFailed: true });
    expect(alertsReducer(alertsReducer(busy, { type: "moreFailed" }), { type: "moreStarted" }).moreFailed).toBe(false);
  });
});
