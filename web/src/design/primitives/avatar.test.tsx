import { render } from "@testing-library/react";
import { themes } from "../tokens/tokens";
import { AVATAR_TINTS, Avatar, hashOf, initialsOf, markOf, tintOf } from "./avatar";

// The tint of a name and its mark are the same for the same name, in every window and every theme.

describe("the default avatar of a name", () => {
  it("is the same for the same name, whatever its case or outer spaces", () => {
    expect(hashOf(" Chief of Staff ")).toBe(hashOf("chief of staff"));
    expect(markOf("Researcher")).toEqual(markOf("researcher"));
    expect(tintOf("Researcher")).toBe(tintOf("RESEARCHER"));
  });

  it("uses all six tints over a list of names", () => {
    const names = Array.from({ length: 60 }, (_, at) => `Agent ${at}`);
    expect(new Set(names.map(tintOf)).size).toBe(AVATAR_TINTS);
  });

  it("makes different marks for different names", () => {
    const marks = new Set(["Researcher", "Backtester", "Risk watcher", "Chief of staff", "Quant 10"].map((name) => JSON.stringify(markOf(name))));
    expect(marks.size).toBeGreaterThan(3);
  });

  it("draws a mark of four shapes, and no initials, in a rounded square", () => {
    const { container } = render(<Avatar name="Backtester" size={28} />);
    const avatar = container.firstElementChild as HTMLElement;
    expect(avatar).toHaveAttribute("data-size", "28");
    expect(avatar).toHaveAttribute("aria-hidden", "true");
    expect(avatar.querySelectorAll("svg path")).toHaveLength(4);
    expect(avatar).toHaveTextContent("");
  });

  it("is announced by its label with its state, when it has one", () => {
    const { getByRole } = render(<Avatar name="Risk watcher" label="Risk watcher" status="off" />);
    expect(getByRole("img", { name: "Risk watcher, Off" })).toBeInTheDocument();
  });

  it("shows the picture it is given instead of the mark", () => {
    const { container } = render(<Avatar name="Backtester" src="data:image/png;base64,AAAA" />);
    expect(container.querySelector("img")).toHaveAttribute("src", "data:image/png;base64,AAAA");
    expect(container.querySelector("svg")).toBeNull();
  });

  it("takes the initials of two words or the first two letters of one", () => {
    expect(initialsOf("Chief of staff")).toBe("CO");
    expect(initialsOf("Researcher")).toBe("RE");
    expect(initialsOf("")).toBe("");
  });
});

// The mark is the series colour with 30% of the text colour, on a tint of the series (20% of it in the surface): 3:1
// at least, in both themes.
function channel(hex: string, at: number): number {
  return Number.parseInt(hex.slice(1 + at * 2, 3 + at * 2), 16);
}

function luminance(rgb: number[]): number {
  const [r = 0, g = 0, b = 0] = rgb.map((value) => {
    const unit = value / 255;
    return unit <= 0.03928 ? unit / 12.92 : ((unit + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

describe("the contrast of the mark on its tint", () => {
  for (const [name, theme] of Object.entries(themes)) {
    it.each(["s1", "s2", "s3", "s4", "s5", "s6"] as const)(`is 3:1 or more for ${name} %s`, (series) => {
      const base = theme.chart[series];
      const surface = theme.bg.surface;
      const text = theme.text.default;
      const tint = [0, 1, 2].map((at) => channel(base, at) * 0.2 + channel(surface, at) * 0.8);
      const a = luminance([0, 1, 2].map((at) => channel(base, at) * 0.7 + channel(text, at) * 0.3));
      const b = luminance(tint);
      const ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
      expect(ratio).toBeGreaterThanOrEqual(3);
    });
  }
});
