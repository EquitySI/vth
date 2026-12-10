import type { HarnessInfo } from "../../../api/types";
import { harnessItems, isReady, pickHarness } from "../harness";

const info = (name: string, overrides: Partial<HarnessInfo> = {}): HarnessInfo => ({
  name,
  display_name: name,
  status: "ready",
  detected: true,
  path: null,
  version: null,
  enabled: true,
  default_model: "default",
  extra_args: [],
  ...overrides,
});

describe("the harnesses the phone can send to", () => {
  it("counts a harness ready only when it is detected, enabled and ready", () => {
    expect(isReady(info("claude"))).toBe(true);
    expect(isReady(info("codex", { status: "not_detected", detected: false }))).toBe(false);
    expect(isReady(info("gemini", { enabled: false }))).toBe(false);
    expect(isReady(info("agy", { status: "planned" }))).toBe(false);
  });

  it("picks the last one used while it is ready, else the first ready one, else none", () => {
    const all = [info("codex", { status: "not_detected", detected: false }), info("claude"), info("gemini")];

    expect(pickHarness(all, "gemini")).toBe("gemini");
    expect(pickHarness(all, "codex")).toBe("claude");
    expect(pickHarness(all, null)).toBe("claude");
    expect(pickHarness([all[0] as HarnessInfo], null)).toBeNull();
  });

  it("reads the items of an answer, and none from anything else", () => {
    expect(harnessItems({ items: [info("claude")] })).toHaveLength(1);
    expect(harnessItems(null)).toEqual([]);
    expect(harnessItems({ items: "x" })).toEqual([]);
  });
});
