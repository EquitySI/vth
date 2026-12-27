import { Keyboard, Platform, Text, TextInput, View, type KeyboardEvent } from "react-native";
import { act, cleanup, screen } from "@testing-library/react-native";
import { setWidth } from "../../../screens/app-shell/__tests__/width";
import { ChatLayout } from "../chat";
import { Screen } from "../layout";
import { renderIn, wrap } from "./harness";

// The composer of a chat stays above the open keyboard, wherever on the screen the chat is drawn.

/** A phone 800 points high: the chat starts under a header at 100 and ends at 750, above the tab bar. */
const CHAT = { y: 100, height: 650 };
const KEYBOARD_TOP = 500;

type Listener = (event: KeyboardEvent) => void;
let listeners: [string, Listener][];
const platform = Platform.OS;

beforeEach(() => {
  setWidth(400);
  listeners = [];
  jest.spyOn(Keyboard, "addListener").mockImplementation((name, listener) => {
    const entry: [string, Listener] = [name, listener as Listener];
    listeners.push(entry);
    return { remove: () => (listeners = listeners.filter((item) => item !== entry)) } as never;
  });
  jest.spyOn(View.prototype as never, "measureInWindow").mockImplementation(((done: (x: number, y: number, width: number, height: number) => void) => done(0, CHAT.y, 400, CHAT.height)) as never);
});

afterEach(async () => {
  await cleanup();
  Platform.OS = platform;
  jest.restoreAllMocks();
});

const emit = (name: string, screenY: number, width = 400) =>
  act(async () => {
    for (const [wanted, listener] of listeners) {
      if (wanted === name) {
        listener({ endCoordinates: { screenX: 0, screenY, width, height: 800 - screenY } } as KeyboardEvent);
      }
    }
  });

const chat = (
  <ChatLayout title="Chat" footer={<Text>composer</Text>}>
    <Text>hello</Text>
  </ChatLayout>
);

const room = () => screen.getByTestId("keyboard-room").props.style.flat().reduce((found: number, style: { paddingBottom?: number } | undefined) => style?.paddingBottom ?? found, 0);

describe.each([
  ["android", "keyboardDidShow", "keyboardDidHide"],
  ["ios", "keyboardWillChangeFrame", "keyboardWillHide"],
] as const)("the room for the keyboard on %s", (os, show, hide) => {
  beforeEach(() => {
    Platform.OS = os;
  });

  it("keeps the composer of the chat above it, and gives the room back", async () => {
    await renderIn(chat);
    expect(room()).toBe(0);

    await emit(show, KEYBOARD_TOP);
    expect(room()).toBe(CHAT.y + CHAT.height - KEYBOARD_TOP);

    await emit(hide, 800);
    expect(room()).toBe(0);
  });

  it("follows a keyboard that changes its height", async () => {
    await renderIn(chat);

    await emit(show, KEYBOARD_TOP);
    await emit(show, 460);

    expect(room()).toBe(290);
  });

  it("leaves a chat alone that ends above the keyboard", async () => {
    await renderIn(chat);

    await emit(show, 760);

    expect(room()).toBe(0);
  });
});

it("ignores the small keyboard an iPad lets float over the page", async () => {
  Platform.OS = "ios";
  await renderIn(chat);

  await emit("keyboardWillChangeFrame", KEYBOARD_TOP, 320);

  expect(room()).toBe(0);
});

it("makes room on an Android phone whose width is no whole number", async () => {
  // Android gives the keyboard's width in single precision, a hair less than the window's own width.
  Platform.OS = "android";
  setWidth(1080 / 2.625);
  await renderIn(chat);

  await emit("keyboardDidShow", KEYBOARD_TOP, Math.fround(1080 / 2.625));

  expect(room()).toBe(CHAT.y + CHAT.height - KEYBOARD_TOP);
});

it("a page keeps its field, and the room, when what floats at its bottom comes and goes", async () => {
  const page = (dock: boolean) => (
    <Screen title="Soul" large dock={dock ? <Text>Save</Text> : undefined}>
      <TextInput accessibilityLabel="Words" />
    </Screen>
  );
  const { rerender } = await renderIn(page(false));
  const field = screen.getByLabelText("Words");
  await emit(Platform.OS === "ios" ? "keyboardWillChangeFrame" : "keyboardDidShow", KEYBOARD_TOP);
  for (const dock of [true, false]) {
    await rerender(wrap(page(dock)));
    // As a truth value: a failure would print the whole element.
    expect(screen.getByLabelText("Words") === field).toBe(true);
    expect(room()).toBe(CHAT.y + CHAT.height - KEYBOARD_TOP);
  }
});
