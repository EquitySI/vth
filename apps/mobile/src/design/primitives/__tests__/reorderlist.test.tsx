import { useState } from "react";
import { AccessibilityInfo, StyleSheet, type ViewStyle } from "react-native";
import { act, fireEvent, screen, within } from "@testing-library/react-native";
import { ReorderList, movedIn, type ReorderItem } from "../reorderlist";
import { noop, renderIn } from "./harness";

const ITEMS: ReorderItem[] = [
  { id: "a", label: "Alpha", fixed: "Always first" },
  { id: "b", label: "Beta" },
  { id: "c", label: "Gamma" },
  { id: "d", label: "Delta" },
];
const ROW = 50;

function Sorted({ onOrder, onShown }: { onOrder?: (ids: string[]) => void; onShown?: (id: string, shown: boolean) => void }) {
  const [ids, setIds] = useState(ITEMS.map((item) => item.id));
  return (
    <ReorderList
      label="Letters"
      items={ids.map((id) => ({ ...ITEMS.find((item) => item.id === id)!, shown: onShown ? id !== "d" : undefined }))}
      split={{ at: 2, above: "Above", below: "Below" }}
      onOrder={(next) => {
        onOrder?.(next);
        setIds(next);
      }}
      onShown={onShown}
    />
  );
}

const order = () => screen.getAllByTestId(/^row-/).map((row) => String(row.props.testID).slice(4));

/** Every row where the list puts it: the test renderer lays nothing out. */
async function layOut() {
  for (const [at, id] of order().entries()) {
    await fireEvent(screen.getByTestId(`row-${id}`), "layout", { nativeEvent: { layout: { x: 0, y: at * ROW, width: 300, height: ROW } } });
  }
}

/** A finger that comes down on the handle of a row, 400 points down the window. */
async function hold(id: string) {
  await layOut();
  const touch = (y: number) => ({ nativeEvent: { pageY: 400 + y } });
  const props = () => screen.getByTestId(`drag-${id}`, { includeHiddenElements: true }).props;
  await act(async () => props().onResponderGrant(touch(0)));
  return {
    to: async (y: number) => {
      await act(async () => props().onResponderMove(touch(y)));
      await layOut();
    },
    drop: () => act(async () => props().onResponderRelease(touch(0))),
  };
}

const shift = (id: string) => {
  const transform = StyleSheet.flatten(screen.getByTestId(`row-${id}`).props.style as ViewStyle)?.transform;
  return (transform as unknown as { translateY: number }[])[0]?.translateY;
};

it("moves one entry of a list and leaves the others in order", () => {
  expect(movedIn(["a", "b", "c", "d"], 3, 1)).toEqual(["a", "d", "b", "c"]);
  expect(movedIn(["a", "b"], 5, 0)).toEqual(["a", "b"]);
});

describe("the two buttons of a row", () => {
  it("move it by one and say where it is now", async () => {
    const said = jest.spyOn(AccessibilityInfo, "announceForAccessibility").mockImplementation(noop);
    await renderIn(<Sorted />);
    await fireEvent.press(screen.getByRole("button", { name: "Move Gamma up" }));
    expect(order()).toEqual(["a", "c", "b", "d"]);
    expect(said).toHaveBeenLastCalledWith("Gamma: 2 of 4, Above");
  });

  it("cannot be pressed at the ends, and a fixed row has none", async () => {
    await renderIn(<Sorted />);
    expect(screen.getByRole("button", { name: "Move Beta up" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Move Delta down" })).toBeDisabled();
    expect(within(screen.getByTestId("row-a")).queryByRole("button")).toBeNull();
    expect(screen.queryByTestId("drag-a", { includeHiddenElements: true })).toBeNull();
  });
});

describe("a dragged row", () => {
  it("goes where the finger is, stays under it, and the others make room at once", async () => {
    await renderIn(<Sorted />);
    const finger = await hold("d");
    await finger.to(-ROW);
    expect(order()).toEqual(["a", "b", "d", "c"]);
    expect(shift("d")).toBe(0);
    await finger.to(-ROW - 10);
    expect(shift("d")).toBe(-10);
    await finger.drop();
    expect(order()).toEqual(["a", "b", "d", "c"]);
    expect(shift("d")).toBe(0);
  });

  it("never goes above a fixed row", async () => {
    await renderIn(<Sorted />);
    const finger = await hold("c");
    await finger.to(-3 * ROW);
    expect(order()[0]).toBe("a");
  });

  it("keeps the gesture: the sheet does not scroll under it", async () => {
    await renderIn(<Sorted />);
    const handle = screen.getByTestId("drag-b", { includeHiddenElements: true }).props;
    expect(handle.onStartShouldSetResponder()).toBe(true);
    expect(handle.onResponderTerminationRequest()).toBe(false);
    let block: unknown;
    await act(async () => {
      block = handle.onResponderGrant({ nativeEvent: { pageY: 0 } });
    });
    expect(block).toBe(true);
  });

  it("is not in a screen reader's way: the buttons do the same", async () => {
    await renderIn(<Sorted />);
    expect(screen.getByTestId("drag-b", { includeHiddenElements: true }).props.accessibilityElementsHidden).toBe(true);
  });
});

it("switches a row off in place", async () => {
  const onShown = jest.fn();
  await renderIn(<Sorted onShown={onShown} />);
  await fireEvent.press(screen.getByRole("switch", { name: "Show Delta" }));
  expect(onShown).toHaveBeenCalledWith("d", true);
});
