import { cleanup, fireEvent, screen } from "@testing-library/react-native";
import type { CliEvent } from "../../../api/transport";
import type { ChatMessageRow } from "../../../design/contract/chat";
import { QueueList } from "../../../design/primitives/queuelist";
import { noop, renderIn, wrap } from "../../../design/primitives/__tests__/harness";
import { setWidth } from "../../app-shell/__tests__/width";
import { initialTurn, reduce, stopTurn, storedItems, type Turn } from "../reducer";
import type { ChatItem } from "../rows";
import { DrawnChat, type DrawnProps } from "./drawn";
import { ANSWER, QUESTION, REPLY, SECRETS, STORED, TURN } from "./recordedTurn";

// The states of the open chat that its rows make (design/screens: `chat`). The header, the composer and the sheets are the
// screen's; their states come with it.

const START = Date.parse("2026-12-27T07:56:00Z");
const after = (count: number): Turn => TURN.slice(0, count).reduce((turn, event) => reduce(turn, event, START), initialTurn("s_1", START));
const draw = (props: DrawnProps, locale: "en" | "vi" = "en") => renderIn(<DrawnChat {...props} />, "light", locale);
const button = (name: string | RegExp) => screen.getByRole("button", { name });

beforeEach(() => setWidth(390));
afterEach(cleanup);

/** Every text and every name of what is drawn. */
function said(node: unknown): string[] {
  if (typeof node === "string") {
    return [node];
  }
  if (Array.isArray(node)) {
    return node.flatMap(said);
  }
  if (node === null || typeof node !== "object") {
    return [];
  }
  const { props = {}, children } = node as { props?: Record<string, unknown>; children?: unknown };
  return [...Object.values(props).filter((value): value is string => typeof value === "string"), ...said(children)];
}

/** 240 messages, two a turn. */
const MANY: ChatMessageRow[] = Array.from({ length: 240 }, (_, at) => ({ ...(at % 2 === 0 ? QUESTION : REPLY), id: `m_${at}`, content: `text ${at}` }));

describe("the states of the chat", () => {
  it("chat ready", async () => {
    await draw({ input: { messages: [QUESTION, REPLY], stored: storedItems(STORED) } });
    expect(screen.getByText("Today")).toBeTruthy();
    expect(screen.getByText(ANSWER)).toBeTruthy();
    expect(button("Copy reply")).toBeTruthy();
    expect(screen.getByText("07:56 · claude · sonnet")).toBeTruthy();
    // The turn is over: its calls are one closed line with the failed one named.
    expect(button("3 tool calls 1 failed").props.accessibilityState).toMatchObject({ expanded: false });
  });

  it("chat ready in Vietnamese", async () => {
    await draw({ input: { messages: [QUESTION, REPLY], stored: storedItems(STORED) } }, "vi");
    expect(screen.getByText("Hôm nay")).toBeTruthy();
    expect(button("3 lần dùng công cụ 1 lỗi")).toBeTruthy();
    expect(screen.getAllByText("Đã suy nghĩ")).toHaveLength(2);
    // The answer is the agent's: no word of it is translated.
    expect(screen.getByText(ANSWER)).toBeTruthy();
  });

  it.each([390, 834])("chat ready keeps a readable column at a width of %i", async (width) => {
    setWidth(width);
    await draw({ input: { messages: [QUESTION, REPLY] } });
    expect(screen.getByLabelText("Messages with Chief").props.contentContainerStyle).toMatchObject({ maxWidth: 760, width: "100%" });
  });

  it("chat large", async () => {
    await draw({ input: { messages: MANY } });
    expect(screen.getAllByTestId("transcript-row")).toHaveLength(60);
    expect(screen.queryByText("text 179")).toBeNull();
    expect(screen.getByText("text 180")).toBeTruthy();
    await fireEvent.press(button("Show 60 earlier"));
    expect(screen.getAllByTestId("transcript-row")).toHaveLength(120);
    await fireEvent.press(button("Show 60 earlier"));
    await fireEvent.press(button("Show 60 earlier"));
    expect(screen.getAllByTestId("transcript-row")).toHaveLength(240);
    expect(screen.queryByRole("button", { name: /earlier/ })).toBeNull();
  });

  it("chat large in Vietnamese", async () => {
    await draw({ input: { messages: MANY } }, "vi");
    expect(button("Hiện thêm 60 tin cũ hơn")).toBeTruthy();
  });

  it("chat large-away", async () => {
    await draw({ input: { messages: MANY }, log: { openAway: true } });
    await fireEvent.press(button("Jump to latest"));
    expect(screen.queryByRole("button", { name: "Jump to latest" })).toBeNull();
  });

  it("chat large-away in Vietnamese", async () => {
    await draw({ input: { messages: MANY }, log: { openAway: true } }, "vi");
    expect(button("Về tin mới nhất")).toBeTruthy();
  });

  it("chat realtime", async () => {
    // Every event of the turn is drawn, one after the other, without a step that fails.
    const { rerender } = await draw({ input: { turn: after(0) } });
    const shown: number[] = [];
    for (let count = 1; count <= TURN.length; count += 1) {
      await rerender(wrap(<DrawnChat input={{ turn: after(count) }} />));
      shown.push(screen.getAllByTestId("transcript-row").length);
    }
    expect(shown[0]).toBe(1);
    expect([...shown].sort((a, b) => a - b)).toEqual(shown);
    expect(shown[shown.length - 1]).toBe(9);
  });

  it("chat realtime in Vietnamese", async () => {
    const { rerender } = await draw({ input: { turn: after(4) } }, "vi");
    expect(button(/^Đang suy nghĩ/)).toBeTruthy();
    await rerender(wrap(<DrawnChat input={{ turn: after(TURN.length) }} />, "light", "vi"));
    expect(screen.queryByRole("button", { name: /^Đang suy nghĩ/ })).toBeNull();
    expect(screen.getAllByText("Đã suy nghĩ")).toHaveLength(2);
  });

  it("chat streaming-reasoning", async () => {
    await draw({ input: { turn: after(4) } });
    const row = button(/^Thinking/);
    expect(row.props.accessibilityState).toMatchObject({ busy: true, expanded: false });
    // Closed, it shows the last line of the thought; open, all of it.
    expect(screen.getByText("I look at")).toBeTruthy();
    await fireEvent.press(row);
    expect(screen.getByText("I look at")).toBeTruthy();
  });

  it("chat streaming-reasoning in Vietnamese", async () => {
    await draw({ input: { turn: after(4) } }, "vi");
    expect(button(/^Đang suy nghĩ/)).toBeTruthy();
  });

  it("chat streaming-tools", async () => {
    await draw({ input: { turn: after(6) } });
    const call = button("Ran a command Running");
    await fireEvent.press(call);
    expect(screen.getByText("No output yet")).toBeTruthy();
    expect(screen.getByText("The full input and output are on the PC.")).toBeTruthy();
    await cleanup();
    // Two calls in a row fold, and the line is open while one of them runs.
    const running = { event: "tool", item: { id: "3", kind: "tool", at: "2026-12-27T07:56:03Z", name: "Read", input: "~/a.py", output: "", state: "running" } } as CliEvent;
    await draw({ input: { turn: reduce(after(7), running, START) } });
    expect(button("2 tool calls").props.accessibilityState).toMatchObject({ expanded: true });
    expect(button("Read a file Running")).toBeTruthy();
  });

  it("chat streaming-tools in Vietnamese", async () => {
    await draw({ input: { turn: after(6) } }, "vi");
    await fireEvent.press(button("Đã chạy một lệnh Đang chạy"));
    expect(screen.getByText("Chưa có kết quả")).toBeTruthy();
    expect(screen.getByText("Toàn bộ đầu vào và kết quả nằm trên PC.")).toBeTruthy();
  });

  it("chat streaming-output", async () => {
    await draw({ input: { turn: after(TURN.length - 1) } });
    expect(screen.getByText("Paper is up")).toBeTruthy();
    expect(screen.getByTestId("caret")).toBeTruthy();
    // A reply that is not finished has nothing to copy yet.
    expect(screen.queryByRole("button", { name: "Copy reply" })).toBeNull();
  });

  it("chat streaming-output in Vietnamese", async () => {
    await draw({ input: { turn: after(TURN.length - 1) } }, "vi");
    expect(screen.getByText("Paper is up")).toBeTruthy();
    expect(screen.getByTestId("caret")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Sao chép câu trả lời" })).toBeNull();
  });

  it("chat stopped", async () => {
    await draw({ input: { turn: stopTurn(after(TURN.length - 1)) } });
    expect(screen.getByText("Paper is up")).toBeTruthy();
    expect(screen.queryByTestId("caret")).toBeNull();
    expect(screen.getByText("Stopped by you")).toBeTruthy();
  });

  it("chat stopped in Vietnamese", async () => {
    await draw({ input: { turn: stopTurn(after(TURN.length - 1)) } }, "vi");
    expect(screen.getByText("Bạn đã dừng")).toBeTruthy();
  });

  it("chat queued", async () => {
    const waits: ChatItem = { id: "q_1", kind: "user", at: "", text: "Then the fees.", attachments: [], queued: true };
    await draw({ items: [waits] });
    expect(screen.getByText("Then the fees.")).toBeTruthy();
    expect(screen.getByText("Queued")).toBeTruthy();
  });

  it("chat queued in Vietnamese", async () => {
    await draw({ items: [{ id: "q_1", kind: "user", at: "", text: "Cancel", attachments: [], queued: true }] }, "vi");
    expect(screen.getByText("Đang chờ")).toBeTruthy();
    // What the person wrote stays as they wrote it.
    expect(screen.getByText("Cancel")).toBeTruthy();
  });

  it("chat tool-failed", async () => {
    await draw({ input: { turn: after(9) } });
    await fireEvent.press(button("3 tool calls 1 failed"));
    await fireEvent.press(button("Ran a command Failed"));
    expect(screen.getByText("cat: a file on the PC: No such file")).toBeTruthy();
    // The call whose output was only paths says where the output is, and nothing else.
    await fireEvent.press(button("Read a file Done"));
    expect(screen.queryByText("Output")).toBeNull();
    expect(screen.getAllByText("The full input and output are on the PC.")).toHaveLength(2);
  });

  it("chat tool-failed in Vietnamese", async () => {
    await draw({ input: { turn: after(9) } }, "vi");
    await fireEvent.press(button("3 lần dùng công cụ 1 lỗi"));
    expect(button("Đã chạy một lệnh Lỗi")).toBeTruthy();
    expect(button("Đã đọc một tệp Xong")).toBeTruthy();
  });

  it("chat agent-to-agent", async () => {
    const onOpen = jest.fn();
    await draw({ input: { turn: after(11) }, onOpen });
    expect(screen.getByLabelText("Chief to Researcher, replied")).toBeTruthy();
    expect(screen.getByLabelText("Researcher to Chief, replied")).toBeTruthy();
    expect(screen.getByText("Read a file on the PC and tell me the Sharpe.")).toBeTruthy();
    const links = screen.getAllByRole("link", { name: "Open Researcher's chat" });
    expect(links).toHaveLength(2);
    await fireEvent.press(links[0]!);
    expect(onOpen).toHaveBeenCalledWith("/chat?bot=researcher");
  });

  it("chat agent-to-agent in Vietnamese", async () => {
    await draw({ input: { turn: after(11) } }, "vi");
    expect(screen.getByLabelText("Chief gửi Researcher, đã trả lời")).toBeTruthy();
    expect(screen.getAllByRole("link", { name: "Mở chat của Researcher" })).toHaveLength(2);
  });

  it("chat send-failed", async () => {
    const onRetry = jest.fn();
    const onSwitch = jest.fn();
    await draw({ input: { turn: { ...after(9), phase: "failed", error: "The PC did not answer in /home/someone/work." } }, onRetry, onSwitch });
    expect(screen.getByLabelText("The reply failed")).toBeTruthy();
    expect(screen.getByText("The PC did not answer in a file on the PC.")).toBeTruthy();
    await fireEvent.press(button("Retry"));
    await fireEvent.press(button("Switch harness"));
    expect(onRetry).toHaveBeenCalledTimes(1);
    expect(onSwitch).toHaveBeenCalledTimes(1);
  });

  it("chat send-failed in Vietnamese", async () => {
    await draw({ input: { messages: [QUESTION, { ...REPLY, content: "The reply failed (HARNESS_FAILED)." }] }, onRetry: noop, onSwitch: noop }, "vi");
    expect(screen.getAllByText("Trả lời bị lỗi").length).toBeGreaterThan(0);
    expect(screen.getByText("Harness không trả lời được.")).toBeTruthy();
    expect(button("Thử lại")).toBeTruthy();
    expect(button("Đổi harness")).toBeTruthy();
  });
});

describe("what a turn shows of the PC", () => {
  it.each(["en", "vi"] as const)("is no command line and no path, in no text and no name, with every row open (%s)", async (locale) => {
    // The question and the answer are the chat itself; all other rows are drawn.
    const rows = { turn: { ...after(TURN.length), text: "" }, messages: [] };
    await draw({ input: rows }, locale);
    for (const row of screen.getAllByRole("button")) {
      await fireEvent.press(row);
    }
    for (const row of screen.getAllByRole("button").filter((entry) => entry.props.accessibilityState?.expanded === false)) {
      await fireEvent.press(row);
    }
    const words = said(screen.toJSON()).join("\n");
    expect(words).toContain("BTC/USDT");
    expect(words).toContain("1.25");
    for (const secret of SECRETS) {
      expect(words).not.toContain(secret);
    }
  });
});

const TWO = [
  { id: "f_1", text: "Then the fees." },
  { id: "f_2", text: "And the table." },
];
const queue = (props: Partial<Parameters<typeof QueueList>[0]>, locale: "en" | "vi" = "en") =>
  renderIn(<QueueList items={TWO} onEdit={noop} onRemove={noop} onSendNow={noop} {...props} />, "light", locale);

describe("the states of the follow-ups", () => {
  it("chat-composer queued", async () => {
    const onRemove = jest.fn();
    const onSendNow = jest.fn();
    await queue({ onRemove, onSendNow });
    expect(screen.getByText("Queued follow-ups (2)")).toBeTruthy();
    await fireEvent.press(button("Remove follow-up 1"));
    await fireEvent.press(button("Send now: follow-up 2"));
    expect(onRemove).toHaveBeenCalledWith("f_1");
    expect(onSendNow).toHaveBeenCalledWith("f_2");
    expect(screen.queryByText("Paused: Send now or Resume")).toBeNull();
  });

  it("chat-composer queue-paused", async () => {
    const onResume = jest.fn();
    await queue({ paused: true, onResume });
    expect(screen.getByText("Paused: Send now or Resume")).toBeTruthy();
    await fireEvent.press(button("Resume"));
    expect(onResume).toHaveBeenCalledTimes(1);
  });

  it("chat-composer queue-edit", async () => {
    const onEdit = jest.fn();
    await queue({ onEdit });
    await fireEvent.press(button("Edit follow-up 2"));
    await fireEvent.changeText(screen.getByLabelText("Edit follow-up 2"), "  And both tables. ");
    await fireEvent.press(button("Save follow-up 2"));
    expect(onEdit).toHaveBeenCalledWith("f_2", "And both tables.");
    // Cancel, and a text that was emptied, change nothing.
    await fireEvent.press(button("Edit follow-up 1"));
    await fireEvent.press(button("Cancel the edit of follow-up 1"));
    await fireEvent.press(button("Edit follow-up 1"));
    await fireEvent.changeText(screen.getByLabelText("Edit follow-up 1"), " ");
    await fireEvent.press(button("Save follow-up 1"));
    expect(onEdit).toHaveBeenCalledTimes(1);
  });

  it("chat-composer queued, queue-paused and queue-edit in Vietnamese", async () => {
    await queue({ paused: true, onResume: noop, editing: "f_1" }, "vi");
    expect(screen.getByText("Tin nhắn tiếp theo đang chờ (2)")).toBeTruthy();
    expect(screen.getByText("Đã tạm dừng: chọn Gửi ngay hoặc Tiếp tục")).toBeTruthy();
    expect(screen.getByLabelText("Sửa tin nhắn đang chờ 1").props.value).toBe("Then the fees.");
    expect(button("Gửi ngay: tin nhắn đang chờ 2")).toBeTruthy();
  });

  it("draws nothing when none waits", async () => {
    await queue({ items: [] });
    expect(screen.toJSON()).toBeNull();
  });
});
