import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { StatusChip } from ".";

// The reason popover of a chip is a layer (layers.ts): one Escape handling for every popup, not a listener of its own.

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function open() {
  render(<StatusChip label="Failed" tone="danger" reason="The broker refused the key." reasonTitle="Why it failed" />);
  const chip = screen.getByRole("button", { name: "Failed. Why" });
  fireEvent.click(chip);
  return chip;
}

describe("the status chip's reason popover", () => {
  it("adds no keydown listener of its own: Escape is the layer's", () => {
    const add = vi.spyOn(document, "addEventListener");
    open();
    const keys = add.mock.calls.filter(([type]) => type === "keydown");
    // The layer listens once, in the capture phase, for every popup on the page.
    expect(keys.every(([, , options]) => options === true)).toBe(true);
  });

  it("closes on Escape once, hands the key to nothing behind it and returns the focus to the chip", () => {
    const chip = open();
    expect(screen.getByRole("dialog", { name: "Why it failed" })).toBeInTheDocument();
    const behind = vi.fn();
    document.addEventListener("keydown", behind);
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    document.removeEventListener("keydown", behind);
    expect(screen.queryByRole("dialog", { name: "Why it failed" })).not.toBeInTheDocument();
    expect(behind).not.toHaveBeenCalled();
    expect(chip).toHaveFocus();
  });

  it("closes on a press outside", () => {
    open();
    fireEvent.pointerDown(document.body);
    expect(screen.queryByRole("dialog", { name: "Why it failed" })).not.toBeInTheDocument();
  });
});
