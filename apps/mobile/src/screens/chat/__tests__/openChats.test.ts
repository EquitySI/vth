import { AppState } from "react-native";
import type { CliEvent } from "../../../api/transport";
import { RemoteError } from "../../../api/errors";
import type { ChatWork } from "../../../api/types";
import { botInfo, botsPc, message, session, withStreams } from "../../shared/__tests__/botsPc";
import { failure, trackAppState } from "../../shared/__tests__/pc";
import { replyTo } from "../chat";
import { messageRowOf, sessionOf } from "../client";
import { PAUSE_MS, createDesk, goingOut, type Desk } from "../openChats";
import { streamSend } from "../send";

// The chats of this device above the screens: one list and one sender for a chat, whichever way a text leaves (issue 1163).

const ID = "s_1";
let pc: ReturnType<typeof botsPc>;
let streams: ReturnType<typeof withStreams>;
let desk: Desk;
let state: ChatWork["state"] | null;

const settle = () => jest.advanceTimersByTimeAsync(0);
const texts = () => streams.streamed().map((argv) => argv.at(-1));
const listReads = () => pc.sent().filter((argv) => argv[2] === "list").length;
const say = (...events: object[]) => events.forEach((event) => streams.emit(event as CliEvent));
const started = () => say({ event: "start", call_id: "c1", seq: 1, session: { id: ID } });
/** The reply ends well. */
const ends = async (id: string) => {
  started();
  say({ event: "result", ok: true, seq: 9, data: { message: message(id, ID, "assistant", `Answer ${id}`), session: { id: ID } } });
  streams.finish({ ok: true, schema: "vt.chat.send.v1", data: {} } as never);
  await settle();
};
const write = async (text: string, chat = desk.open(ID)) => {
  chat.draft(text);
  chat.send();
  await settle();
};

beforeEach(() => {
  jest.useFakeTimers();
  state = null;
  pc = botsPc({ "chat sessions list": () => ({ items: [session(ID, { bot_id: "scout", work: state && { state, activity: null, since: null, needs: null } })] }) });
  streams = withStreams(pc);
  desk = createDesk(streams.transport);
});
afterEach(() => {
  desk.close();
  jest.useRealTimers();
  jest.restoreAllMocks();
});

describe("one sender for each chat", () => {
  it("QUEUE-R7 two open screens of one chat never both send", async () => {
    const phone = desk.open(ID);
    const beside = desk.open(ID);
    phone.draft("One");
    phone.send();
    beside.draft("Two");
    beside.send();
    await settle();
    expect(texts()).toEqual(["One"]);
    await jest.advanceTimersByTimeAsync(60_000);
    expect(texts()).toEqual(["One"]);
    expect(phone.state()).toBe(beside.state());
    await ends("m_1");
    expect(texts()).toEqual(["One", "Two"]);
  });

  it("QUEUE-R7 a follow-up of a new chat waits for the reply to its first message", async () => {
    const first = replyTo("", "Hello", (onDelta, signal) => streamSend(streams.transport)(ID, "Hello", onDelta, signal));
    first.session = ID;
    desk.begin(first);
    expect(desk.answering()).toEqual([ID]);
    await write("And then?");
    await jest.advanceTimersByTimeAsync(60_000);
    expect(texts()).toEqual(["Hello"]);
    expect(desk.open(ID).state().follow.queue).toMatchObject([{ text: "And then?" }]);
    await ends("m_1");
    expect(texts()).toEqual(["Hello", "And then?"]);
  });

  it("QUEUE-R7 Stop reaches the first message of a new chat, and pauses what waits", async () => {
    const first = replyTo(ID, "Hello", (onDelta, signal) => streamSend(streams.transport)(ID, "Hello", onDelta, signal));
    desk.begin(first);
    started();
    await write("And then?");
    desk.open(ID).stop();
    streams.fail(new RemoteError("ABORTED", "Aborted"));
    await jest.advanceTimersByTimeAsync(60_000);
    expect(streams.cancels).toHaveBeenCalledTimes(1);
    expect(texts()).toEqual(["Hello"]);
    expect(desk.open(ID).state()).toMatchObject({ follow: { hold: "stopped" }, turns: [{ text: "Hello", end: "stopped" }] });
  });

  it("two quick presses on Send are one message", async () => {
    const chat = desk.open(ID);
    chat.draft("One");
    chat.send();
    chat.send();
    await settle();
    await ends("m_1");
    expect(texts()).toEqual(["One"]);
  });
});

describe("what a text waits for", () => {
  it("a turn of another device: the list is read until it is over", async () => {
    state = "working";
    await write("One");
    expect(desk.open(ID).state().blocked).toBe("busy");
    await jest.advanceTimersByTimeAsync(PAUSE_MS * 3);
    expect(texts()).toEqual([]);
    expect(listReads()).toBe(4);
    state = "done";
    await jest.advanceTimersByTimeAsync(PAUSE_MS);
    expect(texts()).toEqual(["One"]);
    expect(desk.open(ID).state().blocked).toBeNull();
  });

  it("an older computer, which says only that the agent replies, does not hold it for ever", async () => {
    let replying = true;
    pc.answers["chat sessions list"] = { items: [session(ID, { bot_id: "scout" })] };
    pc.answers["bots list"] = () => ({ items: [botInfo("scout", { replying })], total: 1 });
    await write("One");
    expect(texts()).toEqual([]);
    replying = false;
    await jest.advanceTimersByTimeAsync(PAUSE_MS);
    expect(texts()).toEqual(["One"]);
  });

  it("a computer that does not answer: it says so and goes on when it does", async () => {
    const list = pc.answers["chat sessions list"];
    pc.answers["chat sessions list"] = failure("SERVER", "locked");
    await write("One");
    expect(desk.open(ID).state().blocked).toBe("silent");
    expect(goingOut(desk.open(ID).state())).toBeNull();
    pc.answers["chat sessions list"] = list;
    await jest.advanceTimersByTimeAsync(PAUSE_MS);
    expect(texts()).toEqual(["One"]);
  });

  it("the app in front: in the background nothing is asked and nothing goes", async () => {
    const app = trackAppState(AppState, jest.spyOn);
    await write("One");
    await write("Two");
    const before = Object.getOwnPropertyDescriptor(AppState, "currentState")!;
    const now = (value: string) => Object.defineProperty(AppState, "currentState", { ...before, value });
    now("background");
    app.send("background");
    await ends("m_1");
    const asked = listReads();
    await jest.advanceTimersByTimeAsync(10 * 60_000);
    expect(listReads()).toBe(asked);
    expect(texts()).toEqual(["One"]);
    // Back in front the list is as it was, and goes on.
    now("active");
    app.send("active");
    await settle();
    expect(texts()).toEqual(["One", "Two"]);
    Object.defineProperty(AppState, "currentState", before);
  });

  it("another connection to the same computer is used for the next text", async () => {
    await write("One");
    await write("Two");
    const next = withStreams(pc);
    desk.use(next.transport);
    await ends("m_1");
    expect(texts()).toEqual(["One"]);
    expect(next.streamed().map((argv) => argv.at(-1))).toEqual(["Two"]);
  });

  it("nothing goes any more when the device is on another computer", async () => {
    await write("One");
    await write("Two");
    desk.close();
    await ends("m_1");
    await jest.advanceTimersByTimeAsync(60_000);
    expect(texts()).toEqual(["One"]);
  });
});

describe("what is known of a text that did not end well", () => {
  const refuse = async () => {
    streams.finish({ ok: false, schema: "vt.error.v1", error: { code: "BOT_DISABLED", message: "Scout is off." } } as never);
    await settle();
  };

  it("refused: it waits again with the reason, and Retry sends it", async () => {
    await write("One");
    await refuse();
    const chat = desk.open(ID);
    expect(chat.state()).toMatchObject({ follow: { queue: [{ text: "One" }], hold: "failed" }, turns: [{ end: "refused" }] });
    chat.retry(chat.state().turns[0]!.id);
    await settle();
    expect(texts()).toEqual(["One", "One"]);
  });

  it("refused and taken away: the reason goes with it", async () => {
    await write("One");
    await refuse();
    const chat = desk.open(ID);
    chat.remove(chat.state().follow.queue[0]!.id);
    expect(chat.state().turns).toEqual([]);
  });

  it("not confirmed: only the person sends it again, and a read that has it takes it for sent", async () => {
    await write("One");
    streams.fail(new RemoteError("NETWORK", "Connection lost"));
    await jest.advanceTimersByTimeAsync(60_000);
    const chat = desk.open(ID);
    expect(texts()).toEqual(["One"]);
    expect(chat.state()).toMatchObject({ follow: { unsure: [{ text: "One" }], current: null }, turns: [{ end: "unsure" }] });

    chat.seen(sessionOf(session(ID)), [messageRowOf(message("m_1", ID, "user", "One"))]);
    expect(chat.state()).toMatchObject({ follow: { unsure: [] }, turns: [{ end: "lost" }] });
    chat.seen(sessionOf(session(ID)), [messageRowOf(message("m_1", ID, "user", "One")), messageRowOf(message("m_2", ID, "assistant", "Yes"))]);
    expect(chat.state().turns).toEqual([]);
  });

  it("not confirmed: Retry sends the words as a new text, once", async () => {
    await write("One");
    streams.fail(new RemoteError("NETWORK", "Connection lost"));
    await settle();
    const chat = desk.open(ID);
    const [{ id } = { id: "" }] = chat.state().turns;
    chat.retry(id);
    chat.retry(id);
    await settle();
    await ends("m_1");
    expect(texts()).toEqual(["One", "One"]);
  });
});

describe("what a chat keeps", () => {
  it("the harness and model picked here go with each text until the chat has them", async () => {
    const chat = desk.open(ID);
    chat.engine({ harness: "codex", model: null, level: "high" });
    await write("One");
    expect(streams.streamed()[0]).toEqual(["chat", "send", "--ndjson", "--harness", "codex", "--reasoning", "high", "--", ID, "One"]);
    chat.seen(sessionOf(session(ID, { harness: "claude" })), []);
    expect(chat.state().engine).not.toBeNull();
    chat.seen(sessionOf(session(ID, { harness: "codex", model: "default", reasoning: "high" })), []);
    expect(chat.state().engine).toBeNull();
  });

  it("the draft, and what the reply took", async () => {
    await write("One");
    await write("draft only");
    desk.open(ID).draft("Not sent");
    await jest.advanceTimersByTimeAsync(4_000);
    await ends("m_1");
    const { draft, receipts, ended } = desk.open(ID).state();
    expect({ draft, ended }).toEqual({ draft: "Not sent", ended: 1 });
    expect(receipts["m_1"]).toMatchObject({ seconds: 4, usage: { input_tokens: 12, output_tokens: 34 } });
  });

  it("tells which chats are being answered", async () => {
    const told = jest.fn();
    desk.subscribe(told);
    await write("One");
    expect(desk.answering()).toEqual([ID]);
    await ends("m_1");
    expect(desk.answering()).toEqual([]);
    expect(told).toHaveBeenCalledTimes(2);
  });

  it("draws a fast stream in steps, and its last word when it ends", async () => {
    await write("One");
    const drawn = jest.fn();
    desk.open(ID).subscribe(drawn);
    started();
    for (let at = 0; at < 200; at += 1) {
      say({ event: "delta", text: "x", seq: at + 2 });
    }
    expect(drawn.mock.calls.length).toBeLessThan(5);
    await jest.advanceTimersByTimeAsync(100);
    expect(desk.open(ID).state().turns[0]?.turn.text).toHaveLength(200);
  });
});
