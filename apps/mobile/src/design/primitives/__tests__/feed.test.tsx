import { fireEvent, screen, within } from "@testing-library/react-native";
import { Text } from "react-native";
import { FeedList, TimeAgo, type FeedItem } from "../feed";
import { MODES, renderIn } from "./harness";

const item = (extra: Partial<FeedItem> = {}): FeedItem => ({
  id: "a",
  icon: "alert",
  title: "binance:main halted",
  text: "New orders are refused.",
  ...extra,
});

describe("FeedList", () => {
  it("is a list with one item each, and a tap is one button named by the item's own text then the hint", async () => {
    const onPress = jest.fn();
    await renderIn(<FeedList label="Alerts" items={[item({ onPress, hint: "Opens the account" }), item({ id: "b", title: "Other" })]} />);
    const list = screen.getByLabelText("Alerts");
    expect(within(list).getByText("Other")).toBeTruthy();
    const button = within(list).getByRole("button", { name: /binance:main halted.*Opens the account/ });
    await fireEvent.press(button);
    expect(onPress).toHaveBeenCalledTimes(1);
  });

  it("says Unread first for an unread item, in words and not only in a dot or in bold", async () => {
    await renderIn(<FeedList label="Alerts" items={[item({ unread: true, onPress: () => undefined })]} />);
    expect(screen.getByRole("button", { name: /^Unread\. binance:main halted/ })).toBeTruthy();
  });

  it("marks the item whose detail is open", async () => {
    await renderIn(<FeedList label="Alerts" items={[item({ selected: true, onPress: () => undefined }), item({ id: "b", onPress: () => undefined })]} />);
    const [first, second] = screen.getAllByRole("button");
    expect(first?.props["aria-current"]).toBe("true");
    expect(second?.props["aria-current"]).toBeUndefined();
  });

  it.each(MODES)("draws a dimmed list quiet in the %s theme, with every item still there", async (mode) => {
    await renderIn(<FeedList label="Alerts" dimmed items={[item({ tone: "danger" })]} />, mode);
    expect(screen.getByText("binance:main halted")).toBeTruthy();
  });

  it("keeps a notice under its item", async () => {
    await renderIn(<FeedList label="Alerts" items={[item({ notice: <Text>Try again</Text> })]} />);
    expect(screen.getByText("Try again")).toBeTruthy();
  });
});

describe("TimeAgo", () => {
  it("draws the text, and keeps the other form for a screen reader and the exact time as a hint", async () => {
    await renderIn(<TimeAgo iso="2026-12-06T16:41:00Z" text="2026-12-06 16:41" exact="19 min ago" />);
    const time = screen.getByText("2026-12-06 16:41");
    expect(time.props.accessibilityLabel).toBe("2026-12-06 16:41 (19 min ago)");
    expect(time.props.accessibilityHint).toBe("2026-12-06T16:41:00Z");
  });
});
