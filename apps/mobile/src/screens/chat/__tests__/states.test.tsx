import { cleanup, fireEvent, screen, within } from "@testing-library/react-native";
import type { CliEvent } from "../../../api/transport";
import { setWidth } from "../../app-shell/__tests__/width";
import { failure } from "../../shared/__tests__/pc";
import { CHAT, HOLD_MS, NOW, TALK, box, button, computer, goTo, messageOf, noButton, openPlace, settle, wait, work, write, type Computer } from "./place";
import { ANSWER, SECRETS, TURN } from "./recordedTurn";

// Every state of the open chat (design/screens: `chat`), through the real screen over a paired computer, in both languages.
// The states of New chat are in NewChatView.test.tsx, and those of a reply's own drawings in markdown.test.tsx.

let on: Computer;

beforeEach(() => {
  jest.useFakeTimers({ now: NOW });
  on = computer();
  setWidth(390);
});
afterEach(async () => {
  await cleanup();
  jest.useRealTimers();
});

type Locale = "en" | "vi";
type Words = (en: string, vi: string) => string;

/** One state, titled as the design names it, in English and in Vietnamese. */
function state(name: string, draw: (w: Words, locale: Locale) => Promise<void>) {
  it(`chat ${name}`, () => draw((en) => en, "en"));
  it(`chat ${name} in Vietnamese`, () => draw((_en, vi) => vi, "vi"));
}

const ASK = "And the fees?";
/** The question is out and the first `count` events of the recorded turn are in. */
async function ask(count: number, locale: Locale, text = ASK) {
  await openPlace(on, { session: "s_1" }, locale);
  await write(text);
  await on.tell(...TURN.slice(0, count));
  await wait(HOLD_MS);
}
const rows = () => screen.getAllByTestId("transcript-row").length;
/** The rows of the talk that was there before. */
const BEFORE = 8;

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
const MANY = Array.from({ length: 240 }, (_, at) => messageOf(`m_${at}`, at % 2 === 0 ? "user" : "assistant", `text ${at}`));

describe("the states of the chat", () => {
  state("ready", async (w, locale) => {
    await openPlace(on, { session: "s_1" }, locale);
    expect(screen.getByRole("header", { name: "Chief" })).toBeTruthy();
    expect(button(`${w("Switch chat", "Đổi chat")}: Paper overnight`)).toBeTruthy();
    expect(screen.getByText(w("Today", "Hôm nay"))).toBeTruthy();
    // The answer is the agent's: no word of it is translated.
    expect(screen.getByText(ANSWER)).toBeTruthy();
    expect(button(w("Copy reply", "Sao chép câu trả lời"))).toBeTruthy();
    expect(screen.getByText("07:56 · claude · sonnet")).toBeTruthy();
    // The turn is over: its calls are one closed line with the failed one named.
    expect(button(w("3 tool calls 1 failed", "3 lần dùng công cụ 1 lỗi")).props.accessibilityState).toMatchObject({ expanded: false });
    expect(screen.getAllByText(w("Thought", "Đã suy nghĩ"))).toHaveLength(2);
    expect(box().props.placeholder).toBe(w("Ask Chief", "Hỏi Chief"));
    expect(button(/^Sonnet 5\.5/)).toBeTruthy();
    // Under the box stands the computer, and nothing else.
    expect(screen.getByText("workstation")).toBeTruthy();
    // Nothing serves a voice message or a file from here.
    expect(noButton(/Attach|Voice|Đính kèm/)).toBeNull();
  });

  it.each([390, 834])("chat ready keeps a readable column at a width of %i", async (width) => {
    setWidth(width);
    await openPlace(on);
    expect(screen.getByLabelText("Messages with Chief").props.contentContainerStyle).toMatchObject({ maxWidth: 760, width: "100%" });
  });

  state("loading", async (w, locale) => {
    on.silent("chat sessions");
    await openPlace(on, { session: "s_1" }, locale);
    expect(screen.getByLabelText(w("Loading the messages", "Đang tải tin nhắn"))).toBeTruthy();
    expect(screen.getByRole("header", { name: "Chat" })).toBeTruthy();
    expect(screen.queryByLabelText(w("Message", "Tin nhắn"))).toBeNull();
    await fireEvent.press(button(w("Chats", "Chat")));
    expect(on.gone).toEqual(["/chat"]);
  });

  state("slow", async (w, locale) => {
    on.silent("chat sessions");
    await openPlace(on, { session: "s_1" }, locale);
    expect(screen.queryByText(w("Still working...", "Vẫn đang xử lý..."))).toBeNull();
    await wait(10_000);
    expect(screen.getByText(w("Still working...", "Vẫn đang xử lý..."))).toBeTruthy();
  });

  state("opening", async (w, locale) => {
    on.silent("chat sessions show");
    await openPlace(on, { session: "s_1" }, locale);
    // The list knows the chat: its title is there before its messages are.
    expect(screen.getByText("Paper overnight")).toBeTruthy();
    expect(screen.getByLabelText(w("Loading the messages", "Đang tải tin nhắn"))).toBeTruthy();
  });

  state("empty", async (w, locale) => {
    on.stores("s_1", []);
    await openPlace(on, { session: "s_1" }, locale);
    expect(screen.getByText(w("Ask Chief", "Hỏi Chief"))).toBeTruthy();
    const question = w("Explain the drawdown of my last run", "Giải thích mức sụt giảm của lần chạy gần nhất");
    await fireEvent.press(button(question));
    // It is written, not sent, in the words the person read.
    expect(box().props.value).toBe(question);
    expect(on.texts()).toEqual([]);
  });

  state("empty-no-chats", async (w, locale) => {
    on.lists([]);
    await openPlace(on, {}, locale);
    expect(screen.getByText(w("No chats yet", "Chưa có chat nào"))).toBeTruthy();
    await fireEvent.press(screen.getAllByRole("button", { name: w("New chat", "Chat mới") })[0]!);
    expect(on.gone).toEqual(["/chat?new=1"]);
  });

  state("error", async (w, locale) => {
    const show = on.pc.answers["chat sessions show"];
    on.pc.answers["chat sessions show"] = failure("SERVER", "The chat store is locked.");
    on.pc.answers["chat sessions list"] = failure("SERVER", "The chat store is locked.");
    await openPlace(on, { session: "s_1" }, locale);
    expect(screen.getByText(w("The chat did not open", "Không mở được chat"))).toBeTruthy();
    expect(screen.getByText("The chat store is locked.")).toBeTruthy();
    on.pc.answers["chat sessions show"] = show;
    await fireEvent.press(button(w("Try again", "Thử lại")));
    await settle();
    expect(screen.getByText(ANSWER)).toBeTruthy();
  });

  state("opening-failed", async (w, locale) => {
    on.pc.answers["chat sessions show"] = failure("SERVER", "The chat store is locked.");
    await openPlace(on, { session: "s_1" }, locale);
    expect(screen.getByText("Paper overnight")).toBeTruthy();
    expect(screen.getByText(w("The chat did not open", "Không mở được chat"))).toBeTruthy();
    // Another chat is one press away.
    await fireEvent.press(button(`${w("Switch chat", "Đổi chat")}: Paper overnight`));
    await fireEvent.press(button(/^Morning check/));
    expect(on.gone).toEqual(["/chat?session=s_morning"]);
  });

  state("large", async (w, locale) => {
    on.stores("s_1", MANY);
    await openPlace(on, { session: "s_1" }, locale);
    const earlier = w("Show 60 earlier", "Hiện thêm 60 tin cũ hơn");
    expect(rows()).toBe(60);
    expect(screen.queryByText("text 179")).toBeNull();
    expect(screen.getByText("text 180")).toBeTruthy();
    await fireEvent.press(button(earlier));
    expect(rows()).toBe(120);
    await fireEvent.press(button(earlier));
    await fireEvent.press(button(earlier));
    expect(rows()).toBe(240);
    expect(noButton(earlier)).toBeNull();
  });

  state("large-away", async (w, locale) => {
    on.stores("s_1", MANY);
    await openPlace(on, { session: "s_1" }, locale);
    const latest = w("Jump to latest", "Về tin mới nhất");
    const log = screen.getByLabelText(w("Messages with Chief", "Tin nhắn với Chief"));
    const to = (y: number) => fireEvent.scroll(log, { nativeEvent: { contentOffset: { x: 0, y }, contentSize: { height: 9_000, width: 390 }, layoutMeasurement: { height: 600, width: 390 } } });
    await to(8_400);
    expect(noButton(latest)).toBeNull();
    await to(3_000);
    await fireEvent.press(button(latest));
    expect(noButton(latest)).toBeNull();
  });

  state("realtime", async (w, locale) => {
    await openPlace(on, { session: "s_1" }, locale);
    // Another device asks: this one sees the work, then the answer, and nobody pressed anything.
    on.says("s_1", { work: work("working", "reading"), updated_at: NOW.toISOString() });
    on.stores("s_1", [...TALK, messageOf("m_3", "user", "Asked on the tablet", 60)]);
    await wait(15_000);
    expect(screen.getByText("Asked on the tablet")).toBeTruthy();
    expect(screen.getByText(w("Reading", "Đang đọc"))).toBeTruthy();
    on.says("s_1", { work: { ...work("done"), since: new Date(NOW.getTime() + 20_000).toISOString() } });
    on.stores("s_1", [...TALK, messageOf("m_3", "user", "Asked on the tablet", 60), messageOf("m_4", "assistant", "Read on the phone", 70)]);
    await wait(5_000);
    expect(screen.getByText("Read on the phone")).toBeTruthy();
    expect(screen.queryByText(w("Reading", "Đang đọc"))).toBeNull();
    expect(on.texts()).toEqual([]);
  });

  state("working", async (w, locale) => {
    on.says("s_1", { work: work("working", "searching") });
    await openPlace(on, { session: "s_1" }, locale);
    expect(screen.getByText(w("Searching", "Đang tìm"))).toBeTruthy();
    // The work is not of this device: nothing here stops it, and what is written waits its turn.
    expect(noButton(w("Stop", "Dừng"))).toBeNull();
    await write(ASK, w("Queue", "Xếp hàng"));
    expect(on.texts()).toEqual([]);
    expect(screen.getByText(w("Queued follow-ups (1)", "Tin nhắn tiếp theo đang chờ (1)"))).toBeTruthy();
  });

  state("waiting", async (w, locale) => {
    on.says("s_1", { work: work("waiting") });
    await openPlace(on, { session: "s_1" }, locale);
    expect(screen.getByText(w("Asks for your approval", "Đang xin bạn duyệt"))).toBeTruthy();
    expect(
      screen.getByText(
        w(
          "A yes in this chat does not approve it. Do it yourself on the computer, or write below how to go on.",
          "Trả lời đồng ý trong chat này không phải là phê duyệt. Hãy tự làm trên máy tính, hoặc viết bên dưới cách làm tiếp.",
        ),
      ),
    ).toBeTruthy();
    // It waits for the person: a message goes at once.
    await write(ASK);
    expect(on.texts()).toEqual([ASK]);
  });

  state("streaming-reasoning", async (w, locale) => {
    await ask(4, locale);
    const row = button(/^(Thinking|Đang suy nghĩ)/);
    expect(row.props.accessibilityState).toMatchObject({ busy: true, expanded: false });
    // Closed, it shows the last line of the thought; open, all of it.
    expect(screen.getByText("I look at")).toBeTruthy();
    await fireEvent.press(row);
    expect(screen.getByText("I look at")).toBeTruthy();
    expect(button(w("Stop", "Dừng"))).toBeTruthy();
  });

  state("streaming-tools", async (w, locale) => {
    await ask(6, locale);
    await fireEvent.press(button(w("Ran a command Running", "Đã chạy một lệnh Đang chạy")));
    expect(screen.getByText(w("No output yet", "Chưa có kết quả"))).toBeTruthy();
    expect(screen.getByText(w("The full input and output are on the PC.", "Toàn bộ đầu vào và kết quả nằm trên PC."))).toBeTruthy();
    // Two calls in a row fold, and the line is open while one of them runs.
    await on.tell({ event: "tool", seq: 60, item: { id: "3", kind: "tool", at: "2026-12-27T07:56:03Z", name: "Read", input: "~/a.py", output: "", state: "running" } } as CliEvent);
    await wait(100);
    expect(button(w("2 tool calls", "2 lần dùng công cụ")).props.accessibilityState).toMatchObject({ expanded: true });
    expect(button(w("Read a file Running", "Đã đọc một tệp Đang chạy"))).toBeTruthy();
  });

  state("streaming-output", async (w, locale) => {
    await ask(TURN.length - 1, locale);
    expect(screen.getByText("Paper is up")).toBeTruthy();
    expect(screen.getByTestId("caret")).toBeTruthy();
    // A reply that is not finished has nothing to copy yet: the one button is of the answer before it.
    expect(screen.getAllByRole("button", { name: w("Copy reply", "Sao chép câu trả lời") })).toHaveLength(1);
  });

  it("draws every event of a turn, one after the other, without a row that goes away", async () => {
    await openPlace(on);
    await write(ASK);
    const shown: number[] = [];
    for (const event of TURN) {
      await on.tell(event);
      await wait(100);
      shown.push(rows() - BEFORE);
    }
    expect(shown[0]).toBe(1);
    expect([...shown].sort((a, b) => a - b)).toEqual(shown);
    expect(shown.at(-1)).toBe(9);
  });

  state("stopped", async (w, locale) => {
    await ask(TURN.length - 1, locale);
    await fireEvent.press(button(w("Stop", "Dừng")));
    await on.cancelled();
    await wait(HOLD_MS);
    expect(on.streams.cancels).toHaveBeenCalledTimes(1);
    expect(screen.getByText("Paper is up")).toBeTruthy();
    expect(screen.queryByTestId("caret")).toBeNull();
    expect(screen.getByText(w("Stopped by you", "Bạn đã dừng"))).toBeTruthy();
  });

  state("queued", async (w, locale) => {
    await ask(4, locale);
    await write("Then the table.", w("Queue", "Xếp hàng"));
    await wait(HOLD_MS);
    // What the person wrote stays as they wrote it, also when it is a word of the app.
    await write("Cancel", w("Queue", "Xếp hàng"));
    expect(screen.getByText(w("Queued follow-ups (2)", "Tin nhắn tiếp theo đang chờ (2)"))).toBeTruthy();
    expect(screen.getByText("Then the table.")).toBeTruthy();
    expect(screen.getByText("Cancel")).toBeTruthy();
    expect(on.texts()).toEqual([ASK]);
    // They go one after the other, in their order, each when the turn before it is over.
    await on.ends("s_1", ASK, "The fees are 12.");
    expect(on.texts()).toEqual([ASK, "Then the table."]);
    expect(screen.getByText(w("Queued follow-ups (1)", "Tin nhắn tiếp theo đang chờ (1)"))).toBeTruthy();
    await on.ends("s_1", "Then the table.", "Here is the table.");
    expect(on.texts()).toEqual([ASK, "Then the table.", "Cancel"]);
    expect(screen.queryByText(w("Queued follow-ups (1)", "Tin nhắn tiếp theo đang chờ (1)"))).toBeNull();
  });

  state("tool-failed", async (w, locale) => {
    on.stores("s_1", []);
    await ask(9, locale);
    await fireEvent.press(button(w("3 tool calls 1 failed", "3 lần dùng công cụ 1 lỗi")));
    await fireEvent.press(button(w("Ran a command Failed", "Đã chạy một lệnh Lỗi")));
    expect(screen.getByText(w("cat: a file on the PC: No such file", "cat: một tệp trên PC: No such file"))).toBeTruthy();
    // The call whose output was only paths says where the output is, and nothing else.
    await fireEvent.press(button(w("Read a file Done", "Đã đọc một tệp Xong")));
    expect(screen.queryByText(w("Output", "Kết quả"))).toBeNull();
    expect(screen.getAllByText(w("The full input and output are on the PC.", "Toàn bộ đầu vào và kết quả nằm trên PC."))).toHaveLength(2);
  });

  state("agent-to-agent", async (w, locale) => {
    await openPlace(on, { session: "s_1" }, locale);
    expect(screen.getByLabelText(w("Chief to Researcher, replied", "Chief gửi Researcher, đã trả lời"))).toBeTruthy();
    expect(screen.getByLabelText(w("Researcher to Chief, replied", "Researcher gửi Chief, đã trả lời"))).toBeTruthy();
    expect(screen.getByText(w("Read a file on the PC and tell me the Sharpe.", "Read một tệp trên PC and tell me the Sharpe."))).toBeTruthy();
    const links = screen.getAllByRole("link", { name: w("Open Researcher's chat", "Mở chat của Researcher") });
    expect(links).toHaveLength(2);
    await fireEvent.press(links[0]!);
    // The newest chat of that agent.
    expect(on.gone).toEqual(["/chat?session=s_morning"]);
  });

  state("send-failed", async (w, locale) => {
    await ask(9, locale);
    await on.tell({ event: "error", seq: 90, error: { code: "HARNESS_FAILED", message: "The harness wrote to /home/someone/log.txt and stopped." } } as CliEvent);
    on.streams.finish({ ok: false, schema: "vt.error.v1", error: { code: "HARNESS_FAILED", message: "The harness stopped." } } as never);
    await wait(100);
    expect(screen.getAllByText(w("The reply failed", "Trả lời bị lỗi")).length).toBeGreaterThan(0);
    expect(screen.getByText(w("The harness wrote to a file on the PC and stopped.", "The harness wrote to một tệp trên PC and stopped."))).toBeTruthy();
    // Another harness is one press away: the sheet opens at the harnesses.
    await fireEvent.press(button(w("Switch harness", "Đổi harness")));
    await settle();
    const sheet = within(screen.getByTestId("bottom-sheet"));
    expect(sheet.getByText("Codex")).toBeTruthy();
    // One press of Retry sends the text once more.
    await fireEvent.press(button(w("Retry", "Thử lại")));
    await settle();
    expect(on.texts()).toEqual([ASK, ASK]);
  });

  state("slow-turn", async (w, locale) => {
    await ask(4, locale);
    expect(screen.queryByText(w("Still working...", "Vẫn đang xử lý..."))).toBeNull();
    await wait(5_000);
    expect(screen.getByText(w("Still working...", "Vẫn đang xử lý..."))).toBeTruthy();
    await on.tell(TURN[4]!);
    await wait(100);
    expect(screen.queryByText(w("Still working...", "Vẫn đang xử lý..."))).toBeNull();
  });

  state("harness-not-ready", async (w, locale) => {
    on.says("s_1", { harness: "gemini", model: "pro" });
    await openPlace(on, { session: "s_1" }, locale);
    expect(screen.getByText(w("Set up on your PC", "Thiết lập trên PC của bạn"))).toBeTruthy();
    expect(
      screen.getByText(
        w("The harness Gemini is not signed in on the PC. Sign in there, or pick another harness.", "Harness Gemini chưa đăng nhập trên PC. Hãy đăng nhập ở đó, hoặc chọn harness khác."),
      ),
    ).toBeTruthy();
    expect(box().props.editable).toBe(false);
    // The model button still works: another harness is the way on.
    await fireEvent.press(button(/Gemini|pro/));
    await fireEvent.press(button(/(Switch harness|Đổi harness)$/));
    await fireEvent.press(button(/Codex/));
    await settle();
    expect(box().props.editable).toBe(true);
    await write(ASK);
    expect(on.streams.streamed()).toEqual([["chat", "send", "--ndjson", "--harness", "codex", "--", "s_1", ASK]]);
  });

  state("bot-off", async (w, locale) => {
    await openPlace(on, { session: "s_risk" }, locale);
    expect(screen.getAllByText(w("Risk watcher is off", "Risk watcher đang tắt")).length).toBeGreaterThan(0);
    expect(screen.getByText(w("Agent off", "Agent đang tắt"))).toBeTruthy();
    expect(box().props.editable).toBe(false);
    expect(button(w("Send", "Gửi"))).toBeDisabled();
  });

  state("scheduled", async (w, locale) => {
    await openPlace(on, { session: "s_morning" }, locale);
    expect(screen.getByText(w("Scheduled", "Theo lịch"))).toBeTruthy();
    await fireEvent.press(button(/^(Open schedule|Mở lịch chạy)/));
    expect(on.gone).toEqual(["/agents/schedules?schedule=researcher%3Amorning"]);
  });

  state("sessions-open", async (w, locale) => {
    await openPlace(on, { session: "s_1" }, locale);
    await fireEvent.press(button(`${w("Switch chat", "Đổi chat")}: Paper overnight`));
    const sheet = within(screen.getByTestId("bottom-sheet"));
    for (const group of ["Chief", w("Risk watcher (off)", "Risk watcher (đang tắt)"), "Researcher", w("Plain chats", "Chat thường")]) {
      expect(sheet.getAllByText(group).length).toBeGreaterThan(0);
    }
    // Home is the first of its agent.
    expect(sheet.getAllByText(/^(Home|Trang chủ|Paper overnight)$/).map((title) => title.props.children)).toEqual([w("Home", "Trang chủ"), "Paper overnight"]);
    await fireEvent.press(sheet.getByRole("button", { name: /^Plain question/ }));
    expect(on.gone).toEqual(["/chat?session=s_plain"]);
    expect(screen.queryByTestId("bottom-sheet")).toBeNull();
  });

  state("reply-elsewhere", async (w, locale) => {
    await ask(4, locale);
    await goTo("/chat?session=s_morning");
    await settle();
    expect(screen.getByText(w('A reply is being written in "Paper overnight".', 'Đang có câu trả lời trong "Paper overnight".'))).toBeTruthy();
    // It does not hold this chat.
    await write("And today?");
    expect(on.texts()).toEqual([ASK, "And today?"]);
    await fireEvent.press(button(w("Open it", "Mở")));
    expect(on.gone.at(-1)).toBe("/chat?session=s_1");
  });

  const searchFor = async (words: string, w: Words, locale: Locale) => {
    await openPlace(on, { session: "s_1" }, locale);
    await fireEvent.press(button(`${w("Switch chat", "Đổi chat")}: Paper overnight`));
    await fireEvent.changeText(screen.getByLabelText(w("Search chats", "Tìm chat")), words);
  };
  const hit = (session_id: string, session_title: string, content: string) => ({ message_id: "m_5", session_id, session_title, harness: "claude", model: "sonnet", role: "assistant", content, created_at: NOW.toISOString() });

  state("search", async (w, locale) => {
    on.pc.answers["chat search"] = { query: "sharpe", items: [hit("s_plain", "Plain question", "The sharpe ratio is 1.4 over the quarter."), hit("s_gone", "An older one", "No sharpe here.")] };
    await searchFor("sharpe", w, locale);
    expect(screen.getByText(w("Searching the chats…", "Đang tìm trong chat…"))).toBeTruthy();
    await wait(300);
    const sheet = within(screen.getByTestId("bottom-sheet"));
    expect(sheet.getByText(w('2 chats with "sharpe"', '2 chat có "sharpe"'))).toBeTruthy();
    expect(sheet.getByText("The sharpe ratio is 1.4 over the quarter.")).toBeTruthy();
    expect(sheet.queryByText("Morning check")).toBeNull();
    // One that the list of the newest chats does not have opens too.
    expect(sheet.getByText(w("Older chats", "Chat cũ hơn"))).toBeTruthy();
    await fireEvent.press(sheet.getByRole("button", { name: /^An older one/ }));
    expect(on.gone).toEqual(["/chat?session=s_gone"]);
  });

  state("search-short", async (w, locale) => {
    await searchFor("s", w, locale);
    await wait(1_000);
    expect(screen.getByText(w("Type at least 2 characters to search.", "Gõ ít nhất 2 ký tự để tìm."))).toBeTruthy();
    expect(on.pc.sent().filter((argv) => argv[1] === "search")).toEqual([]);
  });

  state("search-empty", async (w, locale) => {
    on.pc.answers["chat search"] = { query: "zebra", items: [] };
    await searchFor("zebra", w, locale);
    await wait(300);
    expect(screen.getByText(w('No chat has "zebra" in its title or messages.', 'Không chat nào có "zebra" trong tiêu đề hay tin nhắn.'))).toBeTruthy();
  });

  state("search-error", async (w, locale) => {
    on.pc.answers["chat search"] = failure("SERVER", "The index is locked.");
    await searchFor("zebra", w, locale);
    await wait(300);
    expect(screen.getByText(w("The search did not finish. The index is locked. Change the words to search again.", "Chưa tìm xong. The index is locked. Đổi từ khóa để tìm lại."))).toBeTruthy();
  });

  const menu = async (w: Words, item: string) => {
    await fireEvent.press(button(w("Chat actions", "Thao tác với chat")));
    await fireEvent.press(screen.getByRole("menuitem", { name: item }));
  };

  state("rename", async (w, locale) => {
    on.pc.answers["chat sessions rename"] = () => ({ ...CHAT, title: "Fees" });
    await openPlace(on, { session: "s_1" }, locale);
    await menu(w, w("Rename chat", "Đổi tên chat"));
    expect(screen.getByLabelText(w("Title", "Tiêu đề"))).toBeTruthy();
    expect(screen.getByText(w("Title", "Tiêu đề"))).toBeTruthy();
    const title = screen.getByDisplayValue("Paper overnight");
    expect(button(w("Save", "Lưu"))).toBeDisabled();
    await fireEvent.changeText(title, " Fees ");
    await fireEvent.press(button(w("Save", "Lưu")));
    await settle();
    expect(on.changes()).toEqual([["chat", "sessions", "rename", "--", "s_1", "Fees"]]);
    expect(screen.getByText("Fees")).toBeTruthy();
    expect(screen.queryByText(w("Title", "Tiêu đề"))).toBeNull();
  });

  state("delete", async (w, locale) => {
    on.pc.answers["chat sessions delete"] = { deleted: true };
    await openPlace(on, { session: "s_1" }, locale);
    await menu(w, w("Delete chat", "Xóa chat"));
    expect(screen.getByText(w("Delete this chat?", "Xóa chat này?"))).toBeTruthy();
    expect(
      screen.getByText(w("This removes the chat and its 2 messages from the computer. It cannot be undone.", "Chat và 2 tin nhắn của nó sẽ bị xóa khỏi máy tính. Không thể hoàn tác.")),
    ).toBeTruthy();
    expect(on.changes()).toEqual([]);
    await fireEvent.press(button(w("Delete chat", "Xóa chat")));
    await settle();
    expect(on.changes()).toEqual([["chat", "sessions", "delete", "--", "s_1"]]);
    expect(on.gone).toEqual(["/chat"]);
  });

  state("delete-refused", async (w, locale) => {
    on.pc.answers["chat sessions delete"] = failure("BOT_CONFLICT", "The chat is used by a schedule.");
    await openPlace(on, { session: "s_1" }, locale);
    await menu(w, w("Delete chat", "Xóa chat"));
    await fireEvent.press(button(w("Delete chat", "Xóa chat")));
    await settle();
    expect(screen.getByText(w("The chat was not deleted", "Chưa xóa được chat"))).toBeTruthy();
    expect(screen.getByText("The chat is used by a schedule.")).toBeTruthy();
    expect(on.gone).toEqual([]);
  });
});

describe("what a turn shows of the PC", () => {
  it.each(["en", "vi"] as const)("is no command line and no path, in no text and no name, with every row open (%s)", async (locale) => {
    // The answer is the chat itself; all other rows are drawn.
    on.stores("s_1", []);
    await ask(TURN.length - 2, locale);
    const log = within(screen.getByLabelText(/^(Messages with|Tin nhắn với) Chief$/));
    for (const row of log.getAllByRole("button")) {
      await fireEvent.press(row);
    }
    for (const row of log.getAllByRole("button").filter((entry) => entry.props.accessibilityState?.expanded === false)) {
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

describe("the states of the follow-ups", () => {
  /** A reply runs and two texts wait. */
  const two = async (w: Words, locale: Locale) => {
    await ask(4, locale);
    for (const text of ["Then the fees.", "And the table."]) {
      await write(text, w("Queue", "Xếp hàng"));
      await wait(HOLD_MS);
    }
  };
  const both = (name: string, draw: (w: Words, locale: Locale) => Promise<void>) => {
    it(`chat-composer ${name}`, () => draw((en) => en, "en"));
    it(`chat-composer ${name} in Vietnamese`, () => draw((_en, vi) => vi, "vi"));
  };

  both("queued", async (w, locale) => {
    await two(w, locale);
    await fireEvent.press(button(w("Remove follow-up 1", "Gỡ tin nhắn đang chờ 1")));
    expect(screen.queryByText("Then the fees.")).toBeNull();
    // Send now stops what runs; the text goes when the computer says that nothing does.
    await fireEvent.press(button(w("Send now: follow-up 1", "Gửi ngay: tin nhắn đang chờ 1")));
    await on.cancelled();
    expect(on.streams.cancels).toHaveBeenCalledTimes(1);
    expect(on.texts()).toEqual([ASK, "And the table."]);
  });

  both("queue-paused", async (w, locale) => {
    await two(w, locale);
    await fireEvent.press(button(w("Stop", "Dừng")));
    await on.cancelled();
    await wait(60_000);
    expect(screen.getByText(w("Paused: Send now or Resume", "Đã tạm dừng: chọn Gửi ngay hoặc Tiếp tục"))).toBeTruthy();
    expect(on.texts()).toEqual([ASK]);
    await fireEvent.press(button(w("Resume", "Tiếp tục")));
    await settle();
    expect(on.texts()).toEqual([ASK, "Then the fees."]);
  });

  both("queue-edit", async (w, locale) => {
    await two(w, locale);
    await fireEvent.press(button(w("Edit follow-up 1", "Sửa tin nhắn đang chờ 1")));
    await fireEvent.changeText(screen.getByLabelText(w("Edit follow-up 1", "Sửa tin nhắn đang chờ 1")), "Then both.");
    await fireEvent.press(button(w("Save follow-up 1", "Lưu tin nhắn đang chờ 1")));
    await on.ends("s_1", ASK, "Done.");
    expect(on.texts()).toEqual([ASK, "Then both."]);
  });
});
