import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { PROVIDER_IDS, PROVIDER_INITIALS } from "../contract/providers";
import { HarnessBadge, HarnessBadgeSheet } from ".";

afterEach(cleanup);

describe("the harness badge", () => {
  it("draws the initials of each of the nine harnesses, with its own hue", () => {
    const { container } = render(<HarnessBadgeSheet />);
    for (const id of PROVIDER_IDS) {
      expect(container.querySelector(`[data-harness="${id}"]`)?.getAttribute("data-initials")).toBe(PROVIDER_INITIALS[id]);
    }
    expect(new Set(Object.values(PROVIDER_INITIALS)).size).toBe(9);
  });

  it("takes the chat's name for agy", () => {
    const { container } = render(<HarnessBadge harness="antigravity" />);
    expect(container.querySelector("[data-harness='agy']")?.getAttribute("data-initials")).toBe("AG");
  });

  it("is hidden from a screen reader beside its name, and named when it stands alone", () => {
    const { rerender } = render(<HarnessBadge harness="claude" />);
    expect(screen.queryByRole("img")).toBeNull();
    rerender(<HarnessBadge harness="claude" label="claude, ready" />);
    expect(screen.getByRole("img", { name: "claude, ready" })).toBeInTheDocument();
  });
});
