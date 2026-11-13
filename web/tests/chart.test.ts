import { describe, expect, it } from "vitest";
import { toLine } from "../src/components/Chart";

describe("toLine", () => {
  it("drops nulls and duplicate or backwards times (the chart rejects them)", () => {
    const out = toLine(
      ["2024-01-01T00:00:00Z", "2024-01-01T00:00:00Z", "2024-01-01T01:00:00Z", "2024-01-01T00:30:00Z", "2024-01-01T02:00:00Z"],
      [1, 2, null, 4, 5],
    );
    expect(out.map((p) => p.value)).toEqual([1, 4, 5]);
  });
});
