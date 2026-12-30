import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { HarnessInfo } from "../src/api/commands";
import { type CliEvent, type Envelope, setTransport, type Transport } from "../src/api/transport";
import type { ChatSession } from "../src/design/contract/chat";
import { Chat, forgetChatMemory } from "../src/pages/Chat";
import { DockView } from "../src/screens/dock/DockView";
import type { DockData } from "../src/screens/dock/useDock";
import { translate } from "../src/i18n/translate";
import { STOPPED, itemOfEvent, replyLine, storedItems, toolKindOf, transcriptOf, withItem, type ChatItem, type ItemMessage, type StoredItem } from "../src/screens/chat/items";
import { FOLD_FROM, announceOf, rowsOf } from "../src/screens/chat/rows";
import { TAB_LIMIT, tabsOf } from "../src/screens/chat/tabs";

// UX11-22: the chat transcript. The rows of a turn (reasoning, tool calls, messages to other agents, notices) between
// its question and its answer; a failure with Retry and Switch harness; a stop with "Stopped by you"; the session tabs
// with Home pinned, New session and Renew Home; "Show 60 earlier"; the suggestions; the Agent Dock's rows and words.

const AT = "2026-12-20T07:00:00Z";
const AUTHOR = { id: "analyst", name: "Analyst" };
const BOTS = [
  { id: "analyst", name: "Analyst", enabled: true },
  { id: "researcher", name: "Researcher", enabled: true },
];

const question = (id: string, content: string): ItemMessage => ({ id, role: "user", content, created_at: AT });
const answer = (id: string, content: string): ItemMessage => ({ id, role: "assistant", content, created_at: AT, harness: "claude", model: "sonnet" });
const item = (id: string, kind: StoredItem["kind"], fields: Partial<StoredItem> = {}): StoredItem => ({ id, kind, at: AT, ...fields });
const kinds = (rows: readonly ChatItem[]) => rows.map((row) => row.kind);

describe("the rows of a turn", () => {
  it("go between the question they answer and the answer, in the order the turn made them", () => {
    const rows = transcriptOf({
      messages: [question("m1", "rank the alphas"), answer("m2", "mom_demo first"), question("m3", "and now?"), answer("m4", "the same")],
      stored: [
        item("1", "reasoning", { text: "Look at Sharpe", message_id: "m1" }),
        item("2", "tool", { name: "Bash", input: "vth runs list", state: "done", output: "3 runs", message_id: "m1" }),
        item("1", "notice", { text: "Harness switched to codex", message_id: "m3" }),
      ],
      author: AUTHOR,
      bots: BOTS,
    });
    expect(kinds(rows)).toEqual(["user", "reasoning", "tool", "assistant", "user", "notice", "assistant"]);
    // A row's id is its place in its turn: two turns' rows are told apart by their question.
    expect(new Set(rows.map((row) => row.id)).size).toBe(rows.length);
    const call = rows[2] as Extract<ChatItem, { kind: "tool" }>;
    expect(call).toMatchObject({ tool: "run", title: "Bash vth runs list", status: "done", output: "3 runs", error: null });
    expect(rows[3]).toMatchObject({ line: "07:00 · claude · sonnet" });
  });

  it("a message to an agent of this PC is a card with its chat, and its reply a card back; a harness's own helper is a row like a tool call", () => {
    const rows = transcriptOf({
      messages: [question("m1", "ask around"), answer("m2", "done")],
      stored: [
        item("1", "agent", { name: "researcher", text: "Check mom_demo", state: "replied", reply: "It holds up", message_id: "m1" }),
        item("2", "agent", { name: "general-purpose", text: "Search the code\nmore", state: "failed", reply: "timed out", message_id: "m1" }),
      ],
      author: AUTHOR,
      bots: BOTS,
    });
    expect(kinds(rows)).toEqual(["user", "agent", "agent", "tool", "assistant"]);
    expect(rows[1]).toMatchObject({ direction: "outgoing", from: AUTHOR, to: { id: "researcher", name: "Researcher" }, state: "replied", chat_url: "/chat?bot=researcher" });
    expect(rows[2]).toMatchObject({ direction: "incoming", text: "It holds up", from: { name: "Researcher" } });
    expect(rows[3]).toMatchObject({ title: "Agent general-purpose: Search the code", status: "failed", error: "timed out" });
  });

  it("names the kind of each tool by its name", () => {
    expect(["Read", "Grep", "Glob", "web_search", "Edit", "Write", "apply_patch", "WebFetch", "mcp__vth__runs", "vth.runs", "Bash", "shell"].map(toolKindOf)).toEqual([
      "read",
      "search",
      "search",
      "search",
      "edit",
      "edit",
      "edit",
      "fetch",
      "mcp",
      "mcp",
      "run",
      "run",
    ]);
  });

  it("keeps the rows of a turn this window streamed until the PC's read has them", () => {
    const streamed = [item("1", "reasoning", { text: "thinking" })];
    const before = transcriptOf({ messages: [question("m_local_001", "hi"), answer("m2", "hello")], stored: [], kept: { m2: streamed }, author: AUTHOR, bots: BOTS });
    expect(kinds(before)).toEqual(["user", "reasoning", "assistant"]);
    const after = transcriptOf({
      messages: [question("m1", "hi"), answer("m2", "hello")],
      stored: [item("1", "reasoning", { text: "thinking", message_id: "m1" })],
      kept: { m2: streamed },
      author: AUTHOR,
      bots: BOTS,
    });
    expect(kinds(after)).toEqual(["user", "reasoning", "assistant"]);
  });

  it("keep the time each call took from the turn this window saw, once the PC has the rows", () => {
    const rows = transcriptOf({
      messages: [question("m1", "hi"), answer("m2", "hello")],
      stored: [item("1", "tool", { name: "Bash", input: "vth runs list", state: "done", message_id: "m1" }), item("2", "tool", { name: "Read", input: "a.py", state: "done", message_id: "m1" })],
      kept: { m2: [item("1", "tool", { name: "Bash", input: "vth runs list", state: "done", ms: 1_400 })] },
      author: AUTHOR,
      bots: BOTS,
    });
    expect(rows.slice(1, 3)).toEqual([expect.objectContaining({ ms: 1_400 }), expect.objectContaining({ ms: null })]);
  });

  it("a row of this window stays where it was added: after the messages there were, and after a failure", () => {
    const notices = [{ id: "local-1", count: 2, at: AT, text: "Model switched to opus", command: "/model opus" }];
    const later = transcriptOf({ messages: [question("m1", "a"), answer("m2", "b"), question("m3", "c")], stored: [], notices, author: AUTHOR, bots: BOTS });
    expect(kinds(later)).toEqual(["user", "assistant", "notice", "user"]);
    expect(later[2]).toMatchObject({ command: "/model opus" });
    const failed = transcriptOf({ messages: [question("m1", "a"), answer("m2", "The reply failed. No.")], stored: [], notices, author: AUTHOR, bots: BOTS });
    expect(kinds(failed)).toEqual(["user", "error", "notice"]);
  });

  it("shows the files a message of this window went with, and none on another message", () => {
    const files = [{ id: "s-chart.png", name: "chart.png", kind: "image" as const, size: "4 B" }];
    const rows = transcriptOf({ messages: [question("m1", "look"), answer("m2", "b"), question("m3", "look")], stored: [], sent: [{ at: 0, text: "look", files }], author: AUTHOR, bots: BOTS });
    expect(rows[0]).toMatchObject({ files });
    expect(rows[2]).not.toHaveProperty("files");
  });

  it("shows the files the PC stored with a question, and says which one is gone", () => {
    const asked = (attachments: ItemMessage["attachments"]): ItemMessage => ({ ...question("m1", "look"), attachments });
    const filesOf = (message: ItemMessage, sent: Parameters<typeof transcriptOf>[0]["sent"] = []) => {
      const row = transcriptOf({ messages: [message, answer("m2", "b")], stored: [], sent, author: AUTHOR, bots: BOTS })[0];
      return row && "files" in row ? row.files : undefined;
    };
    const stored = [
      { name: "chart.png", kind: "image", bytes: 2_048, present: true },
      { name: "notes.txt", kind: "text", bytes: 10, present: false },
      { name: "odd.bin", kind: "new-kind", bytes: 10, present: true },
    ];
    expect(filesOf(asked(stored))).toEqual([
      { id: "chart.png", name: "chart.png", kind: "image", size: "2 KB" },
      { id: "notes.txt", name: "notes.txt", kind: "text", size: "The file is gone" },
      { id: "odd.bin", name: "odd.bin", kind: "text", size: "10 B" },
    ]);
    // The window that sent it also knows the run that went along, which is no file; the files are those of the PC.
    const run = { id: "/research/runs/r_1", name: "r_1", kind: "run" as const, size: "Run of this app" };
    const chart = { id: "chart.png", name: "my chart.png", kind: "image" as const, size: "2 KB" };
    const sent = [{ at: 0, text: "look", files: [run, chart] }];
    expect(filesOf(asked(stored.slice(0, 1)), sent)).toEqual([run, { ...chart, name: "chart.png" }]);
    // A message from before, and an older server: what this window knows of it.
    expect(filesOf(asked(null), sent)).toEqual([run, chart]);
    expect(filesOf(question("m1", "look"))).toBeUndefined();
    expect(filesOf(asked([]))).toBeUndefined();
  });

  it("the line under a reply: the time, the harness, the model's name, the level and the tokens", () => {
    const told = { ...answer("m2", "b"), usage: { input_tokens: 1_300, output_tokens: 100 } };
    expect(replyLine(told, { usage: null, level: "high" }, () => "Sonnet 5.5")).toBe("07:00 · claude · Sonnet 5.5 · high · 1.4k\u00a0tokens");
    expect(replyLine({ ...answer("m2", "b"), model: "default", harness: "pi" })).toBe("07:00 · pi agent");
  });

  it("a running turn shows its rows, the last thought as Thinking, and the answer as it streams", () => {
    const overlay = { items: [item("1", "tool", { name: "Read", input: "a.py", state: "running" }), item("2", "reasoning", { text: "hmm" })], text: "", state: "streaming" as const, error: null, at: AT };
    const thinking = transcriptOf({ messages: [question("m1", "go")], stored: [], overlay, author: AUTHOR, bots: BOTS });
    expect(kinds(thinking)).toEqual(["user", "tool", "reasoning"]);
    expect(thinking[2]).toMatchObject({ state: "streaming" });
    const writing = transcriptOf({ messages: [question("m1", "go")], stored: [], overlay: { ...overlay, text: "The answer" }, author: AUTHOR, bots: BOTS });
    expect(writing.at(-1)).toMatchObject({ kind: "assistant", streaming: true, text: "The answer" });
    expect(writing[2]).toMatchObject({ state: "done" });
  });

  it("a stopped turn keeps what was written, greyed, and ends with Stopped by you once, before and after the PC stored it", () => {
    const overlay = { items: [item("1", "reasoning", { text: "a" })], text: "half", state: "cancelled" as const, error: null, at: AT };
    const live = transcriptOf({ messages: [question("m1", "go")], stored: [], overlay, author: AUTHOR, bots: BOTS });
    expect(kinds(live)).toEqual(["user", "reasoning", "assistant", "notice"]);
    expect(live[2]).toMatchObject({ muted: true, streaming: false });
    expect(live[3]).toMatchObject({ text: STOPPED });
    const stored = transcriptOf({
      messages: [question("m1", "go")],
      stored: [item("1", "reasoning", { text: "a", message_id: "m1" }), item("2", "notice", { text: STOPPED, message_id: "m1" })],
      overlay,
      author: AUTHOR,
      bots: BOTS,
    });
    expect(kinds(stored)).toEqual(["user", "reasoning", "assistant", "notice"]);
    expect(stored.filter((row) => row.kind === "notice")).toHaveLength(1);
  });

  it("a failed turn ends with its reason and Retry; after a reload the stored marker is that row, not an answer", () => {
    const live = transcriptOf({ messages: [question("m1", "go")], stored: [], overlay: { items: [], text: "", state: "failed", error: "claude exited", at: AT }, author: AUTHOR, bots: BOTS });
    expect(live.at(-1)).toMatchObject({ kind: "error", reason: "claude exited", retryable: true, switchable: true });
    const reload = transcriptOf({
      messages: [question("m1", "go"), answer("m2", "The reply failed. Harness 'claude' exited with code 1.")],
      stored: [item("1", "tool", { name: "Bash", input: "x", state: "failed", output: "boom", message_id: "m1" })],
      author: AUTHOR,
      bots: BOTS,
    });
    expect(kinds(reload)).toEqual(["user", "tool", "error"]);
    expect(reload[2]).toMatchObject({ reason: "Harness 'claude' exited with code 1." });
    const orphan = transcriptOf({ messages: [answer("m2", "The reply failed (CONFIG_ERROR).")], stored: [], author: AUTHOR, bots: BOTS });
    expect(orphan[0]).toMatchObject({ kind: "error", retryable: false });
  });
});

describe("events and stored rows", () => {
  it("reads the rows of chat send and of chat sessions show, and a later event updates its row in place", () => {
    expect(itemOfEvent({ event: "tool", item: { id: "3", kind: "tool", at: AT, name: "Read", state: "running" } }, 1, AT)).toMatchObject({ id: "3", name: "Read" });
    expect(itemOfEvent({ event: "notice", message: "Harness switched to codex" }, 2, AT)).toEqual({ id: "notice-2", kind: "notice", at: AT, text: "Harness switched to codex" });
    expect(itemOfEvent({ event: "delta", text: "x" }, 1, AT)).toBeNull();
    expect(itemOfEvent({ event: "tool", item: { kind: "tool" } }, 1, AT)).toBeNull();
    expect(storedItems([{ id: "1", kind: "reasoning", at: AT, text: "t", message_id: "m1" }, { id: "2", kind: "image" }, "x"])).toHaveLength(1);
    expect(storedItems(undefined)).toEqual([]);
    const times = storedItems([4200, null, undefined, "4", -1].map((ms, at) => ({ id: String(at), kind: "tool", at: AT, name: "Read", ms, message_id: "m1" })));
    expect(times.map((entry) => entry.ms)).toEqual([4200, undefined, undefined, undefined, undefined]);
    const running = [item("1", "reasoning"), item("2", "tool", { state: "running" })];
    const done = withItem(running, item("2", "tool", { state: "done", output: "ok" }));
    expect(done.map((entry) => entry.state)).toEqual([undefined, "done"]);
    expect(withItem(done, item("3", "notice"))).toHaveLength(3);
  });
});

describe("the rows the log draws", () => {
  it("fold two or more tool calls in a row, count the failed ones, and keep a single call on its own", () => {
    const call = (id: string, status: "done" | "failed" | "running"): ChatItem => ({ id, kind: "tool", at: AT, tool: "run", title: id, status, ms: null, input: "", output: "", error: null });
    const rows = rowsOf([call("a", "done"), call("b", "failed"), call("c", "running"), { id: "n", kind: "notice", at: AT, text: "x" }, call("d", "done")], new Date(AT));
    expect(FOLD_FROM).toBe(2);
    expect(rows.map((row) => row.kind)).toEqual(["tools", "item", "item"]);
    expect(rows[0]).toMatchObject({ failed: 1, running: true });
    expect(rows[0]?.day).toBe("Today");
    expect(rows[1]?.day).toBeNull();
  });

  it("announce an answer once it is complete, a reply from another agent and a failure; nothing while it streams", () => {
    const reply: ChatItem = { id: "r", kind: "assistant", at: AT, text: "x", streaming: true, meta: null };
    expect(announceOf([reply], "Analyst")).toBe("");
    expect(announceOf([{ ...reply, streaming: false }], "Analyst")).toBe("Analyst replied");
    expect(announceOf([{ id: "e", kind: "error", at: AT, reason: "x", retryable: true, switchable: true }], "Analyst")).toBe("The reply failed");
  });
});

const session = (id: string, over: Partial<ChatSession> = {}): ChatSession => ({
  id,
  title: id,
  harness: "claude",
  model: "default",
  bot_id: "analyst",
  updated_at: AT,
  message_count: 0,
  home: false,
  schedule_id: null,
  ...over,
});

describe("the session tabs", () => {
  it("put the agent's Home first and pinned, then its newest sessions, and always the open one", () => {
    const home = session("home", { home: true, updated_at: "2026-12-01T00:00:00Z" });
    const others = Array.from({ length: 8 }, (_, at) => session(`s${at}`, { updated_at: `2026-12-${String(10 + at).padStart(2, "0")}T00:00:00Z` }));
    const plain = session("p", { bot_id: null });
    const tabs = tabsOf([plain, home, ...others], others[0]!);
    expect(tabs).toHaveLength(TAB_LIMIT);
    expect(tabs[0]).toEqual({ id: "home", title: "Home", pinned: true });
    expect(tabs.map((tab) => tab.id)).toContain("s0");
    expect(tabs.map((tab) => tab.id)).not.toContain("p");
    expect(tabsOf([plain, home], plain).map((tab) => tab.id)).toEqual(["p"]);
  });
});

// ---- the page, over a transport that answers as `vth` does ----

function harness(name: string, over: Partial<HarnessInfo> = {}): HarnessInfo {
  return { name, display_name: name.toUpperCase(), status: "ready", detected: true, path: `/bin/${name}`, version: "1", enabled: true, default_model: "m1", extra_args: [], login_hint: null, last_turn: null, ...over };
}

interface Pending {
  argv: string[];
  emit: (event: CliEvent) => void;
  finish: (envelope: Envelope) => void;
}

const runs: string[][] = [];
const streams: Pending[] = [];
let sessions: Record<string, unknown>[] = [];
let shows: Record<string, { messages: unknown[]; items?: unknown[] }> = {};
let renewAnswer: Envelope | null = null;
/** `suggestions` of `chat sessions list`; undefined is an older server. */
let suggested: { basis: string; items: string[] } | undefined;

const HOME = { id: "s_home", harness: "claude", model: "sonnet", reasoning: null, conversation_id: null, title: "Home", created_at: AT, updated_at: AT, message_count: 2, bot_id: "analyst", schedule_id: null, home: true };
const WORK = { ...HOME, id: "s_work", title: "Drawdown study", home: false, updated_at: "2026-12-20T06:00:00Z" };

function transport(harnesses: HarnessInfo[] = [harness("claude"), harness("codex"), harness("agy", { status: "not_detected", detected: false })]): Transport {
  return {
    async run(argv) {
      runs.push(argv);
      const [a, b, c] = argv;
      if (a === "bots" && b === "list") {
        return { ok: true, schema: "vt.bots.list.v1", data: { items: BOTS.map((bot) => ({ ...bot, harness: { name: "claude" } })) } };
      }
      if (a === "chat" && b === "harnesses") return { ok: true, schema: "vt.chat.harnesses.v1", data: { items: harnesses } };
      if (a === "chat" && b === "models") return { ok: true, schema: "vt.chat.models.v1", data: { harness: argv[2], items: [], source: "static" } };
      if (a === "chat" && b === "sessions" && c === "list") return { ok: true, schema: "vt.chat.sessions.list.v1", data: { items: sessions, ...(suggested ? { suggestions: suggested } : {}) } };
      if (a === "chat" && b === "sessions" && c === "show") {
        const found = sessions.find((one) => one.id === argv[3]);
        return { ok: true, schema: "vt.chat.sessions.show.v1", data: { session: found, ...(shows[argv[3] ?? ""] ?? { messages: [] }) } };
      }
      if (a === "chat" && b === "sessions" && c === "new") {
        const made = { ...HOME, id: "s_new", title: "New chat", home: false, message_count: 0, harness: argv[argv.indexOf("--harness") + 1] ?? "claude" };
        sessions = [made, ...sessions];
        return { ok: true, schema: "vt.chat.sessions.new.v1", data: made };
      }
      if (a === "chat" && b === "sessions" && c === "renew") {
        if (renewAnswer) return renewAnswer;
        const fresh = { ...HOME, id: "s_home2", message_count: 0 };
        sessions = [fresh, ...sessions.map((one) => (one.id === "s_home" ? { ...one, home: false } : one))];
        return { ok: true, schema: "vt.chat.sessions.renew.v1", data: { home: fresh, previous: { ...HOME, home: false } } };
      }
      return { ok: true, schema: "vt.ok.v1", data: {} };
    },
    stream(argv, onEvent) {
      let finish: (e: Envelope) => void = () => {};
      const done = new Promise<Envelope>((resolve) => {
        finish = resolve;
      });
      streams.push({ argv, emit: onEvent, finish });
      return { done, cancel: () => finish({ ok: false, schema: "vt.error.v1", error: { code: "CANCELLED", message: "cancelled" } }) };
    },
  };
}

function Where() {
  const location = useLocation();
  return <span data-testid="where">{`${location.pathname}${location.search}`}</span>;
}

function renderChat(at: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 0 } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[at]}>
        <Chat />
        <Where />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const main = () => screen.getByRole("main");

beforeEach(() => {
  localStorage.clear();
  forgetChatMemory();
  sessions = [HOME, WORK];
  shows = {};
  renewAnswer = null;
  suggested = undefined;
});

afterEach(() => {
  runs.length = 0;
  streams.length = 0;
  setTransport(null);
});

describe("the Chat page", () => {
  it("draws the files of a question after a reload, as another window does", async () => {
    shows.s_home = {
      messages: [
        { id: "m1", session_id: "s_home", role: "user", content: "Look at these", created_at: AT, attachments: [{ name: "chart.png", kind: "image", mime: "image/png", bytes: 2_048, sha256: "0".repeat(64), present: true }, { name: "notes.txt", kind: "text", mime: "text/plain", bytes: 10, sha256: "1".repeat(64), present: false }] },
        { id: "m2", session_id: "s_home", role: "assistant", content: "Seen.", created_at: AT, attachments: null },
      ],
    };
    setTransport(transport());
    renderChat("/chat?session=s_home");
    const files = await screen.findByRole("list", { name: "Files" });
    expect(within(files).getAllByRole("listitem").map((entry) => entry.textContent)).toEqual(["chart.png2 KB", "notes.txtThe file is gone"]);
    expect(translate("The file is gone", "vi")).toBe("Tệp không còn nữa");
  });

  it("draws the stored rows of each turn between its question and its answer", async () => {
    shows.s_home = {
      messages: [
        { id: "m1", session_id: "s_home", role: "user", content: "Rank the alphas", created_at: AT },
        { id: "m2", session_id: "s_home", role: "assistant", content: "mom_demo is first.", created_at: AT, harness: "claude", model: "sonnet" },
      ],
      items: [
        { id: "1", kind: "reasoning", at: AT, text: "Sharpe first", message_id: "m1" },
        { id: "2", kind: "tool", at: AT, name: "Bash", input: "vth runs list", state: "done", output: "3 runs", message_id: "m1" },
        { id: "3", kind: "tool", at: AT, name: "Read", input: "alphas/mom.py", state: "failed", output: "no such file", message_id: "m1" },
        { id: "4", kind: "agent", at: AT, name: "researcher", text: "Check mom_demo", state: "replied", reply: "It holds up", message_id: "m1" },
      ],
    };
    setTransport(transport());
    renderChat("/chat?session=s_home");
    const log = await screen.findByRole("log", { name: "Messages with Analyst" });
    expect(await within(log).findByText("mom_demo is first.")).toBeInTheDocument();
    expect(within(log).getByRole("button", { name: /Thought/ })).toBeInTheDocument();
    const fold = within(log).getByRole("button", { name: /2 tool calls/ });
    expect(fold).toHaveTextContent("1 failed");
    const links = within(log).getAllByRole("link", { name: "Open Researcher's chat" });
    expect(links).toHaveLength(2);
    expect(links[0]).toHaveAttribute("href", "/chat?bot=researcher");
    expect(within(log).getByText("It holds up")).toBeInTheDocument();
    // The rows sit between the question and the answer.
    const text = log.textContent ?? "";
    expect(text.indexOf("Rank the alphas")).toBeLessThan(text.indexOf("2 tool calls"));
    expect(text.indexOf("It holds up")).toBeLessThan(text.indexOf("mom_demo is first."));
  });

  it("streams a turn's rows as they come: Thinking, the calls folded and open while one runs, then the answer, and keeps them when it ends", async () => {
    shows.s_home = { messages: [] };
    setTransport(transport());
    renderChat("/chat?session=s_home");
    const box = await screen.findByRole("textbox", { name: "Message" });
    await waitFor(() => expect(box).toBeEnabled());
    fireEvent.change(box, { target: { value: "rank them" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(streams).toHaveLength(1));
    const send = streams[0]!;
    act(() => send.emit({ event: "reasoning", item: { id: "1", kind: "reasoning", at: AT, text: "Ranking by Sharpe" } }));
    expect(await screen.findByRole("button", { name: /Thinking/ })).toBeInTheDocument();
    act(() => send.emit({ event: "tool", item: { id: "2", kind: "tool", at: AT, name: "Bash", input: "vth runs list", state: "done", output: "", } }));
    act(() => send.emit({ event: "tool", item: { id: "3", kind: "tool", at: AT, name: "Bash", input: "vth alphas library", state: "running", output: "" } }));
    expect(await screen.findByRole("button", { name: /2 tool calls/ })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("Running")).toBeInTheDocument();
    act(() => send.emit({ event: "tool", item: { id: "3", kind: "tool", at: AT, name: "Bash", input: "vth alphas library", state: "done", output: "4 alphas" } }));
    act(() => send.emit({ event: "notice", message: "Harness switched to codex" }));
    act(() => send.emit({ event: "delta", text: "mom_demo first" }));
    expect(await screen.findByText("mom_demo first")).toBeInTheDocument();
    expect(screen.getByText("Harness switched to codex")).toBeInTheDocument();
    expect(screen.queryByText("Running")).toBeNull();
    const reply = { id: "m_reply", session_id: "s_home", role: "assistant", content: "mom_demo first", created_at: AT, harness: "claude", model: "sonnet" };
    shows.s_home = { messages: [{ id: "m_q", session_id: "s_home", role: "user", content: "rank them", created_at: AT }, reply] };
    await act(async () => send.finish({ ok: true, schema: "vt.chat.send.v1", data: { session: HOME, message: reply, usage: null } }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Send" })).toBeInTheDocument());
    // The PC's read has no rows yet: the ones this window streamed stay.
    expect(screen.getByRole("button", { name: /2 tool calls/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Thought/ })).toBeInTheDocument();
  });

  it("a failed turn offers Retry and Switch harness, which picks the next harness that is ready", async () => {
    shows.s_home = { messages: [] };
    setTransport(transport());
    renderChat("/chat?session=s_home");
    const box = await screen.findByRole("textbox", { name: "Message" });
    await waitFor(() => expect(box).toBeEnabled());
    fireEvent.change(box, { target: { value: "go" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(streams).toHaveLength(1));
    await act(async () => streams[0]!.finish({ ok: false, schema: "vt.error.v1", error: { code: "HARNESS", message: "claude exited with code 1" } }));
    const row = await screen.findByRole("group", { name: "The reply failed" });
    fireEvent.click(within(row).getByRole("button", { name: "Switch harness" }));
    expect(await within(screen.getByRole("log")).findByText("Harness switched to CODEX. Send the message again with it.")).toBeInTheDocument();
    fireEvent.click(within(screen.getByRole("group", { name: "The reply failed" })).getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(streams).toHaveLength(2));
    expect(streams[1]!.argv).toEqual(["chat", "send", "--harness", "codex", "--", "s_home", "go"]);
  });

  it("an empty chat offers three questions that fill the composer", async () => {
    shows.s_work = { messages: [] };
    setTransport(transport());
    renderChat("/chat?session=s_work");
    expect(await screen.findByText("Ask Analyst")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Explain the drawdown of my last run" }));
    expect(screen.getByRole("textbox", { name: "Message" })).toHaveValue("Explain the drawdown of my last run");
  });

  it("an empty chat offers what the PC suggests; each sentence has its Vietnamese", async () => {
    const items = ["Help me get my first dataset", "What can you do for me here?", "What data do I need for a first test?"];
    suggested = { basis: "no_data", items };
    shows.s_work = { messages: [] };
    setTransport(transport());
    renderChat("/chat?session=s_work");
    fireEvent.click(await screen.findByRole("button", { name: "Help me get my first dataset" }));
    expect(screen.getByRole("textbox", { name: "Message" })).toHaveValue("Help me get my first dataset");
    expect(screen.queryByRole("button", { name: "Explain the drawdown of my last run" })).toBeNull();
    // Every sentence the PC can suggest (vector_trading/services/chat/suggestions.py).
    const every = [
      ...items,
      "Write a simple momentum alpha for my data",
      "What is in my newest dataset?",
      "What makes a good first alpha?",
      "Run a backtest of my newest alpha",
      "Explain what my newest alpha does",
      "Check my newest alpha for look-ahead",
      "How did paper do overnight?",
      "Explain the drawdown of my last run",
      "What should I look at first today?",
    ];
    expect(every.filter((text) => translate(text, "vi") === text)).toEqual([]);
  });

  it("draws the newest 60 rows of a long chat with Show 60 earlier", async () => {
    shows.s_home = {
      messages: Array.from({ length: 130 }, (_, at) => ({ id: `m${at}`, session_id: "s_home", role: at % 2 === 0 ? "user" : "assistant", content: `message ${at}`, created_at: AT })),
    };
    setTransport(transport());
    renderChat("/chat?session=s_home");
    expect(await screen.findByText("message 129")).toBeInTheDocument();
    expect(screen.queryByText("message 69")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show 60 earlier" }));
    expect(screen.getByText("message 69")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show 10 earlier" }));
    expect(screen.getByText("message 0")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /earlier/ })).toBeNull();
  });

  it("has the avatar, the harness and model label, and the agent's sessions as tabs with Home pinned", async () => {
    shows.s_work = { messages: [] };
    setTransport(transport());
    renderChat("/chat?session=s_work");
    expect(await screen.findByRole("heading", { level: 1, name: "Analyst" })).toBeInTheDocument();
    expect(within(main().querySelector("header") as HTMLElement).getByText("claude · sonnet")).toBeInTheDocument();
    const tabs = screen.getByRole("tablist", { name: "Chats with Analyst" });
    expect(within(tabs).getAllByRole("tab").map((tab) => tab.textContent)).toEqual(["Home", "Drawdown study"]);
    expect(within(tabs).getByRole("tab", { name: /Drawdown study/ })).toHaveAttribute("aria-selected", "true");
    fireEvent.click(within(tabs).getByRole("tab", { name: /Home/ }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/chat?session=s_home"));
  });

  it("New session lists Renew Home and the harnesses, one that is not ready off with its reason, and starts a session with the one picked", async () => {
    shows.s_work = { messages: [] };
    setTransport(transport());
    renderChat("/chat?session=s_work");
    fireEvent.click(await screen.findByRole("button", { name: "New session" }));
    const menu = await screen.findByRole("menu");
    expect(within(menu).getByRole("menuitem", { name: /Renew Home session/ })).toBeInTheDocument();
    expect(within(menu).getByRole("menuitem", { name: /AGY/ })).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(within(menu).getByRole("menuitem", { name: /CODEX/ }));
    await waitFor(() => expect(runs).toContainEqual(["chat", "sessions", "new", "--bot", "analyst", "--harness", "codex"]));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/chat?session=s_new"));
  });

  it("Renew Home asks first, renews it with --if-home and opens the new Home; a refusal stays in the dialog word for word", async () => {
    shows.s_home = { messages: [] };
    setTransport(transport());
    renderChat("/chat?session=s_home");
    fireEvent.click(await screen.findByRole("button", { name: "Chat actions" }));
    const menu = await screen.findByRole("menu");
    expect(within(menu).queryByRole("menuitem", { name: /Delete chat/ })).toBeNull();
    renewAnswer = { ok: false, schema: "vt.error.v1", error: { code: "BOT_CONFLICT", message: "Home was renewed in another window." } };
    fireEvent.click(within(menu).getByRole("menuitem", { name: /Renew Home/ }));
    const dialog = await screen.findByRole("dialog", { name: "Renew Analyst's Home?" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Renew Home" }));
    expect(await within(dialog).findByText("Home was renewed in another window.")).toBeInTheDocument();
    expect(runs).toContainEqual(["chat", "sessions", "renew", "--bot", "analyst", "--if-home", "s_home"]);
    renewAnswer = null;
    fireEvent.click(within(dialog).getByRole("button", { name: "Renew Home" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/chat?session=s_home2"));
    expect((await screen.findAllByText("Home renewed"))[0]).toBeInTheDocument();
  });

  it("says agent, not bot: an agent that is off", async () => {
    sessions = [{ ...WORK, bot_id: "researcher" }];
    shows.s_work = { messages: [] };
    const base = transport();
    setTransport({
      ...base,
      async run(argv) {
        if (argv[0] === "bots" && argv[1] === "list") {
          return { ok: true, schema: "vt.bots.list.v1", data: { items: [{ id: "researcher", name: "Researcher", enabled: false, harness: { name: "claude" } }] } };
        }
        return base.run(argv);
      },
    });
    renderChat("/chat?session=s_work");
    expect(await screen.findByText("Agent off")).toBeInTheDocument();
    expect(screen.getByText(/An agent that is off cannot be chatted with/)).toBeInTheDocument();
  });
});

describe("the Agent Dock", () => {
  const data = (over: Partial<DockData> = {}): DockData => ({
    bot: { id: "analyst", name: "Analyst", enabled: true, harness: "claude" },
    sessions: [{ id: "s_home", title: "Home", home: true, home_until: null, updated_at: AT, message_count: 2 }],
    active_session: "s_home",
    bots: BOTS,
    messages: [
      { id: "m1", role: "user", content: "Rank them", created_at: AT, harness: "claude", context: null },
      { id: "m2", role: "assistant", content: "Done.", created_at: AT, harness: "claude", context: null },
    ],
    items: [
      { id: "1", kind: "tool", at: AT, name: "Bash", input: "vth runs list", state: "done", output: "", message_id: "m1" },
      { id: "2", kind: "tool", at: AT, name: "Read", input: "a.py", state: "done", output: "", message_id: "m1" },
    ],
    turn: null,
    context_line: { on: false, url: null, sent_to: null },
    harness_ready: true,
    ...over,
  });
  const noop = () => undefined;
  const dock = (state: DockData) =>
    render(
      <QueryClientProvider client={new QueryClient()}>
        <DockView state={{ status: "full", data: state, error: null, stale: false, slow: false, fetched_at: AT }} draft="" onDraft={noop} onSend={noop} onClose={noop} onSendContext={noop} onSession={noop} onNavigate={noop} />
      </QueryClientProvider>,
    );

  it("draws the rows of each turn as the Chat page does, and names itself the Agent Dock", () => {
    dock(data());
    expect(screen.getByRole("region", { name: "Agent Dock" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /2 tool calls/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Agent settings" })).toBeInTheDocument();
    expect(screen.queryByText(/[Bb]ot/)).toBeNull();
  });

  it("a stopped turn says Stopped by you, and an agent that is off says so in its words", () => {
    dock(data({ turn: { state: "cancelled", text: "half", error: null }, turn_items: [] , messages: [{ id: "m1", role: "user", content: "go", created_at: AT, harness: "claude", context: null }], items: [] }));
    expect(screen.getByText(STOPPED)).toBeInTheDocument();
    expect(screen.getByText("half")).toBeInTheDocument();
  });

  it("an agent that is off says so, and an empty session is ready to chat, with no questions", () => {
    const { unmount } = dock(data({ bot: { id: "analyst", name: "Analyst", enabled: false, harness: "claude" }, messages: [], items: [] }));
    expect(screen.getByText("This agent is off on the PC.")).toBeInTheDocument();
    unmount();
    dock(data({ messages: [], items: [] }));
    expect(screen.getByText("Ready to chat with Analyst")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "What should I look at first today?" })).toBeNull();
  });
});
