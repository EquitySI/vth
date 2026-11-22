import {
  buildAreaPath,
  buildLinePath,
  computeXScale,
  computeYScale,
  findNearestIndex,
  reducePoints,
} from "../chart";

describe("Chart Math and Path Utilities (Spec 30 Section 6.10.4)", () => {
  describe("computeYScale", () => {
    it("scales standard values with 5% padding", () => {
      const height = 100;
      const values = [100, 200];
      const { min, max, scale } = computeYScale(values, height, 0.05);

      // range = 100, pad = 5, min = 95, max = 205
      expect(min).toBe(95);
      expect(max).toBe(205);

      // In SVG: max -> 0, min -> height
      expect(scale(205)).toBeCloseTo(0);
      expect(scale(95)).toBeCloseTo(height);
      expect(scale(150)).toBeCloseTo(50);
    });

    it("handles single-point series and all-equal non-zero values with ±1%", () => {
      const height = 100;
      const values = [500];
      const { min, max, scale } = computeYScale(values, height);

      // pad = 500 * 0.01 = 5
      expect(min).toBe(495);
      expect(max).toBe(505);
      expect(scale(500)).toBeCloseTo(50);

      const allEqual = [500, 500, 500];
      const resEqual = computeYScale(allEqual, height);
      expect(resEqual.min).toBe(495);
      expect(resEqual.max).toBe(505);
    });

    it("handles all-equal zero values with ±1", () => {
      const height = 100;
      const values = [0, 0, 0];
      const { min, max, scale } = computeYScale(values, height);

      expect(min).toBe(-1);
      expect(max).toBe(1);
      expect(scale(0)).toBeCloseTo(50);
    });

    it("handles empty or all-null arrays gracefully", () => {
      const { min, max, scale } = computeYScale([], 100);
      expect(min).toBe(0);
      expect(max).toBe(1);
      expect(scale(null)).toBe(50);
    });
  });

  describe("reducePoints", () => {
    it("returns points unchanged if length <= maxPoints", () => {
      const pts = [10, 20, 30];
      expect(reducePoints(pts, 10)).toEqual(pts);
    });

    it("returns points unchanged if maxPoints < 4", () => {
      const pts = [10, 20, 30, 40, 50, 60];
      expect(reducePoints(pts, 3)).toEqual(pts);
    });

    it("keeps first, last, min, and max of each bucket", () => {
      // 1 bucket of 12 elements (maxPoints = 4 -> 1 bucket)
      // indices: 0..11
      const points = [
        { id: 0, val: 50 },  // first
        { id: 1, val: 100 }, // max
        { id: 2, val: 60 },
        { id: 3, val: 10 },  // min
        { id: 4, val: 70 },
        { id: 5, val: 80 },
        { id: 6, val: 90 },
        { id: 7, val: 40 },
        { id: 8, val: 30 },
        { id: 9, val: 25 },
        { id: 10, val: 35 },
        { id: 11, val: 55 }, // last
      ];

      const reduced = reducePoints(points, 4, (p) => p.val);
      const reducedIds = reduced.map((p) => p.id);

      // Must include first (0), max (1), min (3), last (11)
      expect(reducedIds).toContain(0);
      expect(reducedIds).toContain(1);
      expect(reducedIds).toContain(3);
      expect(reducedIds).toContain(11);
      expect(reduced.length).toBeLessThanOrEqual(4);

      // Chronological order preserved
      for (let i = 1; i < reduced.length; i++) {
        expect(reduced[i].id).toBeGreaterThan(reduced[i - 1].id);
      }
    });

    it("handles multi-bucket reduction preserving bucket extrema", () => {
      // 20 items, maxPoints = 8 -> 2 buckets of 10 items
      const points = Array.from({ length: 20 }, (_, i) => ({
        id: i,
        val: i % 2 === 0 ? i * 10 : -i * 5,
      }));

      const reduced = reducePoints(points, 8, (p) => p.val);
      expect(reduced.length).toBeLessThanOrEqual(8);
      // Bucket 1 first (0) and Bucket 2 last (19) must be present
      expect(reduced.map((p) => p.id)).toContain(0);
      expect(reduced.map((p) => p.id)).toContain(19);
    });
  });

  describe("computeXScale & findNearestIndex", () => {
    const timestamps = [
      "2024-01-01T00:00:00Z",
      "2024-01-01T06:00:00Z",
      "2024-01-01T12:00:00Z",
      "2024-01-01T18:00:00Z",
      "2024-01-02T00:00:00Z",
    ];
    const width = 200;

    it("computes proportional x positions", () => {
      const { scale } = computeXScale(timestamps, width);
      expect(scale(timestamps[0])).toBeCloseTo(0);
      expect(scale(timestamps[2])).toBeCloseTo(100);
      expect(scale(timestamps[4])).toBeCloseTo(200);
    });

    it("scrub maps an x to the nearest index", () => {
      expect(findNearestIndex(0, timestamps, width)).toBe(0);
      expect(findNearestIndex(40, timestamps, width)).toBe(1);
      expect(findNearestIndex(100, timestamps, width)).toBe(2);
      expect(findNearestIndex(160, timestamps, width)).toBe(3);
      expect(findNearestIndex(200, timestamps, width)).toBe(4);
    });

    it("handles single-point series", () => {
      const single = [timestamps[0]];
      const { scale } = computeXScale(single, width);
      expect(scale(single[0])).toBe(width / 2);
      expect(findNearestIndex(50, single, width)).toBe(0);
    });
  });

  describe("Path generation", () => {
    it("builds line path and breaks on null values", () => {
      const points = [
        { x: 0, y: 10 },
        { x: 10, y: 20 },
        { x: 20, y: null }, // break
        { x: 30, y: 30 },
        { x: 40, y: 40 },
      ];

      const path = buildLinePath(points);
      expect(path).toBe("M 0.00 10.00 L 10.00 20.00M 30.00 30.00 L 40.00 40.00");
    });

    it("builds area path closed to zeroY", () => {
      const points = [
        { x: 0, y: -10 },
        { x: 20, y: -20 },
      ];
      const zeroY = 0;
      const path = buildAreaPath(points, zeroY);
      expect(path).toContain("M 0.00 0.00 L 0.00 -10.00 L 20.00 -20.00 L 20.00 0.00 L 0.00 0.00 Z");
    });
  });
});
