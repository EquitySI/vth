import { cleanup, screen } from "@testing-library/react-native";
import { Platform, StyleSheet, type TextStyle } from "react-native";
import { TextScaleContext } from "../../../theme/ThemeProvider";
import { own } from "../../i18n";
import { GroupList, Parts } from "../mobile";
import { RowLine } from "../spoken";
import { renderIn } from "./harness";
import { androidName, iosName } from "./iosName";

// A line of a row that is made of parts has its name on the text itself on iOS, and on a view around it on Android. The text must
// be drawn alike on both: in the text size of the app, in its language, and with a name that is translated once.

type Element = ReturnType<typeof screen.getByText>;

const platform = Platform.OS;
afterEach(async () => {
  await cleanup();
  Platform.OS = platform;
});

const wordsOf = (node: Element | string): string => (typeof node === "string" ? node : node.children.map((child) => wordsOf(child as Element | string)).join(""));

/** The last part is a name that a person gave, which is also a word of the catalog: it stays as it is. */
const LINE = <Parts items={["OK", "By hand", own("Settings")]} />;
const SAID = { en: "OK, By hand, Settings", vi: "OK, Thủ công, Settings" };
const SHOWN = { en: "OK · By hand · Settings", vi: "OK · Thủ công · Settings" };

/** The text of the line, and its name, as the platform has them. */
function lineOf(locale: "en" | "vi") {
  const named = screen.getByLabelText(SAID[locale]);
  const text = named.type === "Text" ? named : (named.children[0] as Element);
  const { fontSize, lineHeight, color } = (StyleSheet.flatten(text.props.style as TextStyle) ?? {}) as TextStyle;
  return { drawn: { fontSize, lineHeight, color, lines: text.props.numberOfLines as number }, words: wordsOf(text), name: named.props.accessibilityLabel as string };
}

describe.each([["en", 1], ["en", 1.3], ["vi", 1], ["vi", 1.3]] as const)("a line of parts in %s at the text size %s", (locale, size) => {
  const line = (
    <TextScaleContext.Provider value={size}>
      <RowLine numberOfLines={1} style={{ color: "#333333", fontSize: 14, lineHeight: 20 }}>
        {LINE}
      </RowLine>
    </TextScaleContext.Provider>
  );

  it.each(["ios", "android"] as const)("has the size, the words and the name on %s", async (os) => {
    Platform.OS = os;
    await renderIn(line, "light", locale);
    expect(lineOf(locale)).toEqual({
      drawn: { fontSize: size === 1 ? 14 : 18, lineHeight: size === 1 ? 20 : 26, color: "#333333", lines: 1 },
      words: SHOWN[locale],
      name: SAID[locale],
    });
  });

  it("is the same in a row on iOS and Android, and is read once", async () => {
    const row = (
      <TextScaleContext.Provider value={size}>
        <GroupList label="Runs" rows={[{ id: "a", title: "Run", second: LINE, onPress: () => undefined }]} />
      </TextScaleContext.Provider>
    );
    const seen = [];
    for (const os of ["ios", "android"] as const) {
      Platform.OS = os;
      await renderIn(row, "light", locale);
      const said = (os === "ios" ? iosName : androidName)(screen.getByRole("button"));
      expect(said.split(SAID[locale])).toHaveLength(2);
      expect(said.split("Settings")).toHaveLength(2);
      seen.push(lineOf(locale));
      await cleanup();
    }
    expect(seen[0]).toEqual(seen[1]);
  });
});
