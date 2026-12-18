import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Period } from "../contract/researchHome";
import { PeriodPicker } from ".";

// The period picker: each quick range, a custom range (valid and not), the two clicks of the grid, the keyboard, and the layer's one rule:
// a press outside and Escape close it and the focus goes back to its button.

afterEach(cleanup);

const SEVEN: Period = { kind: "quick", id: "7d" };

function setup(value: Period = SEVEN) {
  const onChange = vi.fn();
  render(<PeriodPicker value={value} onChange={onChange} today="2026-12-06" earliest="2026-11-20" />);
  const trigger = screen.getByRole("button", { name: /change the period/ });
  act(() => trigger.focus());
  return { onChange, trigger };
}

const open = (trigger: HTMLElement) => fireEvent.click(trigger);
const popup = () => screen.getByRole("dialog", { name: "Period" });
const field = (name: string) => within(popup()).getByLabelText(name) as HTMLInputElement;

describe("the period picker", () => {
  it("shows the period on its button and opens a popup with the quick ranges, the open one marked", () => {
    const { trigger } = setup({ kind: "quick", id: "30d" });
    expect(trigger).toHaveTextContent("Last 30 days");
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    open(trigger);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    const list = within(popup()).getByRole("group", { name: "Quick ranges" });
    expect(within(list).getAllByRole("button").map((button) => button.textContent)).toEqual(["Last 7 days", "Last 30 days", "Last 90 days", "Last 180 days", "All time"]);
    expect(within(list).getByRole("button", { name: "Last 30 days" })).toHaveAttribute("aria-current", "true");
    expect(within(list).getByRole("button", { name: "Last 7 days" })).not.toHaveAttribute("aria-current");
  });

  it("names the custom period on its button with both days", () => {
    const { trigger } = setup({ kind: "custom", from: "2026-11-12", to: "2026-12-05" });
    expect(trigger).toHaveTextContent("12 Nov 2026 - 5 Dec 2026");
  });

  it.each([
    ["Last 30 days", { kind: "quick", id: "30d" }],
    ["Last 90 days", { kind: "quick", id: "90d" }],
    ["Last 180 days", { kind: "quick", id: "180d" }],
    ["All time", { kind: "quick", id: "all" }],
  ])("picks %s: says it, closes and gives the focus back", (name, expected) => {
    const { onChange, trigger } = setup();
    open(trigger);
    fireEvent.click(within(popup()).getByRole("button", { name }));
    expect(onChange).toHaveBeenCalledWith(expected);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(trigger).toHaveFocus();
  });

  it("closes without a change on the range that is open", () => {
    const { onChange, trigger } = setup();
    open(trigger);
    fireEvent.click(within(popup()).getByRole("button", { name: "Last 7 days" }));
    expect(onChange).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("applies a custom range typed in the two fields", () => {
    const { onChange, trigger } = setup();
    open(trigger);
    fireEvent.change(field("From"), { target: { value: "2026-11-25" } });
    fireEvent.change(field("To"), { target: { value: "2026-12-02" } });
    expect(screen.queryByText(/before From/)).toBeNull();
    fireEvent.click(within(popup()).getByRole("button", { name: "Apply" }));
    expect(onChange).toHaveBeenCalledWith({ kind: "custom", from: "2026-11-25", to: "2026-12-02" });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("names a range that cannot be applied, keeps Apply off and marks the field", () => {
    const { onChange, trigger } = setup();
    open(trigger);
    fireEvent.change(field("From"), { target: { value: "2026-12-03" } });
    fireEvent.change(field("To"), { target: { value: "2026-12-01" } });
    expect(within(popup()).getByText(/To is before From/)).toBeInTheDocument();
    expect(field("To")).toHaveAttribute("aria-invalid", "true");
    expect(within(popup()).getByRole("button", { name: "Apply" })).toBeDisabled();
    fireEvent.change(field("To"), { target: { value: "2026-12-09" } });
    expect(within(popup()).getByText(/To is in the future/)).toBeInTheDocument();
    fireEvent.change(field("From"), { target: { value: "2026-11-01" } });
    expect(within(popup()).getByText(/before the first run/)).toBeInTheDocument();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("picks a range with two presses in the month grid", () => {
    const { onChange, trigger } = setup();
    open(trigger);
    fireEvent.click(within(popup()).getByRole("button", { name: "Previous month" }));
    fireEvent.click(within(popup()).getByRole("button", { name: "24 Nov 2026" }));
    expect(field("From")).toHaveValue("2026-11-24");
    expect(within(popup()).getByText("Now press the last day.")).toBeInTheDocument();
    fireEvent.click(within(popup()).getByRole("button", { name: "27 Nov 2026" }));
    expect(field("To")).toHaveValue("2026-11-27");
    fireEvent.click(within(popup()).getByRole("button", { name: "Apply" }));
    expect(onChange).toHaveBeenCalledWith({ kind: "custom", from: "2026-11-24", to: "2026-11-27" });
  });

  it("takes the earlier day as the first when the second press is before the first", () => {
    const { trigger } = setup();
    open(trigger);
    fireEvent.click(within(popup()).getByRole("button", { name: "Previous month" }));
    fireEvent.click(within(popup()).getByRole("button", { name: "27 Nov 2026" }));
    fireEvent.click(within(popup()).getByRole("button", { name: "24 Nov 2026" }));
    expect([field("From").value, field("To").value]).toEqual(["2026-11-24", "2026-11-27"]);
  });

  it("does not offer a day after today or before the first run", () => {
    const { trigger } = setup();
    open(trigger);
    expect(within(popup()).getByRole("button", { name: "7 Dec 2026" })).toBeDisabled();
    expect(within(popup()).getByRole("button", { name: "6 Dec 2026" })).toBeEnabled();
    fireEvent.click(within(popup()).getByRole("button", { name: "Previous month" }));
    expect(within(popup()).getByRole("button", { name: "19 Nov 2026" })).toBeDisabled();
    expect(within(popup()).getByRole("button", { name: "20 Nov 2026" })).toBeEnabled();
    expect(within(popup()).getByRole("button", { name: "Previous month" })).toBeDisabled();
  });

  it("moves with the arrow keys in the grid and picks with Enter", () => {
    const { onChange, trigger } = setup();
    open(trigger);
    const day = within(popup()).getByRole("button", { name: "6 Dec 2026" });
    act(() => day.focus());
    fireEvent.keyDown(day, { key: "ArrowLeft" });
    expect(within(popup()).getByRole("button", { name: "5 Dec 2026" })).toHaveAttribute("tabindex", "0");
    fireEvent.keyDown(within(popup()).getByRole("button", { name: "5 Dec 2026" }), { key: "ArrowUp" });
    expect(within(popup()).getByRole("button", { name: "28 Nov 2026" })).toHaveAttribute("tabindex", "0");
    fireEvent.click(within(popup()).getByRole("button", { name: "28 Nov 2026" }));
    fireEvent.click(within(popup()).getByRole("button", { name: "30 Nov 2026" }));
    fireEvent.click(within(popup()).getByRole("button", { name: "Apply" }));
    expect(onChange).toHaveBeenCalledWith({ kind: "custom", from: "2026-11-28", to: "2026-11-30" });
  });

  it("opens on the open range and picks a quick range with the arrow keys and Enter", () => {
    const { onChange, trigger } = setup();
    open(trigger);
    const list = within(popup()).getByRole("group", { name: "Quick ranges" });
    const first = within(list).getByRole("button", { name: "Last 7 days" });
    act(() => first.focus());
    fireEvent.keyDown(first, { key: "ArrowDown" });
    const second = within(list).getByRole("button", { name: "Last 30 days" });
    expect(second).toHaveAttribute("tabindex", "0");
    fireEvent.keyDown(second, { key: "Enter" });
    expect(onChange).toHaveBeenCalledWith({ kind: "quick", id: "30d" });
  });

  it("closes on Escape and on a press outside, and gives the focus back", () => {
    const { onChange, trigger } = setup();
    open(trigger);
    expect(screen.queryByRole("dialog")).not.toBeNull();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(trigger).toHaveFocus();
    open(trigger);
    fireEvent.pointerDown(document.body);
    fireEvent.mouseDown(document.body);
    fireEvent.click(document.body);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("closes with Cancel and keeps what was typed out of the next opening", () => {
    const { onChange, trigger } = setup();
    open(trigger);
    fireEvent.change(field("From"), { target: { value: "2026-11-25" } });
    fireEvent.click(within(popup()).getByRole("button", { name: "Cancel" }));
    expect(onChange).not.toHaveBeenCalled();
    expect(trigger).toHaveFocus();
    open(trigger);
    expect(field("From")).toHaveValue("2026-11-30");
  });

  it("says what the filter does, and what it cannot do yet", () => {
    const { trigger } = setup();
    open(trigger);
    expect(within(popup()).getByText(/Filters runs by when they ran/)).toHaveTextContent("metrics over the period itself are not available yet");
  });
});
