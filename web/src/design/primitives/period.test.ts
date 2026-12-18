import { describe, expect, it } from "vitest";
import { addDays, dayStart, inPeriod, monthWeeks, periodLabel, periodOf, periodOfAddress, periodSentence, periodWindow, periodWords, rangeProblems, widerPeriod, withPeriod } from "./period";

const q = (text: string) => new URLSearchParams(text);
const NOW = Date.parse("2026-12-06T10:00:00Z");
const LIMITS = { today: "2026-12-06", earliest: "2026-11-20" };

describe("the period of an address", () => {
  it("reads the quick ranges and the custom one, and the default for anything else", () => {
    expect(periodOf(q(""))).toEqual({ kind: "quick", id: "7d" });
    for (const id of ["7d", "30d", "90d", "180d", "all"]) {
      expect(periodOf(q(`period=${id}`))).toEqual({ kind: "quick", id });
    }
    expect(periodOf(q("period=custom&from=2026-11-12&to=2026-12-05"))).toEqual({ kind: "custom", from: "2026-11-12", to: "2026-12-05" });
    expect(periodOf(q("period=custom&from=2026-12-05&to=2026-11-12"))).toEqual({ kind: "quick", id: "7d" });
    expect(periodOf(q("period=custom&from=2026-02-30&to=2026-03-01"))).toEqual({ kind: "quick", id: "7d" });
    expect(periodOf(q("period=forever"))).toEqual({ kind: "quick", id: "7d" });
  });

  it("writes nothing for the default and keeps the rest of the address", () => {
    expect(withPeriod("/research/runs?state=failed&page=3#top", { kind: "quick", id: "30d" })).toBe("/research/runs?state=failed&page=3&period=30d#top");
    expect(withPeriod("/research/runs?period=30d&state=failed", { kind: "quick", id: "7d" })).toBe("/research/runs?state=failed");
    expect(withPeriod("/research/runs?period=30d&page=3", { kind: "quick", id: "all" }, ["page"])).toBe("/research/runs?period=all");
    expect(withPeriod("/research/summary?period=30d", { kind: "custom", from: "2026-11-12", to: "2026-12-05" })).toBe("/research/summary?period=custom&from=2026-11-12&to=2026-12-05");
    expect(periodOfAddress("/research/runs?period=90d&x=1")).toEqual({ kind: "quick", id: "90d" });
  });

  it("says the period in words", () => {
    expect(periodLabel({ kind: "quick", id: "180d" })).toBe("Last 180 days");
    expect(periodLabel({ kind: "quick", id: "all" })).toBe("All time");
    expect(periodLabel({ kind: "custom", from: "2026-11-12", to: "2026-12-16" })).toBe("12 Nov 2026 - 16 Dec 2026");
    expect(periodWords({ kind: "quick", id: "7d" })).toBe("last 7 days");
    expect(periodWords({ kind: "custom", from: "2026-11-12", to: "2026-12-16" })).toBe("12 Nov 2026 - 16 Dec 2026");
    expect(periodSentence({ kind: "custom", from: "2026-11-12", to: "2026-12-16" })).toBe("range 12 Nov 2026 - 16 Dec 2026");
    expect(periodSentence({ kind: "quick", id: "7d" })).toBe("last 7 days");
  });
});

describe("the window of a period", () => {
  it("counts a quick range back from now and holds the two days of a custom one whole", () => {
    expect(inPeriod({ kind: "quick", id: "7d" }, "2026-11-29T10:00:00Z", NOW)).toBe(true);
    expect(inPeriod({ kind: "quick", id: "7d" }, "2026-11-29T09:59:00Z", NOW)).toBe(false);
    expect(inPeriod({ kind: "quick", id: "all" }, "2020-01-01T00:00:00Z", NOW)).toBe(true);
    const custom = { kind: "custom", from: "2026-11-29", to: "2026-12-03" } as const;
    expect(inPeriod(custom, "2026-11-29T00:00:00Z", NOW)).toBe(true);
    expect(inPeriod(custom, "2026-12-03T23:59:59Z", NOW)).toBe(true);
    expect(inPeriod(custom, "2026-12-04T00:00:00Z", NOW)).toBe(false);
    expect(periodWindow({ kind: "quick", id: "all" }, NOW).from).toBeNull();
  });

  it("widens to the next range, and a custom one to the first range that holds it", () => {
    expect(widerPeriod({ kind: "quick", id: "7d" }, NOW)).toEqual({ kind: "quick", id: "30d" });
    expect(widerPeriod({ kind: "quick", id: "180d" }, NOW)).toEqual({ kind: "quick", id: "all" });
    expect(widerPeriod({ kind: "quick", id: "all" }, NOW)).toBeNull();
    expect(widerPeriod({ kind: "custom", from: "2026-11-20", to: "2026-11-20" }, NOW)).toEqual({ kind: "quick", id: "30d" });
  });
});

describe("a typed range", () => {
  it("is fine inside the data's days and today", () => {
    expect(rangeProblems("2026-11-20", "2026-12-06", LIMITS)).toEqual({ from: null, to: null });
  });

  it("names To before From, a day in the future and a start before the first run", () => {
    expect(rangeProblems("2026-12-03", "2026-12-01", LIMITS).to).toMatch(/before From/);
    expect(rangeProblems("2026-12-01", "2026-12-09", LIMITS).to).toMatch(/future/);
    expect(rangeProblems("2026-12-08", "2026-12-09", LIMITS).from).toMatch(/future/);
    expect(rangeProblems("2026-11-01", "2026-12-01", LIMITS).from).toMatch(/before the first run/);
  });

  it("names a text that is not a day", () => {
    expect(rangeProblems("12/03/2026", "2026-12-01", LIMITS).from).toMatch(/YYYY-MM-DD/);
    expect(rangeProblems("2026-12-01", "2026-02-30", LIMITS).to).toMatch(/YYYY-MM-DD/);
    expect(dayStart("2026-02-30")).toBeNull();
  });
});

describe("the month grid", () => {
  it("is whole weeks, Monday first", () => {
    const weeks = monthWeeks(2026, 11);
    expect(weeks.every((week) => week.length === 7)).toBe(true);
    expect(weeks[0]?.[0]).toBe("2026-11-30");
    expect(weeks.flat()).toContain("2026-12-31");
    expect(addDays("2026-12-31", 1)).toBe("2027-01-01");
  });
});
