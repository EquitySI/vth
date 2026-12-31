import { cleanup, fireEvent, screen } from "@testing-library/react-native";
import { useEffect, type ReactNode } from "react";
import { Dimensions, StyleSheet, Text, TextInput, type ViewStyle } from "react-native";
import { setWidth } from "../../../screens/app-shell/__tests__/width";
import { TextScaleContext } from "../../../theme/ThemeProvider";
import { Button } from "../controls";
import { ShellSlotsProvider, type ShellHost } from "../device";
import { Screen } from "../layout";
import { noop, renderIn, wrap } from "./harness";

// The head of a page: its title, the computer it belongs to and what stands beside them. With the largest text of the app and a
// large text of the phone together nothing fits beside a title, so it goes under both. At every smaller size the head stays.

type Element = ReturnType<typeof screen.getByText>;

const phoneText = (fontScale: number) => {
  const window = { width: 390, height: 844, scale: 2, fontScale };
  Dimensions.set({ window, screen: window });
};
afterEach(async () => {
  await cleanup();
  setWidth(390);
});

const HOST: ShellHost = { name: "desk", word: "Connected", tone: "success", onPress: noop };
const button = <Button variant="ghost" label="Mark all read" onPress={noop} />;

/** A page at a text size of the app. */
const page = (size: number, aside?: ReactNode, host = HOST, children: ReactNode = <Text>body</Text>) => (
  <TextScaleContext.Provider value={size}>
    <ShellSlotsProvider value={{ host }}>
      <Screen title="Activity" large host aside={aside}>
        {children}
      </Screen>
    </ShellSlotsProvider>
  </TextScaleContext.Provider>
);

const style = (node: Element) => (StyleSheet.flatten(node.props.style as ViewStyle) ?? {}) as ViewStyle;
/** The title and the computer in one, and around them the line that what stands beside them is in. */
function head() {
  const words = screen.getByRole("header", { name: "Activity" }).parent!;
  return { words, line: words.parent! };
}
const holds = (node: Element, part: Element): boolean => node === part || node.children.some((child) => typeof child !== "string" && holds(child as Element, part));

/** The text size of the app and of the phone: the ones devices have shown to be right, and the ones with no room beside a title. */
const USUAL = [[0.92, 1], [1, 1], [1.15, 1], [1.3, 1], [1, 1.3], [1.15, 1.15]] as const;
const HUGE = [[1.3, 1.3], [1.3, 2.143], [1, 2.143], [1.3, 3.1]] as const;

describe.each(HUGE)("the head of a page at text %s in the app and %s in the phone", (size, phone) => {
  beforeEach(() => phoneText(phone));

  it("has a button under the title and the computer, which have the whole width", async () => {
    await renderIn(page(size, button));
    const { words, line } = head();
    expect(style(line)).toMatchObject({ alignItems: "stretch", flexDirection: "column" });
    expect(holds(words, screen.getByText("desk"))).toBe(true);
    const [first, second] = line.children as Element[];
    expect(first).toBe(words);
    expect(holds(second!, screen.getByText("Mark all read"))).toBe(true);
  });

  it.each([["with", button], ["without", undefined]])("gives the name of the computer the whole width and a second line, %s a button", async (_with, aside) => {
    await renderIn(page(size, aside, { ...HOST, word: "Not reachable", tone: "danger" }));
    expect(style(head().line)).toMatchObject({ alignItems: "stretch", flexDirection: "column" });
    const name = screen.getByText("desk");
    expect(name.props.numberOfLines).toBe(2);
    // The state is under the name: beside it, it would take the width from it.
    expect(style(name.parent!)).toEqual({ flexShrink: 1, minWidth: 0 });
    expect(name.parent!.children.map((child) => (child as Element).props.children)).toEqual(["desk", "Not reachable"]);
  });
});

describe.each(USUAL)("the head of a page at text %s in the app and %s in the phone", (size, phone) => {
  beforeEach(() => phoneText(phone));

  it.each([["with", button], ["without", undefined]])("stays as it was, %s a button", async (_with, aside) => {
    await renderIn(page(size, aside));
    const { words, line } = head();
    // A larger text keeps the button beside the title too, for as long as the longest word of the title has room there.
    const larger = Boolean(aside) && size * phone > 1;
    expect(style(line)).toEqual({ alignItems: "flex-start", flexDirection: "row", gap: 12, justifyContent: "space-between", ...(larger ? { flexWrap: "wrap" } : {}) });
    expect(style(words)).toEqual({ flexShrink: 1, gap: 4, minWidth: 0, ...(larger ? { flexBasis: expect.any(Number), flexGrow: 1 } : {}) });
    expect(line.children).toHaveLength(aside ? 2 : 1);
    expect(screen.getByText("desk").props.numberOfLines).toBe(1);
  });
});

it("keeps a field, its words and the page when the text size changes", async () => {
  let built = 0;
  function Body() {
    useEffect(() => {
      built += 1;
    }, []);
    return <TextInput accessibilityLabel="Search" />;
  }
  const at = (size: number) => page(size, button, HOST, <Body />);
  phoneText(2.143);
  const { rerender } = await renderIn(at(1));
  const parts = () => [screen.getByLabelText("Search"), screen.getByText("Mark all read"), screen.getByText("desk"), head().words];
  const before = parts();
  await fireEvent.changeText(before[0]!, "gold");
  for (const size of [1.3, 1]) {
    await rerender(wrap(at(size)));
    parts().forEach((part, index) => expect(part).toBe(before[index]));
  }
  phoneText(1);
  await rerender(wrap(at(1)));
  parts().forEach((part, index) => expect(part).toBe(before[index]));
  expect(built).toBe(1);
});
