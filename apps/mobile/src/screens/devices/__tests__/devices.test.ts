import { NAME_MAX, nameProblem } from "../devices";

describe("the name of a device", () => {
  it("is 1 to 64 characters after trimming, with no control character", () => {
    expect(NAME_MAX).toBe(64);
    expect(nameProblem("Alex's phone")).toBeNull();
    expect(nameProblem("  ")).toMatch(/Type a name/);
    expect(nameProblem("x".repeat(64))).toBeNull();
    expect(nameProblem("x".repeat(65))).toMatch(/at most 64/);
    expect(nameProblem("bad\u0007name")).toMatch(/control/);
    expect(nameProblem("هاتف أحمد")).toBeNull();
  });
});
