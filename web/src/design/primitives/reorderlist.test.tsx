import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ReorderList, movedIn, type ReorderListProps } from "./reorderlist";

afterEach(cleanup);

const ROW = 50;

function List(props: Partial<ReorderListProps>) {
  const [ids, setIds] = useState(["a", "b", "c", "d"]);
  return <ReorderList label="Letters" items={ids.map((id) => ({ id, label: id.toUpperCase() }))} onOrder={setIds} {...props} />;
}

const texts = () => within(screen.getByRole("list")).getAllByRole("listitem").map((row) => row.getAttribute("data-row") ?? row.textContent);
const button = (name: string) => screen.getByRole("button", { name });

/** jsdom has no layout: each row is 50 px high, where it is in the list by now. */
function layOut() {
  return vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
    const rows = [...document.querySelectorAll("li[data-row]")];
    const top = Math.max(0, rows.indexOf(this)) * ROW;
    return { x: 0, y: top, top, left: 0, right: 300, bottom: top + ROW, width: 300, height: ROW, toJSON: () => ({}) };
  });
}

const pointer = (type: string, clientY: number) => act(() => void window.dispatchEvent(new MouseEvent(type, { clientY, bubbles: true })));

describe("a list put in order", () => {
  it("moves one item", () => {
    expect(movedIn(["a", "b", "c"], 2, 0)).toEqual(["c", "a", "b"]);
    expect(movedIn(["a", "b", "c"], 0, 2)).toEqual(["b", "c", "a"]);
    expect(movedIn(["a", "b"], 5, 0)).toEqual(["a", "b"]);
  });

  it("moves a row with its buttons, says where it is, and keeps the focus on the button", () => {
    render(<List />);
    button("Move B down").focus();
    fireEvent.click(button("Move B down"));
    expect(texts()).toEqual(["a", "c", "b", "d"]);
    expect(screen.getByRole("status")).toHaveTextContent("B: 3 of 4");
    expect(button("Move B down")).toHaveFocus();
    fireEvent.click(button("Move B down"));
    expect(texts()).toEqual(["a", "c", "d", "b"]);
    // It met the end: down is off, so up has the focus.
    expect(button("Move B down")).toBeDisabled();
    expect(button("Move B up")).toHaveFocus();
  });

  it("has every row free: the first can go down, and only the two ends stop", () => {
    render(<List />);
    expect(button("Move A up")).toBeDisabled();
    expect(button("Move D down")).toBeDisabled();
    fireEvent.click(button("Move A down"));
    expect(texts()).toEqual(["b", "a", "c", "d"]);
  });

  it("drags a row by its handle, the others making room as it goes", () => {
    const layout = layOut();
    const { container } = render(<List />);
    const row = () => container.querySelector('li[data-row="d"]') as HTMLElement;
    fireEvent.pointerDown(row().querySelector("[data-handle]") as HTMLElement, { button: 0, clientY: 3 * ROW + 20 });
    expect(row()).toHaveAttribute("data-held");
    pointer("pointermove", ROW + 20);
    expect(texts()).toEqual(["a", "d", "b", "c"]);
    pointer("pointermove", 10);
    expect(texts()).toEqual(["d", "a", "b", "c"]);
    pointer("pointerup", 10);
    expect(container.querySelector("[data-held]")).toBeNull();
    expect(row().style.transform).toBe("");
    pointer("pointermove", 3 * ROW + 20);
    expect(texts()).toEqual(["d", "a", "b", "c"]);
    layout.mockRestore();
  });

  it("does not take a row with the second mouse button", () => {
    const { container } = render(<List />);
    fireEvent.pointerDown(container.querySelector("[data-handle]") as HTMLElement, { button: 2, clientY: 10 });
    expect(container.querySelector("[data-held]")).toBeNull();
  });

  it("opens a row by its name, and marks the open one", () => {
    const onOpen = vi.fn();
    render(<List onOpen={onOpen} items={[{ id: "a", label: "A" }, { id: "b", label: "B", current: true }]} />);
    fireEvent.click(button("A"));
    expect(onOpen).toHaveBeenCalledExactlyOnceWith("a");
    expect(button("B")).toHaveAttribute("aria-current", "page");
  });

  it("draws the two parts with their captions, and no caption over a part that is empty", () => {
    render(<List split={{ at: 2, above: "In the bar", below: "Under More" }} />);
    expect(texts()).toEqual(["In the bar", "a", "b", "Under More", "c", "d"]);
    fireEvent.click(button("Move C up"));
    expect(screen.getByRole("status")).toHaveTextContent("C: 2 of 4, In the bar");
    cleanup();
    render(<List split={{ at: 4, above: "In the bar", below: "Under More" }} />);
    expect(texts()).toEqual(["In the bar", "a", "b", "c", "d"]);
  });
});
