import type { CliEvent } from "../../../api/transport";
import { initialTurn, reduce, stopTurn, storedItems, failTransport, type Turn } from "../reducer";
import { STOPPED, announceOf, followOf, replyLine, rowsOf, toolKindOf, transcriptOf, type ChatItem, type TranscriptInput } from "../rows";
import { ANSWER, AUTHOR, BOTS, QUESTION, REPLY, RESULT, SECRETS, STORED, TURN } from "./recordedTurn";

const NOW = new Date("2026-12-27T08:00:00Z");
const START = Date.parse("2026-12-27T07:56:00Z");
const after = (events: readonly CliEvent[]): Turn => events.reduce((turn, event) => reduce(turn, event, START), initialTurn("s_1", START));
const chat = (input: Partial<TranscriptInput>) => transcriptOf({ messages: [QUESTION], stored: [], author: AUTHOR, bots: BOTS, ...input });
const kinds = (items: readonly ChatItem[]) => items.map((item) => item.kind);
const ITEMS = ["notice", "reasoning", "tool", "tool", "tool", "agent", "agent", "tool", "reasoning"];

/** Every text of a row but the question and the answer, which are the chat itself. */
function texts(items: readonly ChatItem[]): string {
  return JSON.stringify(items.filter((item) => item.kind !== "user" && item.kind !== "assistant"));
}

describe("a recorded turn", () => {
  it("keeps the thoughts, tool calls, agent messages and notices in the order the turn made them", () => {
    const turn = after(TURN);
    expect(turn.items?.map((item) => `${item.kind} ${item.id}`)).toEqual(["notice notice-0", "reasoning 1", "tool 2", "tool 3", "tool 4", "agent 5", "agent 6", "reasoning 7"]);
    expect(turn.items?.[1]?.text).toContain("BTC/USDT");
    expect(turn.items?.[2]?.state).toBe("done");
    expect(turn.text).toBe(ANSWER);
    expect(turn.phase).toBe("streaming");
  });

  it("does not keep what a tool was asked", () => {
    expect(JSON.stringify(after(TURN).items)).not.toContain('"input"');
    expect(JSON.stringify(storedItems(STORED))).not.toContain('"input"');
  });

  it("is the same when its events come twice after a dropped connection", () => {
    expect(after([...TURN.slice(0, 9), ...TURN])).toEqual(after(TURN));
  });

  it("takes the rows of the result, so one that was lost on the way is there", () => {
    const whole = { ...RESULT, data: { ...(RESULT.data as object), items: STORED } } as CliEvent;
    expect(after([...TURN.slice(0, 5), whole]).items?.map((item) => item.id)).toEqual(["1", "2", "3", "4", "5", "6", "7"]);
  });

  it("ignores a row that is none", () => {
    const turn = after(TURN.slice(0, 2));
    for (const item of [null, "x", { kind: "tool" }, { id: "9", kind: "other" }, { id: 9, kind: "tool" }]) {
      expect(reduce(turn, { event: "tool", item } as CliEvent)).toBe(turn);
    }
  });
});

describe("the rows of a turn", () => {
  it("stand between the question and the answer, streamed or stored", () => {
    expect(kinds(chat({ turn: after(TURN) }))).toEqual(["user", ...ITEMS, "assistant"]);
    const stored = chat({ messages: [QUESTION, REPLY], stored: storedItems(STORED) });
    expect(kinds(stored)).toEqual(["user", ...ITEMS.slice(1), "assistant"]);
    expect(stored[stored.length - 1]).toMatchObject({ text: ANSWER, line: "07:56 · claude · sonnet" });
  });

  it("show no command line and no path, in no field", () => {
    for (const items of [chat({ turn: after(TURN) }), chat({ messages: [QUESTION, REPLY], stored: storedItems(STORED) }), chat({ messages: [QUESTION, REPLY], kept: { m_2: after(TURN).items ?? [] } })]) {
      expect(items.length).toBeGreaterThan(8);
      for (const secret of SECRETS) {
        expect(texts(items)).not.toContain(JSON.stringify(secret).slice(1, -1));
      }
    }
  });

  it("say in words what each step was, and keep what else it said", () => {
    const tools = chat({ turn: after(TURN) }).filter((item) => item.kind === "tool");
    expect(tools.map((item) => item.title)).toEqual(["Ran a command", "Read a file", "Ran a command", "Asked a helper agent"]);
    expect(tools.map((item) => item.output)).toEqual([
      "a command on the PC\nr_1  1.25  done",
      "", // nothing but paths: the row says that the rest is on the PC
      "cat: a file on the PC: No such file",
      "I ran `a command on the PC`: 12/12 passed.",
    ]);
    expect(tools.map((item) => item.error)).toEqual([null, null, "cat: a file on the PC: No such file", null]);
    expect(tools.every((item) => item.input === "")).toBe(true);
  });

  it("put the words of the app's language where a path was", () => {
    const [, thought] = chat({ turn: after(TURN.slice(0, 5)), words: { path: "một tệp trên PC", command: "một lệnh trên PC" } }).filter((item) => item.kind !== "user");
    expect(thought).toMatchObject({ kind: "reasoning", text: "I look at một tệp trên PC, then BTC/USDT." });
  });

  it("show a message to an agent of the PC and its reply as two cards, each with the way to its chat", () => {
    const cards = chat({ turn: after(TURN) }).filter((item) => item.kind === "agent");
    expect(cards).toMatchObject([
      { direction: "outgoing", from: AUTHOR, to: { id: "researcher" }, state: "replied", chat_url: "/chat?bot=researcher" },
      { direction: "incoming", from: { id: "researcher" }, to: AUTHOR, text: "It is 1.25. See a file on the PC." },
    ]);
    const waiting = chat({ turn: after(TURN.slice(0, 10)) }).filter((item) => item.kind === "agent");
    expect(waiting).toMatchObject([{ state: "sent" }]);
  });

  it("mark only the last thought as being written, and only until the answer starts", () => {
    const states = (events: readonly CliEvent[]) => chat({ turn: after(events) }).flatMap((item) => (item.kind === "reasoning" ? [item.state] : []));
    expect(states(TURN.slice(0, 5))).toEqual(["streaming"]);
    expect(states(TURN.slice(0, 13))).toEqual(["done", "streaming"]);
    expect(states(TURN)).toEqual(["done", "done"]);
  });
});

describe("how a turn ends", () => {
  it("stopped: keeps what was written, muted, and says it once", () => {
    const turn = stopTurn(after(TURN), START);
    const live = chat({ turn });
    expect(live.slice(-2)).toMatchObject([{ kind: "assistant", text: ANSWER, muted: true, streaming: false }, { kind: "notice", text: STOPPED }]);
    const stored = storedItems([...STORED, { id: "8", kind: "notice", at: "2026-12-27T07:56:08Z", text: STOPPED, message_id: "m_1" }]);
    const read = chat({ turn, stored });
    expect(read.filter((item) => item.kind === "notice")).toHaveLength(1);
    expect(kinds(read).slice(-2)).toEqual(["assistant", "notice"]);
  });

  it("failed: ends with the reason and Retry, without a path", () => {
    const turn = reduce(after(TURN.slice(0, 5)), { event: "error", error: { code: "HARNESS_FAILED", message: "The harness wrote to /home/someone/log.txt and stopped." } } as CliEvent, START);
    const items = chat({ turn });
    expect(items[items.length - 1]).toEqual({ id: "live-failed", kind: "error", at: "2026-12-27T07:56:00.000Z", reason: "The harness wrote to a file on the PC and stopped.", retryable: true, switchable: true });
    expect(chat({ turn: failTransport(initialTurn("s_1", START)) }).slice(-1)).toMatchObject([{ kind: "error", reason: expect.stringContaining("Connection lost") }]);
  });

  it.each([
    ["The reply failed. Harness 'pi' error.", "Harness 'pi' error."],
    ["The reply failed (HARNESS_FAILED).", "The harness could not answer."],
    ["The reply failed. /home/someone/x.log", "The harness could not answer."],
  ])("read again after it failed: %s", (content, reason) => {
    const items = chat({ messages: [QUESTION, { ...REPLY, content }], turn: failTransport(initialTurn("s_1", START)) });
    expect(items.filter((item) => item.kind === "error")).toMatchObject([{ id: "m_2", reason, retryable: true }]);
    expect(kinds(items)).not.toContain("assistant");
  });

  it("an answer that only begins with those words stays an answer", () => {
    expect(kinds(chat({ messages: [QUESTION, { ...REPLY, content: "The reply failed to arrive because the feed was closed." }] }))).toEqual(["user", "assistant"]);
  });
});

describe("the rows as they are drawn", () => {
  it("fold tool calls that follow each other, with an id that stays", () => {
    const rows = rowsOf(chat({ turn: after(TURN) }), NOW);
    expect(rows.map((row) => row.kind)).toEqual(["item", "item", "item", "tools", "item", "item", "item", "item", "item"]);
    expect(rows[3]).toMatchObject({ id: "fold-live:2", failed: 1, running: false });
    const early = rowsOf(chat({ turn: after(TURN.slice(0, 8)) }), NOW);
    expect(early[3]).toMatchObject({ kind: "tools", id: "fold-live:2", failed: 0 });
    expect(rowsOf(chat({ turn: after(TURN.slice(0, 6)) }), NOW)[3]).toMatchObject({ kind: "item", item: { status: "running" } });
  });

  it("put the day where it changes", () => {
    const old = { ...QUESTION, id: "m_0", created_at: "2026-12-26T10:00:00Z" };
    expect(rowsOf(chat({ messages: [old, QUESTION, REPLY] }), NOW).map((row) => row.day)).toEqual(["Yesterday", "Today", null]);
    expect(rowsOf([], NOW)).toEqual([]);
  });

  it("say once what a screen reader needs, and tell when the end moved", () => {
    const done = chat({ messages: [QUESTION, REPLY] });
    expect(announceOf(done, "Chief")).toBe("Chief replied");
    expect(announceOf(chat({ turn: after(TURN) }), "Chief")).toBe("");
    expect(announceOf(chat({ turn: after(TURN.slice(0, 11)) }), "Chief")).toBe("Researcher replied to Chief");
    expect(announceOf(chat({ turn: failTransport(initialTurn("s_1", START)) }), "Chief")).toBe("The reply failed");
    expect(announceOf([], "Chief")).toBe("");
    const steps = TURN.map((_event, at) => followOf(chat({ turn: after(TURN.slice(0, at + 1)) })));
    expect(new Set(steps).size).toBeGreaterThan(10);
    expect(followOf([])).toBe("0");
  });
});

it("knows the tools of the harnesses, and calls any other one a tool", () => {
  expect(["Bash", "read_file", "Grep", "apply_patch", "WebFetch", "mcp__x__y", "TodoWrite", ""].map(toolKindOf)).toEqual(["run", "read", "search", "edit", "fetch", "mcp", "mcp", "mcp"]);
});

it("names the harness and the model under a reply, and not the model default", () => {
  expect(replyLine({ created_at: "2026-12-27T07:56:00Z", harness: "codex", model: "default" }, "12 s")).toBe("07:56 · codex · 12 s");
});
