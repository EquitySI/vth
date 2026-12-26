import { cleanup, fireEvent, screen } from "@testing-library/react-native";
import { ScrollView, Text } from "react-native";
import { NoticeLine } from "../message";
import { ReasoningRow } from "../reasoningrow";
import { ToolCall } from "../toolcall";
import { Transcript, nearEnd, windowOf, type TranscriptProps } from "../transcript";
import { renderIn, wrap } from "./harness";

afterEach(async () => {
  jest.restoreAllMocks();
  await cleanup();
});

const rowsOf = (count: number) => Array.from({ length: count }, (_, at) => ({ id: String(at), node: <Text>{`row ${at}`}</Text> }));
const chat = (props: Partial<TranscriptProps> = {}) => <Transcript label="Messages with Chief" rows={rowsOf(3)} {...props} />;
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const jump = () => screen.queryByRole("button", { name: "Jump to latest" });

describe("the window of a long chat", () => {
  it("draws the newest rows, and one step more for each press", () => {
    expect(windowOf(240, 0)).toEqual({ from: 180, step: 60 });
    expect(windowOf(240, 60)).toEqual({ from: 120, step: 60 });
    expect(windowOf(70, 0)).toEqual({ from: 10, step: 10 });
    expect(windowOf(60, 0)).toEqual({ from: 0, step: 0 });
    expect(windowOf(0, 0)).toEqual({ from: 0, step: 0 });
  });

  it("is near the end within 48 points", () => {
    expect(nearEnd(1_000, 452, 500)).toBe(true);
    expect(nearEnd(1_000, 451, 500)).toBe(false);
  });
});

describe("the end of the transcript", () => {
  const scrolled = (y: number, contentHeight = 1_000) =>
    fireEvent.scroll(screen.getByLabelText("Messages with Chief"), {
      nativeEvent: { contentOffset: { x: 0, y }, contentSize: { width: 390, height: contentHeight }, layoutMeasurement: { width: 390, height: 500 } },
    });
  const grown = () => fireEvent(screen.getByLabelText("Messages with Chief"), "contentSizeChange", 390, 1_200);

  // The mock of React Native keeps one function for every test: count from here.
  const toEnd = () => jest.spyOn((ScrollView as unknown as { prototype: { scrollToEnd: () => void } }).prototype, "scrollToEnd").mockClear();

  it("follows what is written while the person is there, and leaves them alone when they moved up", async () => {
    const end = toEnd();
    await renderIn(chat());
    await grown();
    expect(end).toHaveBeenCalledTimes(1);
    expect(end).toHaveBeenLastCalledWith({ animated: false });
    await scrolled(700, 1_200);
    await scrolled(300, 1_200);
    await grown();
    expect(end).toHaveBeenCalledTimes(1);
    await fireEvent.press(button("Jump to latest"));
    await grown();
    expect(end).toHaveBeenCalledTimes(3);
  });

  it("opens away from the end when asked, and stays there", async () => {
    const end = toEnd();
    await renderIn(chat({ openAway: true }));
    await grown();
    expect(end).not.toHaveBeenCalled();
    expect(jump()).toBeTruthy();
  });

  it("offers the way back only when the person moved up", async () => {
    await renderIn(chat());
    await scrolled(500);
    expect(jump()).toBeNull();
    // The content grew below before the list moved to its end: the person did not leave it.
    await scrolled(500, 1_400);
    expect(jump()).toBeNull();
    await scrolled(300, 1_400);
    expect(jump()).toBeTruthy();
    await grown();
    expect(jump()).toBeTruthy();
    await scrolled(880, 1_400);
    expect(jump()).toBeNull();
  });

  it("says a finished answer once, in a line that is only heard", async () => {
    const { rerender } = await renderIn(chat({ busy: true }));
    expect(screen.getByLabelText("Messages with Chief").props.accessibilityState).toEqual({ busy: true });
    await rerender(wrap(chat({ announce: "Chief replied" })));
    expect(screen.getByText("Chief replied")).toBeTruthy();
  });

  it("draws what stands before, after and in place of the rows", async () => {
    const { rerender } = await renderIn(chat({ head: <Text>from a schedule</Text>, tail: <Text>still working</Text>, empty: <Text>nothing yet</Text> }));
    expect(screen.getByText("from a schedule")).toBeTruthy();
    expect(screen.getByText("still working")).toBeTruthy();
    expect(screen.queryByText("nothing yet")).toBeNull();
    await rerender(wrap(chat({ rows: [], empty: <Text>nothing yet</Text> })));
    expect(screen.getByText("nothing yet")).toBeTruthy();
  });
});

describe("the rows of a turn", () => {
  it("open a thought in full, with Show all only when it is longer than twelve lines", async () => {
    await renderIn(<ReasoningRow streaming={false} seconds={12} text="one thought" />);
    expect(screen.queryByText("one thought")).toBeNull();
    await fireEvent.press(button("Thought for 12 s"));
    const text = () => screen.getByText("one thought");
    const lines = (count: number) => fireEvent(text(), "textLayout", { nativeEvent: { lines: Array.from({ length: count }, () => ({})) } });
    await lines(3);
    expect(screen.queryByRole("button", { name: /Show all/ })).toBeNull();
    await lines(12);
    expect(text().props.numberOfLines).toBe(12);
    await fireEvent.press(button("Show all of the thoughts"));
    expect(text().props.numberOfLines).toBeUndefined();
    await fireEvent.press(button("Show less of the thoughts"));
    expect(text().props.numberOfLines).toBe(12);
  });

  it("open a tool call to what it said, eight lines before Show all", async () => {
    await renderIn(<ToolCall kind="run" title="Ran a command" status="done" duration="1.9 s" output={Array.from({ length: 9 }, (_, at) => `line ${at}`).join("\n")} />);
    await fireEvent.press(button("Ran a command Done 1.9 s"));
    expect(screen.getByLabelText("Output").props.style.maxHeight).toBeGreaterThan(0);
    await fireEvent.press(button("Show all of the output"));
    expect(screen.getByLabelText("Output").props.style.maxHeight).toBeUndefined();
    expect(button("Show less of the output")).toBeTruthy();
  });

  it("offer the action of a notice", async () => {
    const onPress = jest.fn();
    await renderIn(<NoticeLine action={{ label: "Use as the agent's default", onPress }}>Harness switched</NoticeLine>);
    await fireEvent.press(button("Use as the agent's default"));
    expect(onPress).toHaveBeenCalledTimes(1);
  });
});
