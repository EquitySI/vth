import { describe, expect, it } from "vitest";
import indexHtml from "../../../index.html?raw";

// SH-10: the first paint of index.html has the shape of the shell it is replaced by: the PC's figures strip, and below
// 1 024 px the app's colours, its side rail (700 to 1 023 px) and its bottom tab bar (below 700 px), inside the safe area.

const page = new DOMParser().parseFromString(indexHtml, "text/html");
const style = [...page.querySelectorAll("style")].map((element) => element.textContent ?? "").join("\n");
const boot = () => page.getElementById("boot");

describe("the boot placeholder", () => {
  it("reaches under the notch, so the safe-area insets apply", () => {
    expect(page.querySelector("meta[name='viewport']")?.getAttribute("content")).toContain("viewport-fit=cover");
    expect(style).toContain("env(safe-area-inset-bottom");
  });

  it("draws the figures strip of Home", () => {
    expect(boot()?.querySelectorAll(".figures > i")).toHaveLength(4);
  });

  it("draws the app's rail and tab bar, each shown at its own width", () => {
    expect(boot()?.querySelectorAll(".rail > i")).toHaveLength(4);
    expect(boot()?.querySelectorAll(".tabs > i")).toHaveLength(4);
    // Arrange stands at the foot of the rail.
    expect(style).toMatch(/@media \(max-width: 1023px\)[^@]*\.rail i\.foot \{ margin-top: auto; \}/);
    expect(style).toMatch(/@media \(max-width: 1023px\)[^@]*\.rail/);
    expect(style).toMatch(/@media \(max-width: 699px\)[^@]*\.tabs/);
  });

  it("takes the app's colours below 1 024 px", () => {
    expect(style).toMatch(/@media \(max-width: 1023px\)[^@]*--bg: #f2f2f5/);
    expect(style).toMatch(/@media \(max-width: 1023px\) and \(prefers-color-scheme: dark\)[^@]*--bg: #0b0b0c/);
  });
});
