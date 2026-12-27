import { readFileSync, readdirSync } from "node:fs";
import { join, resolve } from "node:path";
import { AccessibilityInfo, Animated, Platform, StyleSheet } from "react-native";
import { act, fireEvent, screen } from "@testing-library/react-native";
import type { ReactElement } from "react";
import { setWidth } from "../../../screens/app-shell/__tests__/width";
import { BottomSheet, Button, Dialog, HintButton, OneWindow, Palette, Select, Text } from "..";
import { openOptions } from "../testing";
import { noop, renderIn, wrap } from "./harness";

// The native window under every sheet, question and popup. On iOS one that is taken away while the system still slides it in
// stays over the app, unseen, and no tap reaches the app until a new start. So there the system slides nothing.

const ROOT = resolve(__dirname, "../../../..");
const filesOf = (folder: string): string[] =>
  readdirSync(join(ROOT, folder), { withFileTypes: true }).flatMap((entry) => {
    const path = `${folder}/${entry.name}`;
    return entry.isDirectory() ? (entry.name === "__tests__" ? [] : filesOf(path)) : /\.tsx?$/.test(entry.name) ? [path] : [];
  });

type Node = { type: unknown; props: Record<string, unknown>; children: (Node | string)[] | null };
/** Every native window that is open. */
const windows = (): Node[] => {
  const walk = (node: Node | string | null): Node[] => (node === null || typeof node === "string" ? [] : [...(node.type === "Modal" ? [node] : []), ...(node.children ?? []).flatMap(walk)]);
  const tree = screen.toJSON() as unknown as Node | Node[] | null;
  return [tree].flat().flatMap(walk);
};
const panelStyle = (name: string) => StyleSheet.flatten(screen.getByLabelText(name).props.style);

const question = (onPress = noop) => (
  <Dialog title="Halt main?" onClose={noop} actions={<Button label="Halt" onPress={onPress} />}>
    <Text>It stops trading.</Text>
  </Dialog>
);
const sheet = (
  <BottomSheet title="Filters" onClose={noop}>
    <Text>rows</Text>
  </BottomSheet>
);
const palette = <Palette label="Go to" query="" onQuery={noop} placeholder="Go to" groups={[]} selected="" onSelect={noop} onRun={noop} onMove={noop} onRunSelected={noop} onClose={noop} empty="Nothing" hints={[]} />;

/** Every way the app opens a window: how Android moves it. */
const KINDS: [string, number, ReactElement, (() => Promise<unknown>) | null, "slide" | "fade"][] = [
  ["a question on a phone", 390, question(), null, "slide"],
  ["a question on a tablet", 1024, question(), null, "fade"],
  ["a sheet", 390, sheet, null, "slide"],
  ["a sheet and its question", 390, <OneWindow key="one">{question()}</OneWindow>, null, "slide"],
  ["a picker", 390, <Select key="pick" label="Kind" value="a" options={[{ value: "a", label: "A" }]} onChange={noop} />, () => openOptions("Kind"), "slide"],
  ["the search over everything", 390, palette, null, "fade"],
  ["an explanation", 390, <HintButton key="hint" lines={["What it means"]}>Sharpe</HintButton>, () => fireEvent.press(screen.getByRole("button", { name: "Sharpe" })) as unknown as Promise<unknown>, "fade"],
];

/** The motion stands at its first frame. */
function heldAtTheStart() {
  const stop = jest.fn();
  const timing = jest.spyOn(Animated, "timing").mockReturnValue({ start: noop, stop, reset: noop } as unknown as Animated.CompositeAnimation);
  return { stop, timing };
}

beforeEach(() => setWidth(390));
afterEach(() => {
  Platform.OS = "ios";
  jest.restoreAllMocks();
});

it("only window.tsx draws a native window, so no other can open with the system's motion", () => {
  const files = [...filesOf("src"), ...filesOf("app")];
  expect(files.length).toBeGreaterThan(200);
  const drawing = files.filter((file) => /<Modal\b|\banimationType\b|\bModal\b[^;]*\bfrom "react-native"/.test(readFileSync(join(ROOT, file), "utf8")));
  expect(drawing).toEqual(["src/design/primitives/window.tsx"]);
});

describe.each(KINDS)("%s", (_name, width, element, open, onAndroid) => {
  it("opens without the system's motion on iOS, and with it on Android", async () => {
    setWidth(width);
    for (const [os, motion] of [["ios", "none"], ["android", onAndroid]] as const) {
      Platform.OS = os;
      const view = await renderIn(element);
      await open?.();
      expect(windows().map((one) => one.props.animationType)).toEqual([motion]);
      await view.unmount();
    }
  });
});

describe("the motion of a window on iOS", () => {
  it("is the app's own: the sheet starts below its place and ends in it", async () => {
    await renderIn(sheet);
    expect(panelStyle("Filters").transform).toEqual([{ translateY: "0%" }]);
    await screen.unmount();
    const { timing } = heldAtTheStart();
    await renderIn(sheet);
    expect(panelStyle("Filters").transform).toEqual([{ translateY: "100%" }]);
    // The native driver would leave the place of a button behind, and a tap on the moving sheet would miss it.
    expect(timing.mock.calls.map(([, config]) => config.useNativeDriver)).toEqual([false]);
  });

  it("does not hold a button back: a tap counts from the first frame", async () => {
    heldAtTheStart();
    for (const width of [390, 1024]) {
      setWidth(width);
      const onPress = jest.fn();
      const view = await renderIn(question(onPress));
      expect(panelStyle("Halt main?").opacity ?? 1).toBeGreaterThan(0.01);
      await fireEvent.press(screen.getByRole("button", { name: "Halt" }));
      expect(onPress).toHaveBeenCalledTimes(1);
      await view.unmount();
    }
  });

  it("leaves nothing when the page goes while it still moves", async () => {
    const { stop } = heldAtTheStart();
    const view = await renderIn(question());
    expect(windows()).toHaveLength(1);
    await view.rerender(wrap(<Text>Another page</Text>));
    expect(windows()).toEqual([]);
    expect(stop).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["less motion", "isReduceMotionEnabled"],
    ["a screen reader", "isScreenReaderEnabled"],
  ] as const)("is none with %s", async (_why, asks) => {
    const { timing } = heldAtTheStart();
    jest.spyOn(AccessibilityInfo, asks).mockResolvedValue(true);
    // The first one learns it while it is drawn, and stands in its place at once.
    const first = await renderIn(sheet);
    await act(async () => undefined);
    expect(panelStyle("Filters").transform).toEqual([{ translateY: "0%" }]);
    await first.unmount();
    timing.mockClear();
    // Every later one knows it from its first frame.
    await renderIn(sheet);
    expect(panelStyle("Filters").transform).toEqual([{ translateY: "0%" }]);
    expect(timing).not.toHaveBeenCalled();
    await screen.unmount();
    // Off again, for what is drawn after this.
    jest.spyOn(AccessibilityInfo, asks).mockResolvedValue(false);
    await renderIn(sheet);
    await act(async () => undefined);
  });
});

it("Android moves the window and the app nothing in it", async () => {
  Platform.OS = "android";
  const { timing } = heldAtTheStart();
  await renderIn(sheet);
  expect(panelStyle("Filters").transform).toBeUndefined();
  expect(timing).not.toHaveBeenCalled();
});
