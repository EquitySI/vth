import { readingAt } from "../data";
import { pointerTime } from "../pointer";
import { indexAtShare, nearestIndex, onOrBefore, stepCell, stepPoint } from "../scrub";

describe("stepPoint", () => {
  it("starts at an end and steps inside the range", () => {
    expect(stepPoint("ArrowRight", null, 5)).toBe(0);
    expect(stepPoint("ArrowLeft", null, 5)).toBe(4);
    expect(stepPoint("ArrowRight", 4, 5)).toBe(4);
    expect(stepPoint("ArrowLeft", 3, 5)).toBe(2);
    expect(stepPoint("Home", 3, 5)).toBe(0);
    expect(stepPoint("End", 0, 5)).toBe(4);
    expect(stepPoint("PageUp", 0, 100)).toBe(10);
    expect(stepPoint("PageDown", 5, 100)).toBe(0);
  });

  it("puts a readout away on Escape, and leaves Escape alone when there is none", () => {
    expect(stepPoint("Escape", 2, 5)).toBeNull();
    expect(stepPoint("Escape", null, 5)).toBeUndefined();
    expect(stepPoint("a", 2, 5)).toBeUndefined();
    expect(stepPoint("ArrowRight", null, 0)).toBeUndefined();
  });
});

describe("stepCell", () => {
  it("starts on the first pair and stays inside the grid", () => {
    expect(stepCell("ArrowDown", null, 3)).toEqual({ row: 0, column: 1 });
    expect(stepCell("ArrowDown", { row: 2, column: 1 }, 3)).toEqual({ row: 2, column: 1 });
    expect(stepCell("ArrowRight", { row: 0, column: 1 }, 3)).toEqual({ row: 0, column: 2 });
    expect(stepCell("Home", { row: 1, column: 2 }, 3)).toEqual({ row: 1, column: 0 });
    expect(stepCell("End", { row: 1, column: 0 }, 3)).toEqual({ row: 1, column: 2 });
    expect(stepCell("Escape", { row: 1, column: 0 }, 3)).toBeNull();
    expect(stepCell("Escape", null, 3)).toBeUndefined();
    expect(stepCell("ArrowUp", null, 0)).toBeUndefined();
  });
});

describe("lookups", () => {
  it("finds the nearest time", () => {
    expect(nearestIndex([10, 20, 30], 0)).toBe(0);
    expect(nearestIndex([10, 20, 30], 24)).toBe(1);
    expect(nearestIndex([10, 20, 30], 26)).toBe(2);
    expect(nearestIndex([10, 20, 30], 99)).toBe(2);
    expect(indexAtShare(0.5, 5)).toBe(2);
    expect(indexAtShare(2, 5)).toBe(4);
  });

  it("gives a series' value only inside its own span, and says why there is none", () => {
    const points = [{ t: 10, v: 1 }, { t: 20, v: null, reason: "market closed" }, { t: 30, v: 3, last: 39, bars: 10 }];
    expect(onOrBefore(points, 15)).toBe(0);
    expect(onOrBefore(points, 30)).toBe(2);
    const at = (t: number) => readingAt({ points }, t);
    expect(at(15)).toMatchObject({ point: { v: 1 }, reason: null });
    expect(at(20).reason).toBe("market closed");
    expect(at(39)).toMatchObject({ point: { v: 3 }, reason: null });
    expect(at(5)).toEqual({ point: undefined, reason: "no bar" });
    expect(at(40)).toEqual({ point: undefined, reason: "no bar" });
    expect(readingAt({ points: [], missing: "not traded yet" }, 1).reason).toBe("not traded yet");
  });
});

const plain = (lines: string[]) => lines.map((line) => line.replaceAll("\u00a0", " "));

describe("the time of a point", () => {
  it("is the local time with its zone, then UTC", () => {
    expect(plain(pointerTime(Date.parse("2026-12-10T08:00:00Z")))).toEqual(["10 Dec 2026 15:00 ICT", "08:00 UTC"]);
  });

  it("names the UTC day when it is not the local day", () => {
    expect(plain(pointerTime(Date.parse("2026-12-09T20:30:00Z")))).toEqual(["10 Dec 2026 03:30 ICT", "9 Dec 2026 20:30 UTC"]);
  });

  it("gives a bucket's first and last time and its number of bars", () => {
    const t = Date.parse("2024-02-12T08:00:00Z");
    expect(plain(pointerTime(t, Date.parse("2024-02-12T15:00:00Z"), 8))).toEqual([
      "12 Feb 2024 15:00 to 22:00 ICT",
      "08:00 to 15:00 UTC",
      "8 bars",
    ]);
    expect(plain(pointerTime(t, Date.parse("2024-02-14T08:00:00Z"), 1200))).toEqual([
      "12 Feb 2024 15:00 to 14 Feb 2024 15:00 ICT",
      "08:00 to 14 Feb 2024 08:00 UTC",
      "1,200 bars",
    ]);
    expect(plain(pointerTime(t, t, 1))).toEqual(["12 Feb 2024 15:00 ICT", "08:00 UTC", "1 bar"]);
  });
});
