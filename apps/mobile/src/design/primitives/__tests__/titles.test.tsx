import { cleanup, fireEvent, screen } from "@testing-library/react-native";
import type { ReactElement } from "react";
import { Dimensions, StyleSheet, Text, type TextStyle, type ViewStyle } from "react-native";
import { setWidth } from "../../../screens/app-shell/__tests__/width";
import { TextScaleContext } from "../../../theme/ThemeProvider";
import { space, target } from "../../tokens/tokens";
import { ChatPage, ChatStart } from "../appchat";
import { Button } from "../controls";
import { Dialog } from "../feedback";
import { Screen } from "../layout";
import { PopupSheet } from "../menu";
import { BottomSheet, type BottomSheetProps } from "../mobile";
import { noop, renderIn } from "./harness";
import { drawnSize, wordWidth } from "./letters";

// The title of a page and of a sheet at every text size of the app and the phone together. A word that has no room at the size
// that was asked for is drawn as large as it fits, never under the size without any enlargement; no button of a sheet lies over
// its title.

type Node = ReturnType<typeof screen.getByRole>;
const style = (node: Node): ViewStyle & TextStyle => StyleSheet.flatten(node.props.style as ViewStyle & TextStyle) ?? {};
const text = (width: number, fontScale: number) => Dimensions.set({ window: { width, height: 844, scale: 2, fontScale }, screen: { width, height: 844, scale: 2, fontScale } });
const at = (size: number, element: ReactElement) => <TextScaleContext.Provider value={size}>{element}</TextScaleContext.Provider>;

afterEach(async () => {
  await cleanup();
  setWidth(390);
});

const WIDTHS = [320, 360, 390, 402, 411];
/** The largest text of the app, alone and with the larger ones of the phone up to its largest. */
const LARGE = [[1.3, 1], [1.3, 1.353], [1, 2.143], [1.3, 2.143], [1.3, 3.571]] as const;
const SIDES = 2 * space[5];

const page = (title: string) => (
  <Screen title={title} large>
    <Text>body</Text>
  </Screen>
);
const sheet = (props: Partial<BottomSheetProps> & { title: string }) => (
  <BottomSheet onClose={noop} {...props}>
    <Text>rows</Text>
  </BottomSheet>
);

describe.each(WIDTHS)("a window %i points wide", (width) => {
  describe.each(LARGE)("at text %s in the app and %s in the phone", (size, phone) => {
    beforeEach(() => text(width, phone));

    it.each(["Computers", "Troubleshooting", "Notifications", "Build your team", "Appearance"])("breaks no word of the page title %s", async (title) => {
      await renderIn(at(size, page(title)));
      expect(wordWidth(title) * drawnSize(screen.getByRole("header"), phone)).toBeLessThanOrEqual(width - SIDES);
    });

    it.each(["en", "vi"] as const)("breaks no word of a title in the person's language (%s)", async (locale) => {
      for (const title of ["Computers", "Schedules", "Troubleshooting"]) {
        await renderIn(at(size, page(title)), "light", locale);
        const header = screen.getByRole("header");
        expect(wordWidth(String(header.props.children)) * drawnSize(header, phone)).toBeLessThanOrEqual(width - SIDES);
        await cleanup();
      }
    });

    it("breaks no word of a sheet's title and keeps it clear of Close, Back and Done", async () => {
      for (const over of [{}, { back: noop }, { back: noop, done: noop }]) {
        await renderIn(at(size, sheet({ title: "New schedule", ...over })));
        const header = screen.getByRole("header");
        const words = header.parent!;
        const buttons = screen.getAllByRole("button");
        const row = buttons[0]!.parent!.parent!;
        let room = width - SIDES;
        if (words.parent === row) {
          // Beside the buttons: each side keeps the room of its button, whatever the title needs.
          const sides = (row.children as Node[]).filter((child) => child !== words);
          expect(sides).toHaveLength(2);
          for (const side of sides) {
            expect(Number(style(side).minWidth)).toBeGreaterThanOrEqual(target.touch);
            room -= Number(style(side).minWidth) + space[3];
          }
          const done = screen.queryByText("Done");
          if (done) {
            expect(Number(style(sides[1]!).minWidth)).toBeGreaterThanOrEqual(wordWidth("Done") * drawnSize(done, phone));
          }
        } else {
          // Under the buttons, with the whole width.
          expect(row.parent).toBe(words.parent);
          // In a sheet as high as the window the rows give way, not the title.
          expect(style(words).flexShrink ?? 0).toBe(0);
          expect((row.parent!.children as Node[]).indexOf(row)).toBeLessThan((row.parent!.children as Node[]).indexOf(words));
        }
        expect(wordWidth("New schedule") * drawnSize(header, phone)).toBeLessThanOrEqual(room);
        await cleanup();
      }
    });

    it("breaks no word of a question, a menu, a chat and a new chat", async () => {
      const actions = <Button label="Delete" onPress={noop} />;
      const drawn: [ReactElement, string, number][] = [
        [<Dialog title="Delete this schedule?" onClose={noop} actions={actions}>{null}</Dialog>, "Delete this schedule?", SIDES + target.touch + space[3]],
        [<PopupSheet title="Agent actions" onClose={noop}>{null}</PopupSheet>, "Agent actions", 2 * space[4] + target.touch],
        [<ChatPage title="Something important" back={{ label: "Back", onPress: noop }}>{null}</ChatPage>, "Something important", 2 * space[4] + target.touch + space[3]],
        [<ChatStart name="Scout" greeting="Something important" onAgent={noop} agentLabel="Change" suggestions={[]} onSuggestion={noop} />, "Something important", 2 * space[4]],
      ];
      for (const [element, title, taken] of drawn) {
        await renderIn(at(size, element));
        expect(wordWidth(title) * drawnSize(screen.getAllByRole("header")[0]!, phone)).toBeLessThanOrEqual(width - taken);
        await cleanup();
      }
    });

    it("puts a button that has no room beside the longest word of a page title under it", async () => {
      await renderIn(
        at(size, (
          <Screen title="Schedules" large aside={<Button label="Mark all read" variant="ghost" onPress={noop} />}>
            <Text>body</Text>
          </Screen>
        )),
      );
      const header = screen.getByRole("header");
      const words = header.parent!;
      const line = style(words.parent!);
      if (line.flexDirection === "row") {
        expect(line.flexWrap).toBe("wrap");
        expect(Number(style(words).flexBasis)).toBeGreaterThanOrEqual(wordWidth("Schedules") * drawnSize(header, phone));
      } else {
        expect(line).toMatchObject({ alignItems: "stretch", flexDirection: "column" });
      }
    });
  });
});

describe("at the usual text size", () => {
  it.each(WIDTHS)("a page and a sheet are as they were in a window %i points wide", async (width) => {
    text(width, 1);
    for (const title of ["Computers", "A_NAME_OF_AN_AGENT_WITHOUT_A_SPACE_ANYWHERE_IN_IT"]) {
      await renderIn(at(1, page(title)));
      expect(style(screen.getByRole("header"))).toMatchObject({ fontSize: 28, lineHeight: 34 });
      expect(screen.getByRole("header").props.maxFontSizeMultiplier).toBeUndefined();
      await cleanup();
      await renderIn(at(1, sheet({ title })));
      expect(style(screen.getByRole("header")).fontSize).toBe(17);
      expect(screen.getByRole("header").props.maxFontSizeMultiplier).toBeUndefined();
      const row = screen.getByRole("header").parent!.parent!;
      expect(style(row)).toEqual({ alignItems: "center", flexDirection: "row", gap: space[3] });
      const [left, , right] = row.children as Node[];
      expect(style(left!)).toMatchObject({ alignItems: "flex-start", flex: 1 });
      expect(style(right!)).toMatchObject({ alignItems: "flex-end", flex: 1 });
      await cleanup();
    }
  });
});

it("never draws a title smaller than without any enlargement, however long its word", async () => {
  const name = "A_NAME_OF_AN_AGENT_WITHOUT_A_SPACE_ANYWHERE_IN_IT";
  text(320, 3.571);
  await renderIn(at(1.3, page(name)));
  expect(drawnSize(screen.getByRole("header"), 3.571)).toBeCloseTo(28, 0);
});

it("a page as narrow as a list beside its detail goes by its own width, not by the window's", async () => {
  text(1180, 3.571);
  await renderIn(at(1.3, page("Schedules")));
  const line = screen.getByTestId("page-head");
  await fireEvent(line, "layout", { nativeEvent: { layout: { x: 0, y: 0, width: 328, height: 100 } } });
  expect(wordWidth("Schedules") * drawnSize(screen.getByRole("header"), 3.571)).toBeLessThanOrEqual(328);
});

it("the buttons of a sheet work at the largest text", async () => {
  text(320, 3.571);
  const [back, done] = [jest.fn(), jest.fn()];
  await renderIn(at(1.3, sheet({ title: "Pick", back, done })));
  await fireEvent.press(screen.getByRole("button", { name: "Back" }));
  await fireEvent.press(screen.getByRole("button", { name: "Done" }));
  expect([back.mock.calls.length, done.mock.calls.length]).toEqual([1, 1]);
});
