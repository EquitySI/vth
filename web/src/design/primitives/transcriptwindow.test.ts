import { describe, expect, it } from "vitest";
import { WINDOW_SIZE, nearEnd, windowOf } from "./transcriptwindow";

describe("the window of a long transcript", () => {
  it("draws everything while the chat is short", () => {
    expect(windowOf(0, 0)).toEqual({ from: 0, hidden: 0, step: 0 });
    expect(windowOf(WINDOW_SIZE, 0)).toEqual({ from: 0, hidden: 0, step: 0 });
  });

  it("draws the newest rows only, and says how many earlier ones wait", () => {
    expect(windowOf(240, 0)).toEqual({ from: 180, hidden: 180, step: 60 });
  });

  it("reveals one step more each time, and the last step is what is left", () => {
    expect(windowOf(240, 60)).toEqual({ from: 120, hidden: 120, step: 60 });
    expect(windowOf(240, 180)).toEqual({ from: 0, hidden: 0, step: 0 });
    expect(windowOf(100, 0)).toEqual({ from: 40, hidden: 40, step: 40 });
  });

  it("never goes below the first row nor reveals a negative amount", () => {
    expect(windowOf(70, 500).from).toBe(0);
    expect(windowOf(70, -5).from).toBe(10);
    expect(windowOf(10, 0, 0).from).toBe(9);
  });

  it("follows the end while the reader is within the slack of it", () => {
    expect(nearEnd(1_000, 552, 400)).toBe(true);
    expect(nearEnd(1_000, 500, 400)).toBe(false);
    expect(nearEnd(1_000, 600, 400)).toBe(true);
    expect(nearEnd(300, 0, 400)).toBe(true);
  });
});
