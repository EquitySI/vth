import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { FeedList, TimeAgo, type FeedItem } from "./feed";

afterEach(cleanup);

const item = (extra: Partial<FeedItem> = {}): FeedItem => ({
  id: "a",
  icon: "alert",
  title: "binance:main halted",
  text: "New orders are refused.",
  ...extra,
});

describe("FeedList", () => {
  it("is a list with one item each, and a tap is one button named by the item's own text then the hint", () => {
    const onPress = vi.fn();
    render(<FeedList label="Alerts" items={[item({ onPress, hint: "Opens the account" }), item({ id: "b", title: "Other" })]} />);
    const list = screen.getByRole("list", { name: "Alerts" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);
    const button = within(list).getByRole("button", { name: /binance:main halted/ });
    expect(button).toHaveAccessibleName(expect.stringContaining("Opens the account"));
    fireEvent.click(button);
    expect(onPress).toHaveBeenCalledTimes(1);
  });

  it("says Unread first for an unread item, in words and not only in a dot or in bold", () => {
    render(<FeedList label="Alerts" items={[item({ unread: true, onPress: () => undefined })]} />);
    expect(screen.getByRole("button")).toHaveAccessibleName(expect.stringMatching(/^Unread\. binance:main halted/));
  });

  it("marks the item whose detail is open", () => {
    render(<FeedList label="Alerts" items={[item({ selected: true, onPress: () => undefined }), item({ id: "b", onPress: () => undefined })]} />);
    const [first, second] = screen.getAllByRole("button");
    expect(first).toHaveAttribute("aria-current", "true");
    expect(second).not.toHaveAttribute("aria-current");
  });

  it("draws a dimmed list quiet by an attribute, with every item still there", () => {
    const { container } = render(<FeedList label="Alerts" dimmed items={[item({ tone: "danger" })]} />);
    expect(container.firstElementChild).toHaveAttribute("data-dimmed", "true");
    expect(screen.getByText("binance:main halted")).toBeInTheDocument();
  });

  it("keeps a notice under its item", () => {
    render(<FeedList label="Alerts" items={[item({ notice: <span>Try again</span> })]} />);
    expect(screen.getByText("Try again")).toBeInTheDocument();
  });
});

describe("TimeAgo", () => {
  it("draws the text, and keeps the other form as a tooltip and as hidden text", () => {
    render(<TimeAgo iso="2026-12-06T16:41:00Z" text="2026-12-06 16:41" exact="19 min ago" />);
    const time = screen.getByText("2026-12-06 16:41", { exact: false });
    expect(time.tagName).toBe("TIME");
    expect(time).toHaveAttribute("datetime", "2026-12-06T16:41:00Z");
    expect(time).toHaveAttribute("title", "19 min ago");
    expect(time).toHaveTextContent("2026-12-06 16:41 (19 min ago)");
  });
});
