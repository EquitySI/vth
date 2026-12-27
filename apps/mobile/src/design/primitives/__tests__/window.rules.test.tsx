import { AccessibilityInfo, Platform } from "react-native";
import { act, fireEvent, screen } from "@testing-library/react-native";
import { setWidth } from "../../../screens/app-shell/__tests__/width";
import { HaltSheet } from "../../../screens/trading-shared/HaltSheet";
import { BottomSheet, Button, Dialog, GroupList, OneWindow, Text, TextField } from "..";
import { SHOWN_AT_LATEST_MS, SYSTEM_MOTION_MS } from "../moments";
import { duration } from "../../tokens/tokens";
import { fingerOn, onTheClock, touch } from "./clock";
import { noop, renderIn, wrap } from "./harness";

// HALT-R5 of src/logic/logic.json: no changing action from a tap that began before the question stood still, nor from the
// second tap of a double tap that opened it. With the real moments, over every begin and end of a tap on a grid of time.

jest.unmock("../moments");

const KEY = "fake:main";
type Os = "ios" | "android";

/** The time of a double tap as the rule says it: not read from the code, so a shorter one there is noticed. */
const DOUBLE_TAP_MS = 500;

/** Android moves a window for 200 ms, and the app sees nothing of it. */
const ANDROID_MOVES = 200;

const pass = (ms: number) => act(async () => jest.advanceTimersByTime(ms));
const finger = (name: string) => fingerOn(screen.getByRole("button", { name }));
/** Android says that the window is there. */
const shown = async (window = "dialog") => {
  if (Platform.OS === "android") {
    await fireEvent(screen.getByTestId(window), "show");
  }
};

const halt = (onConfirm: () => void, onCancel = noop) => <HaltSheet model={{ phase: "asking", key: KEY, error: null }} account={null} onCancel={onCancel} onConfirm={onConfirm} />;

beforeEach(() => {
  jest.useFakeTimers();
  setWidth(390);
  onTheClock();
});
afterEach(async () => {
  Platform.OS = "ios";
  jest.useRealTimers();
  jest.restoreAllMocks();
});

const GRID = [0, 100, 199, 250, 319, 330, 499, 510, 700, 1_400];
const HELD = [0, 60, 400, 1_200];

describe.each<[Os, number]>([["ios", 390], ["ios", 1024], ["android", 390], ["android", 1024]])("on %s, %i points wide", (os, width) => {
  beforeEach(() => {
    Platform.OS = os;
    setWidth(width);
  });
  const moves = os === "android" ? ANDROID_MOVES : width === 390 ? duration.slow : duration.normal;

  it("HALT-R5 a tap halts exactly when it began after the question stood still and the time of a double tap was over", async () => {
    const wrong: string[] = [];
    for (const down of GRID) {
      for (const held of HELD) {
        const onConfirm = jest.fn();
        const view = await renderIn(halt(onConfirm));
        await shown();
        await pass(down);
        const tap = await finger(`Halt ${KEY}`);
        await pass(held);
        await tap.up();
        if (onConfirm.mock.calls.length !== (down >= Math.max(moves, DOUBLE_TAP_MS) ? 1 : 0)) {
          wrong.push(`${down} ms, held ${held} ms: ${onConfirm.mock.calls.length}`);
        }
        await view.unmount();
      }
    }
    expect(wrong).toEqual([]);
  });

  it("HALT-R5 Cancel, too, takes no tap while the question moves, and takes it as soon as it stands", async () => {
    const [onConfirm, onCancel] = [jest.fn(), jest.fn()];
    await renderIn(halt(onConfirm, onCancel));
    await shown();
    await pass(moves - 1);
    await fireEvent.press(screen.getByRole("button", { name: "Cancel" }));
    expect(onCancel).not.toHaveBeenCalled();
    await pass(SYSTEM_MOTION_MS - ANDROID_MOVES + 1);
    await fireEvent.press(screen.getByRole("button", { name: "Cancel" }));
    expect([onCancel.mock.calls.length, onConfirm.mock.calls.length]).toEqual([1, 0]);
  });

  it("HALT-R5 a button, a row and a field of a sheet take no tap while it moves", async () => {
    const did = jest.fn();
    await renderIn(
      <BottomSheet title="New agent" onClose={() => did("closed")} footer={<Button label="Create" onPress={() => did("made")} />}>
        <GroupList label="Roles" rows={[{ id: "r", title: "Researcher", onPress: () => did("picked") }]} />
        <TextField label="Name" value="" onChange={noop} />
      </BottomSheet>,
    );
    await shown("bottom-sheet");
    const all = async () => {
      await fireEvent.press(screen.getByRole("button", { name: "Create" }));
      await fireEvent.press(screen.getByText("Researcher"));
      await fireEvent.press(screen.getByRole("button", { name: "Close" }));
    };
    await pass((os === "android" ? ANDROID_MOVES : duration.slow) - 1);
    // A field gets its focus from the system, not from a handler: the panel lets no touch through to it.
    const reaches = () => screen.getByLabelText("New agent").props.pointerEvents;
    await all();
    expect(did).not.toHaveBeenCalled();
    expect(reaches()).toBe("box-only");
    await pass(DOUBLE_TAP_MS);
    await all();
    expect(did.mock.calls.flat()).toEqual(["made", "picked", "closed"]);
    expect(reaches()).toBe("auto");
  });

  it("HALT-R5 the shade and the back button close it as soon as it is open", async () => {
    const onClose = jest.fn();
    await renderIn(<BottomSheet title="Filters" onClose={onClose}><Text>rows</Text></BottomSheet>);
    await fireEvent.press(screen.getByTestId("sheet-outside", { includeHiddenElements: true }));
    await fireEvent(screen.getByTestId("bottom-sheet"), "requestClose");
    expect(onClose).toHaveBeenCalledTimes(2);
  });
});

describe("where nothing slides", () => {
  beforeEach(() => jest.spyOn(AccessibilityInfo, "isReduceMotionEnabled").mockResolvedValue(true));

  it("HALT-R5 the second tap of a double tap does not halt, and the next tap does", async () => {
    const onConfirm = jest.fn();
    await renderIn(halt(onConfirm));
    await pass(0);
    for (const wait of [0, 120, 180]) {
      await pass(wait);
      await (await finger(`Halt ${KEY}`)).up();
    }
    expect(onConfirm).not.toHaveBeenCalled();
    await pass(DOUBLE_TAP_MS);
    await (await finger(`Halt ${KEY}`)).up();
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it("HALT-R5 a tap that slid off the button is forgotten: the next press is judged for itself", async () => {
    const onConfirm = jest.fn();
    await renderIn(halt(onConfirm));
    await pass(100);
    const button = screen.getByRole("button", { name: `Halt ${KEY}` });
    await fireEvent(button, "responderGrant", touch);
    await fireEvent(button, "responderTerminate", touch);
    await pass(DOUBLE_TAP_MS);
    await fireEvent.press(button);
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it("HALT-R5 the press of a screen reader, which has no beginning, halts after that moment", async () => {
    const onConfirm = jest.fn();
    await renderIn(halt(onConfirm));
    await pass(DOUBLE_TAP_MS - 1);
    await fireEvent.press(screen.getByRole("button", { name: `Halt ${KEY}` }));
    expect(onConfirm).not.toHaveBeenCalled();
    await pass(1);
    await fireEvent.press(screen.getByRole("button", { name: `Halt ${KEY}` }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });
});

it("HALT-R5 a question that takes the place of a sheet, and each step of a sheet, wait anew", async () => {
  const did = jest.fn();
  const step = (name: string) => (
    <BottomSheet step={name} title="New agent" onClose={noop} footer={<Button label="Create" onPress={() => did(name)} />}>
      <Text>{name}</Text>
    </BottomSheet>
  );
  const question = (
    <Dialog title="It runs often" onClose={noop} actions={<Button label="Add it" onPress={() => did("added")} />}>
      <Text>Every five minutes.</Text>
    </Dialog>
  );
  const view = await renderIn(<OneWindow>{step("first")}</OneWindow>);
  const tap = async (name: string) => (await finger(name)).up();
  await pass(1_000);
  await tap("Create");
  await view.rerender(wrap(<OneWindow>{step("second")}</OneWindow>));
  await pass(200);
  await tap("Create");
  await pass(DOUBLE_TAP_MS);
  await tap("Create");
  await view.rerender(wrap(<OneWindow>{question}</OneWindow>));
  await pass(200);
  await tap("Add it");
  expect(did.mock.calls.flat()).toEqual(["first", "second"]);
  await pass(DOUBLE_TAP_MS);
  await tap("Add it");
  expect(did.mock.calls.flat()).toEqual(["first", "second", "added"]);
});

it("HALT-R5 an Android window that never says it is shown takes taps in the end", async () => {
  Platform.OS = "android";
  const onConfirm = jest.fn();
  await renderIn(halt(onConfirm));
  await pass(SHOWN_AT_LATEST_MS);
  await fireEvent.press(screen.getByRole("button", { name: `Halt ${KEY}` }));
  expect(onConfirm).toHaveBeenCalledTimes(1);
});

it("HALT-R5 the wait is longer than Android's motion", () => {
  expect(SYSTEM_MOTION_MS).toBeGreaterThan(ANDROID_MOVES);
});
