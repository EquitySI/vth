import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Palette } from "./palette";

// The Command palette closes as every layer does (SH-23): a press on the scrim, and Escape as the top layer. Its options
// are the menu's items (SH-26): the same class, so the same height, radius, hover and selected look.

afterEach(cleanup);

function draw(onClose = vi.fn()) {
  render(
    <Palette
      label="Command palette"
      query=""
      onQuery={() => undefined}
      groups={[{ id: "go", label: "Go to", options: [{ id: "home", label: "Home" }] }]}
      selected="home"
      onSelect={() => undefined}
      onRun={() => undefined}
      onMove={() => undefined}
      onRunSelected={() => undefined}
      onClose={onClose}
      empty="Nothing"
      hints={[]}
    />,
  );
  return onClose;
}

describe("the palette's dismissal (SH-23)", () => {
  it("closes on a press of the scrim, not on a press inside the dialog", () => {
    const onClose = draw();
    const dialog = screen.getByRole("dialog", { name: "Command palette" });
    fireEvent.pointerDown(dialog);
    fireEvent.click(dialog);
    expect(onClose).not.toHaveBeenCalled();
    const scrim = dialog.parentElement as HTMLElement;
    fireEvent.pointerDown(scrim);
    fireEvent.click(scrim);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("closes on Escape", () => {
    const onClose = draw();
    fireEvent.keyDown(screen.getByRole("combobox"), { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

describe("the palette's options (SH-26)", () => {
  it("are drawn with the menu's item class", () => {
    draw();
    const option = screen.getByRole("option", { name: /Home/ });
    expect(option.className).toMatch(/item/);
  });
});
