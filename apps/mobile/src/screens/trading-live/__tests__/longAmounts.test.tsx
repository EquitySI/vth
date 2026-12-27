import { StyleSheet, type TextStyle, type ViewStyle } from "react-native";
import { cleanup, screen } from "@testing-library/react-native";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { appTextScale, space } from "../../../design/tokens/tokens";
import { setWidth } from "../../app-shell/__tests__/width";
import type { AccountSnapshot, OpenOrder } from "../../../design/contract/connectors";
import { ACCOUNTS, SNAPSHOT, accountPicture, fill, full, livePicture, loaded } from "./pictures";

// An amount as long as real ones get, at the largest text of the app on a small phone: it is never cut, its number stands on
// one line, and what stands beside it keeps clear of it. Jest draws nothing, so this reads the styles that the layout goes by.

const AMOUNT = "1234567890.12";
const WORD = "1,234,567,890.12";
const SMALL = 320;
/** A digit of the system font is about 0.62 of its size wide, bold a little more, and a comma or a point 0.3. */
const wide = (word: string, { fontSize = 14, fontWeight }: TextStyle) =>
  [...word].reduce((sum, letter) => sum + (/[.,]/.test(letter) ? 0.3 : 0.62), 0) * fontSize * appTextScale.largest * (Number(fontWeight ?? 400) >= 600 ? 1.04 : 1);

type Node = ReturnType<typeof screen.getByTestId>;
const styleOf = (node: Node): ViewStyle & TextStyle => StyleSheet.flatten(node.props.style as ViewStyle & TextStyle) ?? {};
const textOf = (node: Node) => node.children.filter((child): child is string => typeof child === "string").join("");
const above = (node: Node): Node[] => {
  const all: Node[] = [];
  for (let at = node.parent as Node | null; at; at = at.parent as Node | null) {
    all.push(at);
  }
  return all;
};
const sides = ({ padding, paddingHorizontal, paddingLeft, paddingRight, borderWidth }: ViewStyle) =>
  Number(paddingLeft ?? paddingHorizontal ?? padding ?? 0) + Number(paddingRight ?? paddingHorizontal ?? padding ?? 0) + 2 * Number(borderWidth ?? 0);

const amounts = () => screen.container.queryAll((node) => node.type === "Text" && textOf(node as Node).includes(WORD)) as Node[];

const live = () => livePicture({ state: full(ACCOUNTS.map((account) => (account.equity === null ? account : { ...account, equity: AMOUNT }))) });
const account = () =>
  accountPicture({
    blocks: {
      ...loaded(),
      snapshot: full({ ...SNAPSHOT, cash: AMOUNT, equity: AMOUNT, buying_power: AMOUNT, positions: [{ symbol: "BTCUSDT", qty: AMOUNT, avg_price: AMOUNT, market_price: AMOUNT, market_value: AMOUNT }] } as AccountSnapshot),
      orders: full([{ client_order_id: "o-1", symbol: "ETHUSDT", side: "SELL", type: "LIMIT", qty: AMOUNT, filled_qty: AMOUNT, limit_price: AMOUNT, status: "NEW" }] as unknown as OpenOrder[]),
      fills: full([fill("F1", 60, { qty: AMOUNT, price: AMOUNT, fee: AMOUNT })]),
    },
  });

afterEach(cleanup);

describe.each([
  ["Live", live, 3],
  ["an account", account, 13],
] as const)("a long amount on %s", (_name, picture, count) => {
  it.each(["en", "vi"] as const)("is whole, on a line of a small phone at the largest text (%s)", async (locale) => {
    setWidth(SMALL);
    await renderIn(picture(), "light", locale);
    const found = amounts();
    expect(found).toHaveLength(count);
    for (const node of found) {
      expect(node.props.numberOfLines).toBeUndefined();
      const room = SMALL - above(node).reduce((sum, parent) => sum + sides(styleOf(parent)), 0);
      for (const word of textOf(node).split(" ")) {
        expect([word, wide(word, styleOf(node)) <= room]).toEqual([word, true]);
      }
    }
  });

  it("takes the room it needs, and keeps a clear space to what is beside it", async () => {
    setWidth(SMALL);
    await renderIn(picture());
    for (const node of amounts()) {
      const line = [node, ...above(node)].find((at) => styleOf(at.parent as Node).flexDirection === "row")!;
      const row = styleOf(line.parent as Node);
      expect(row.flexWrap).toBe("wrap");
      expect(Number(row.columnGap ?? row.gap)).toBeGreaterThanOrEqual(space[4]);
      // Its width comes from its words, so the line breaks before it and not inside it.
      expect([styleOf(line).flexBasis ?? "auto", styleOf(line).width]).toEqual(["auto", undefined]);
    }
  });
});

it("a figure with a short number keeps its size", async () => {
  await renderIn(accountPicture());
  const sizes = (text: string) => screen.getAllByText(text).map((node) => styleOf(node as Node).fontSize);
  expect(sizes("529.32 USDT")).toContain(24);
});
