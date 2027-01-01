import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { HarnessInfo } from "../src/api/commands";
import { type CliEvent, type Envelope, setTransport, type Transport } from "../src/api/transport";
import { pickHarness } from "../src/components/chat/harness";
import { DeviceProvider, type Device } from "../src/design/primitives";
import { openOptions, pickValue } from "../src/design/primitives/testing";
import { effortLevels, modelChip, openModels, pickEngine, switchHarness } from "./chat-pickers";
import { Chat, forgetChatMemory } from "../src/pages/Chat";

function harness(name: string, over: Partial<HarnessInfo> = {}): HarnessInfo {
  return {
    name,
    display_name: name.toUpperCase(),
    status: "ready",
    detected: true,
    path: `/bin/${name}`,
    version: "1.0",
    enabled: true,
    default_model: "m1",
    extra_args: [],
    login_hint: null,
    last_turn: null,
    ...over,
  };
}

/** One stream the test ends by hand: `emit` an event, `finish` with an envelope; Stop calls `cancel`. */
interface PendingStream {
  argv: string[];
  emit: (e: CliEvent) => void;
  finish: (e: Envelope) => void;
  cancelled: boolean;
}

const runs: string[][] = [];
const streams: PendingStream[] = [];
/** The stored messages of a session, by id (`chat sessions show`). */
let messages: Record<string, unknown[]> = {};
/** The stored rows of a session's turns, by id. */
let items: Record<string, unknown[]> = {};
/** A read of this command waits for `open` (a slow answer, to see the loading parts). */
let held: { command: string; open: Promise<void> } | null = null;
let made = 0;
/** The levels `chat reasoning` lists, by harness; a harness with none lists none. */
let levels: Record<string, string[]> = {};

function transport(harnesses: HarnessInfo[], sessions: unknown[] = []): Transport {
  return {
    async run(argv) {
      runs.push(argv);
      const [a, b, c] = argv;
      if (held && `${a} ${b} ${c}` === held.command) await held.open;
      if (a === "bots" && b === "list") return { ok: true, schema: "vt.bots.list.v1", data: { items: [] } };
      if (a === "remote" && b === "status") return { ok: true, schema: "vt.remote.status.v1", data: { running: true, server: { name: "workstation" }, devices: { active: 0 }, pending_codes: 0 } };
      if (a === "runs" && b === "list") return { ok: true, schema: "vt.runs.list.v1", data: { total: 1, page: 1, page_size: 5, items: [{ id: "r_67341871", alpha: "mom_demo", dataset: "sample_panel", kind: "backtest" }] } };
      if (a === "data" && b === "list") return { ok: true, schema: "vt.data.list.v1", data: { items: [{ id: "sample_panel", interval: "1m", rows: 7500 }] } };
      if (a === "chat" && b === "search") return { ok: true, schema: "vt.chat.search.v1", data: { query: argv[2], items: [{ message_id: "m_9", session_id: "s_2", session_title: "Older chat", harness: "claude", model: "m1", role: "user", content: "the drawdown of the run", created_at: "2026-11-29T09:00:00Z" }] } };
      if (a === "chat" && b === "sessions" && c === "new") {
        made += 1;
        const session = { ...(sessions[0] as object), id: `s_made_${made}`, title: "New chat", message_count: 0, schedule_id: null };
        sessions.unshift(session);
        return { ok: true, schema: "vt.chat.sessions.new.v1", data: session };
      }
      if (a === "chat" && b === "harnesses") return { ok: true, schema: "vt.chat.harnesses.v1", data: { items: harnesses } };
      if (a === "chat" && b === "models") {
        return { ok: true, schema: "vt.chat.models.v1", data: { harness: argv[2], items: [{ id: "m1", name: "Model 1", is_default: true }], source: "static" } };
      }
      if (a === "chat" && b === "reasoning") return { ok: true, schema: "vt.chat.reasoning.v1", data: { harness: argv[2], items: levels[argv[2] ?? ""] ?? [], source: "static" } };
      if (a === "chat" && b === "sessions" && c === "list") return { ok: true, schema: "vt.chat.sessions.list.v1", data: { items: sessions } };
      if (a === "chat" && b === "sessions" && c === "show") {
        const found = sessions.find((one) => (one as { id: string }).id === argv[3]);
        return { ok: true, schema: "vt.chat.sessions.show.v1", data: { session: found, messages: messages[argv[3] ?? ""] ?? [], items: items[argv[3] ?? ""] ?? [] } };
      }
      if (a === "bots" && b === "schedules" && c === "list") {
        return { ok: true, schema: "vt.bots.schedules.list.v1", data: { items: [{ bot_id: "analyst", id: "morning-report", name: "Morning report" }], total: 1, scheduler: { enabled: true, running: true } } };
      }
      if (a === "bots" && b === "schedules" && c === "runs") {
        return { ok: true, schema: "vt.bots.schedules.runs.v1", data: { bot_id: "analyst", schedule_id: "morning-report", items: [{ run_id: "x", session_id: "s_5d6e7f80", trigger: "manual" }], total: 1 } };
      }
      return { ok: true, schema: "vt.ok.v1", data: {} };
    },
    stream(argv, onEvent) {
      let finish: (e: Envelope) => void = () => {};
      const done = new Promise<Envelope>((resolve) => {
        finish = resolve;
      });
      const pending: PendingStream = { argv, emit: onEvent, finish, cancelled: false };
      streams.push(pending);
      return {
        done,
        cancel() {
          pending.cancelled = true;
          onEvent({ event: "cancelled" });
          finish({ ok: false, schema: "vt.error.v1", error: { code: "CANCELLED", message: "cancelled" } });
        },
      };
    },
  };
}

function Where() {
  const location = useLocation();
  return <span data-testid="where">{`${location.pathname}${location.search}`}</span>;
}

const PHONE: Device = { platform: "app", widthClass: "phone" };
const TABLET: Device = { platform: "app", widthClass: "tablet" };

function renderChat(at = "/chat", device?: Device) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 0 } } });
  const page = (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[at]}>
        <Chat />
        <Where />
      </MemoryRouter>
    </QueryClientProvider>
  );
  return render(device ? <DeviceProvider value={device}>{page}</DeviceProvider> : page);
}

const message = () => screen.findByRole("textbox", { name: "Message" });

async function typeAndSend(text: string) {
  const box = await message();
  await waitFor(() => expect(box).toBeEnabled());
  fireEvent.change(box, { target: { value: text } });
  await waitFor(() => expect(screen.getByRole("button", { name: "Send" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
}

const CHAT = {
  id: "s_1",
  harness: "claude",
  model: "m1",
  reasoning: null,
  conversation_id: null,
  title: "Morning check",
  created_at: "2026-11-30T09:00:00Z",
  updated_at: "2026-11-30T09:30:00Z",
  message_count: 2,
  bot_id: null,
  schedule_id: null,
  home: false,
};
const OLDER = { ...CHAT, id: "s_2", title: "Older chat", updated_at: "2026-11-29T09:00:00Z", bot_id: "analyst" };
const STORED = [
  { id: "m_1", session_id: "s_1", role: "user", content: "How did paper do overnight?", created_at: "2026-11-30T09:29:40Z" },
  { id: "m_2", session_id: "s_1", role: "assistant", content: "Equity is up 0.4 %.", created_at: "2026-11-30T09:30:00Z" },
];

beforeEach(() => {
  localStorage.clear();
  messages = {};
  items = {};
  held = null;
  made = 0;
  levels = {};
  forgetChatMemory();
});

afterEach(() => {
  runs.length = 0;
  streams.length = 0;
  setTransport(null);
  vi.restoreAllMocks();
});

describe("harness choice", () => {
  const list = [harness("agy", { status: "not_detected" }), harness("claude"), harness("codex")];

  it("takes the last used while it is ready, else the first ready one, else none", () => {
    expect(pickHarness(list, "codex")).toBe("codex");
    expect(pickHarness(list, "agy")).toBe("claude");
    expect(pickHarness(list, "gone")).toBe("claude");
    expect(pickHarness(list, null)).toBe("claude");
    expect(pickHarness([harness("agy", { status: "disabled" })], "agy")).toBeNull();
  });
});

describe("the conversations and the open one", () => {
  it("lists the conversations in the dropdown and shows the transcript of the newest", async () => {
    messages = { s_1: STORED };
    setTransport(transport([harness("claude")], [CHAT, OLDER]));
    renderChat();
    expect(await screen.findByText("How did paper do overnight?")).toBeInTheDocument();
    expect(screen.getByText("Equity is up 0.4 %.")).toBeInTheDocument();
    expect(runs).toContainEqual(["chat", "sessions", "list", "--limit", "100"]);
    expect(runs).toContainEqual(["chat", "sessions", "show", "s_1"]);
    const options = openOptions("All chats");
    expect(options.map((option) => option.getAttribute("data-value"))).toEqual(expect.arrayContaining(["s_1", "s_2"]));
  });

  it("opens the conversation of /chat?session=<id> and another one from the dropdown", async () => {
    messages = { s_1: STORED };
    setTransport(transport([harness("claude")], [CHAT, OLDER]));
    renderChat("/chat?session=s_1");
    expect(await screen.findByText("Equity is up 0.4 %.")).toBeInTheDocument();
    pickValue("All chats", "s_2");
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/chat?session=s_2"));
    await waitFor(() => expect(runs).toContainEqual(["chat", "sessions", "show", "s_2"]));
  });

  it("says so when there is no conversation yet", async () => {
    setTransport(transport([harness("claude")], []));
    renderChat();
    expect(await screen.findByText("No conversations yet")).toBeInTheDocument();
    expect(screen.getByText(/Ask anything\./)).toBeInTheDocument();
  });

  it("searches the messages from the dropdown and lists the chat that matched", async () => {
    setTransport(transport([harness("claude")], [CHAT, OLDER]));
    renderChat();
    await screen.findByText("Morning check", { selector: "button *" });
    openOptions("All chats");
    fireEvent.change(screen.getByRole("combobox", { name: "Search All chats" }), { target: { value: "drawdown" } });
    await waitFor(() => expect(runs).toContainEqual(["chat", "search", "drawdown", "--limit", "50"]), { timeout: 3000 });
    expect(await screen.findByText(/the drawdown of the run/)).toBeInTheDocument();
  });

  it("shows the server under the composer, with the harness and model the chat sends with", async () => {
    setTransport(transport([harness("claude")], [CHAT]));
    renderChat();
    expect(await screen.findByText(/workstation/)).toHaveTextContent("CLAUDE · m1");
  });
});

describe("the composer", () => {
  it("sends with the harness of the chat, and a send never carries a model the person did not pick", async () => {
    setTransport(transport([harness("claude")], [CHAT]));
    renderChat("/chat?session=s_1");
    await typeAndSend("hello");
    await waitFor(() => expect(streams).toHaveLength(1));
    expect(streams[0]!.argv).toEqual(["chat", "send", "--", "s_1", "hello"]);
  });

  it("sends with the harness and model picked for the chat, and the page once its switch is on", async () => {
    setTransport(transport([harness("claude"), harness("agy", { default_model: "g1" })], [CHAT]));
    renderChat("/chat?session=s_1&context=%2Fresearch%2Fruns%2Fr_67341871");
    await message();
    pickEngine("agy", "Model 1");
    fireEvent.click(screen.getByRole("switch", { name: "Page context" }));
    await typeAndSend("hello");
    await waitFor(() => expect(streams).toHaveLength(1));
    expect(streams[0]!.argv).toEqual(["chat", "send", "--harness", "agy", "--model", "m1", "--context-url", "/research/runs/r_67341871", "--", "s_1", "hello"]);
  });

  it("Attach lists the newest runs and datasets, and the one picked goes with the message, once", async () => {
    setTransport(transport([harness("claude")], [CHAT]));
    renderChat("/chat?session=s_1");
    await message();
    fireEvent.click(screen.getByRole("button", { name: "Attach" }));
    expect(await screen.findByText("r_67341871")).toBeInTheDocument();
    expect(screen.getByText("sample_panel")).toBeInTheDocument();
    fireEvent.click(screen.getByText("r_67341871"));
    expect(await screen.findByRole("group", { name: "File 1: r_67341871" })).toHaveTextContent("Run of this app");
    await typeAndSend("look at it");
    await waitFor(() => expect(streams).toHaveLength(1));
    expect(streams[0]!.argv).toEqual(["chat", "send", "--context-url", "/research/runs/r_67341871", "--", "s_1", "look at it"]);
    // It is a file of that message now, and the next one goes without it.
    expect(screen.queryByRole("group", { name: "File 1: r_67341871" })).toBeNull();
    expect(within(screen.getByRole("article", { name: /^You, / })).getByRole("list", { name: "Files" })).toHaveTextContent("r_67341871");
  });

  it("a harness that is not ready shows its sign-in command and keeps Send closed", async () => {
    setTransport(transport([harness("claude", { status: "planned", login_hint: "claude login" })], [CHAT]));
    renderChat("/chat?session=s_1");
    await screen.findByRole("textbox", { name: "Message" });
    expect(await screen.findByText("claude login")).toBeInTheDocument();
    expect(screen.getByText("Sign in to CLAUDE to send messages")).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "Message" }), { target: { value: "hi" } });
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    expect(screen.getByText("Sign in to send")).toBeInTheDocument();
  });

  it("a harness that is not found says it is not set up, with no command to run", async () => {
    setTransport(transport([harness("claude", { status: "not_detected", detected: false, login_hint: null })], [CHAT]));
    renderChat("/chat?session=s_1");
    expect(await screen.findByText(/is not set up on this computer/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  });
});

describe("turn states", () => {
  it("Working, then the reply as it streams, then its line", async () => {
    setTransport(transport([harness("claude")], [CHAT]));
    renderChat("/chat?session=s_1");
    await typeAndSend("hello");
    await waitFor(() => expect(streams).toHaveLength(1));
    // Nothing is written yet: the composer offers Stop, and the text stays in the transcript while the turn runs.
    expect(screen.getByRole("button", { name: "Stop" })).toBeInTheDocument();
    expect(screen.getByText("hello")).toBeInTheDocument();

    act(() => streams[0]!.emit({ event: "delta", text: "partial " }));
    expect(await screen.findByText("partial")).toBeInTheDocument();
    act(() => streams[0]!.emit({ event: "delta", text: "answer" }));
    expect(screen.getByText("partial answer")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Stop" })).toBeInTheDocument();

    const reply = { id: "m_reply", session_id: "s_1", role: "assistant", content: "partial answer", created_at: "2026-11-30T09:31:00Z" };
    messages = { s_1: [...STORED, { id: "m_u", session_id: "s_1", role: "user", content: "hello", created_at: "2026-11-30T09:30:50Z" }, reply] };
    await act(async () => streams[0]!.finish({ ok: true, schema: "vt.chat.send.v1", data: { session: CHAT, message: reply, usage: { input_tokens: 12, output_tokens: 3 } } }));
    expect(await screen.findByText(/^09:31 · 15.tokens$/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
  });

  it("a reply that failed shows the reason, and Retry sends the same text again", async () => {
    setTransport(transport([harness("claude")], [CHAT]));
    renderChat("/chat?session=s_1");
    await typeAndSend("-- odd text");
    await waitFor(() => expect(streams).toHaveLength(1));
    await act(async () =>
      streams[0]!.finish({ ok: false, schema: "vt.error.v1", error: { code: "CONFIG_ERROR", message: "Harness 'claude' exited with code 1" } }),
    );
    expect(await screen.findByText("Harness 'claude' exited with code 1")).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "The reply failed" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Switch harness" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(streams).toHaveLength(2));
    expect(streams[1]!.argv.slice(-3)).toEqual(["--", "s_1", "-- odd text"]);
  });

  // QA-05 N-04: after a reload only the stored marker is left. The server stores a sentence of its own ("The reply failed. Harness 'pi'
  // error.", never the harness's text); the chat shows it as the failure it was, with Retry.
  it("a failed turn after a reload shows the failure row with the stored sentence and Retry, which sends the message before it", async () => {
    messages = {
      s_1: [
        { id: "m_1", session_id: "s_1", role: "user", content: "boom", created_at: "2026-11-30T09:29:40Z" },
        { id: "m_2", session_id: "s_1", role: "assistant", content: "The reply failed. Harness 'claude' exited with code 1.", created_at: "2026-11-30T09:30:00Z" },
      ],
    };
    setTransport(transport([harness("claude")], [CHAT]));
    renderChat("/chat?session=s_1");
    expect(await screen.findByRole("group", { name: "The reply failed" })).toHaveTextContent("Harness 'claude' exited with code 1.");
    // the marker is the failure row, not also a message above it
    expect(screen.getAllByText(/Harness 'claude' exited with code 1/)).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(streams).toHaveLength(1));
    expect(streams[0]!.argv.slice(-3)).toEqual(["--", "s_1", "boom"]);
  });

  it("a marker with no sentence (an older one, or the code only) shows what it says, and a chat that ends in an answer shows no failure", async () => {
    messages = {
      s_1: [
        { id: "m_1", session_id: "s_1", role: "user", content: "boom", created_at: "2026-11-30T09:29:40Z" },
        { id: "m_2", session_id: "s_1", role: "assistant", content: "The reply failed (CONFIG_ERROR).", created_at: "2026-11-30T09:30:00Z" },
      ],
    };
    setTransport(transport([harness("claude")], [CHAT]));
    const first = renderChat("/chat?session=s_1");
    expect(await screen.findByRole("group", { name: "The reply failed" })).toHaveTextContent("The reply failed (CONFIG_ERROR).");
    first.unmount();
    messages = { s_1: [...STORED, { id: "m_3", session_id: "s_1", role: "user", content: "again", created_at: "2026-11-30T09:31:00Z" }] };
    renderChat("/chat?session=s_1");
    expect(await screen.findByText("Equity is up 0.4 %.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  });

  it("Stop cancels the stream and keeps the partial text", async () => {
    setTransport(transport([harness("claude")], [CHAT]));
    renderChat("/chat?session=s_1");
    await typeAndSend("long one");
    await waitFor(() => expect(streams).toHaveLength(1));
    act(() => streams[0]!.emit({ event: "delta", text: "half an answer" }));
    fireEvent.click(await screen.findByRole("button", { name: "Stop" }));
    await waitFor(() => expect(streams[0]!.cancelled).toBe(true));
    expect(await screen.findByText("Stopped by you")).toBeInTheDocument();
    expect(screen.getByText("half an answer")).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "The reply failed" })).toBeNull();
  });
});

describe("loading, updating and busy", () => {
  it("draws the loading parts of the first read with their names, then a second read keeps the data and says Updating", async () => {
    let open: () => void = () => undefined;
    held = { command: "chat sessions show", open: new Promise<void>((resolve) => (open = resolve)) };
    messages = { s_1: STORED, s_2: [] };
    setTransport(transport([harness("claude")], [CHAT, OLDER]));
    renderChat("/chat?session=s_1");
    expect(await screen.findByLabelText("Loading the chats")).toBeInTheDocument();
    open();
    expect(await screen.findByText("Equity is up 0.4 %.")).toBeInTheDocument();
    expect(screen.queryByLabelText("Loading the chats")).toBeNull();

    // Another chat: the list stays, the new one is read again, and the mark appears after 250 ms.
    let again: () => void = () => undefined;
    held = { command: "chat sessions show", open: new Promise<void>((resolve) => (again = resolve)) };
    pickValue("All chats", "s_2");
    expect(await screen.findByLabelText("Loading the messages")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Older chat/ })).toHaveAttribute("aria-selected", "true");
    expect(await screen.findByText("Updating", {}, { timeout: 3000 })).toBeInTheDocument();
    again();
    await waitFor(() => expect(screen.queryByText("Updating")).toBeNull());
  });

  it("the timed re-read shows new messages and no Updating mark", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      messages = { s_1: STORED };
      setTransport(transport([harness("claude")], [CHAT]));
      renderChat("/chat?session=s_1");
      expect(await screen.findByText("Equity is up 0.4 %.")).toBeInTheDocument();
      let again: () => void = () => undefined;
      held = { command: "chat sessions show", open: new Promise<void>((resolve) => (again = resolve)) };
      messages = { s_1: [...STORED, { id: "m_new", session_id: "s_1", role: "assistant", content: "Posted by someone else.", created_at: "2026-11-30T09:40:00Z" }] };
      await act(async () => {
        await vi.advanceTimersByTimeAsync(16_000);
      });
      // The re-read is in flight for longer than the 250 ms after which a person's own read shows the mark.
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1_000);
      });
      expect(screen.queryByText("Updating")).toBeNull();
      expect(screen.getByText("Equity is up 0.4 %.")).toBeInTheDocument();
      again();
      expect(await screen.findByText("Posted by someone else.")).toBeInTheDocument();
      expect(screen.queryByText("Updating")).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("the rows of a turn another window runs come as it runs, each once, with the time of a call; then the answer", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const working = { ...CHAT, work: { state: "working", activity: "tool", since: "2026-11-30T09:29:40Z", needs: null } };
      const call = { id: "1", kind: "tool", at: "2026-11-30T09:29:41Z", name: "Bash", input: "vth runs list", state: "running", message_id: "m_1" };
      const listed: unknown[] = [working];
      messages = { s_1: STORED.slice(0, 1) };
      items = { s_1: [call] };
      setTransport(transport([harness("claude")], listed));
      renderChat("/chat?session=s_1");
      const log = await screen.findByRole("log");
      expect(await within(log).findByText("Bash vth runs list")).toBeInTheDocument();
      expect(screen.getByText(/is replying to a message from another device/)).toBeInTheDocument();

      items = { s_1: [{ ...call, state: "done", output: "3 runs", ms: 4200 }, { id: "2", kind: "notice", at: call.at, text: "Took a second look", message_id: "m_1" }] };
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2_100);
      });
      expect(within(log).getByText("Took a second look")).toBeInTheDocument();
      expect(within(log).getAllByText("Bash vth runs list")).toHaveLength(1);
      expect(within(log).getByText("4.2 s")).toBeInTheDocument();

      listed[0] = { ...working, work: { ...working.work, state: "done", activity: null } };
      messages = { s_1: STORED };
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2_100);
      });
      expect(within(log).getAllByText("Equity is up 0.4 %.")).toHaveLength(1);
      expect(within(log).getAllByText("Bash vth runs list")).toHaveLength(1);
      expect(within(log).getAllByText("Took a second look")).toHaveLength(1);
      expect(screen.queryByText(/is replying to a message/)).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("New chat takes one press: a second press while it works makes no second session", async () => {
    let open: () => void = () => undefined;
    setTransport(transport([harness("claude")], [CHAT]));
    renderChat("/chat?session=s_1");
    await message();
    fireEvent.click(await screen.findByRole("button", { name: "Chat actions" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /New chat with another agent/ }));
    const start = await screen.findByRole("button", { name: "Start chat" });
    await waitFor(() => expect(start).toBeEnabled());
    held = { command: "chat sessions new", open: new Promise<void>((resolve) => (open = resolve)) };
    fireEvent.click(start);
    fireEvent.click(start);
    await waitFor(() => expect(runs.filter((argv) => argv[1] === "sessions" && argv[2] === "new")).toHaveLength(1));
    open();
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/chat?session=s_made_1"));
    expect(runs.filter((argv) => argv[1] === "sessions" && argv[2] === "new")).toHaveLength(1);
  });
});

describe("from 1024 px up", () => {
  it("has New chat in the header's menu and no button for it, beside New session", async () => {
    setTransport(transport([harness("claude")], [CHAT]));
    renderChat("/chat?session=s_1");
    await message();
    expect(screen.queryByRole("button", { name: "New chat" })).toBeNull();
    expect(screen.getByRole("button", { name: "New session" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Chat actions" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /New chat with another agent/ }));
    expect(await screen.findByRole("dialog", { name: "New chat" })).toBeInTheDocument();
  });

  it("keeps the New chat of the page without any chat", async () => {
    setTransport(transport([harness("claude")], []));
    renderChat("/chat");
    expect(await screen.findByRole("button", { name: "New chat" })).toBeInTheDocument();
  });
});

describe("below 1024 px", () => {
  const sheet = async (name: string) => {
    fireEvent.click(await screen.findByRole("button", { name: /^Switch session: / }));
    return screen.findByRole("dialog", { name });
  };

  it.each([PHONE, TABLET])("shows the newest chat with a composer for text only, and no tabs: %o", async (device) => {
    messages = { s_1: STORED };
    setTransport(transport([harness("claude")], [CHAT, OLDER]));
    renderChat("/chat", device);
    expect(await screen.findByText("Equity is up 0.4 %.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Switch session: Morning check" })).toBeInTheDocument();
    expect(screen.queryByRole("tab")).toBeNull();
    expect(screen.queryByRole("button", { name: "Attach" })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Harness: / })).toBeNull();
  });

  it("switches the chat from the sheet of the header", async () => {
    setTransport(transport([harness("claude")], [CHAT, OLDER]));
    renderChat("/chat?session=s_1", PHONE);
    const chats = await sheet("Chats");
    expect(within(chats).getByRole("searchbox", { name: "Search chats" })).toBeInTheDocument();
    fireEvent.click(within(chats).getByText("Older chat"));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/chat?session=s_2"));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("starts a session with a harness, says so until the PC answers, and opens it", async () => {
    let open: () => void = () => undefined;
    setTransport(transport([harness("claude")], [CHAT]));
    renderChat("/chat?session=s_1", PHONE);
    fireEvent.click(within(await sheet("Chats")).getByRole("button", { name: "New session" }));
    const step = await screen.findByRole("dialog", { name: "New session" });
    held = { command: "chat sessions new", open: new Promise<void>((resolve) => (open = resolve)) };
    fireEvent.click(within(step).getByRole("button", { name: /claude/i }));
    expect(await screen.findByText("Starting the session…")).toBeInTheDocument();
    open();
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/chat?session=s_made_1"));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(runs.filter((argv) => argv[1] === "sessions" && argv[2] === "new")).toHaveLength(1);
  });

  it("starts a chat with another agent from the header's menu", async () => {
    setTransport(transport([harness("claude")], [CHAT]));
    renderChat("/chat?session=s_1", PHONE);
    fireEvent.click(await screen.findByRole("button", { name: "Chat actions" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /New chat with another agent/ }));
    expect(await screen.findByRole("dialog", { name: "New chat" })).toBeInTheDocument();
  });

  it("puts the text of the address in the composer once, and never sends it", async () => {
    setTransport(transport([harness("claude")], [CHAT]));
    renderChat("/chat?session=s_1&draft=Install%20this", PHONE);
    await waitFor(async () => expect(await message()).toHaveValue("Install this"));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent(/^\/chat\?session=s_1$/));
    expect(streams).toHaveLength(0);
  });
});

describe("a chat a schedule opened", () => {
  const scheduled = {
    id: "s_5d6e7f80",
    harness: "claude",
    model: "m1",
    reasoning: null,
    conversation_id: null,
    title: "Morning report",
    created_at: "2026-11-23T02:00:01Z",
    updated_at: "2026-11-23T02:03:10Z",
    message_count: 2,
    bot_id: "analyst",
    schedule_id: "morning-report",
  };
  const plain = { ...scheduled, id: "s_00000001", title: "Hello", schedule_id: null };

  it("opens the session of /chat?session=<id> and says which schedule opened it", async () => {
    setTransport(transport([harness("claude")], [scheduled, plain]));
    renderChat("/chat?session=s_5d6e7f80");

    expect(await screen.findByText('Opened by the schedule "Morning report", run by hand on 2026-11-23 02:00 UTC.')).toBeInTheDocument();
    expect(screen.getByText("Scheduled")).toBeInTheDocument();
    expect(runs).toContainEqual(["chat", "sessions", "show", "s_5d6e7f80"]);
    fireEvent.click(screen.getByRole("button", { name: /Open schedule/ }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/schedules?schedule=analyst%3Amorning-report"));
  });

  it("shows no such line on a session no schedule opened", async () => {
    setTransport(transport([harness("claude")], [scheduled, plain]));
    renderChat("/chat?session=s_00000001");

    await waitFor(() => expect(runs).toContainEqual(["chat", "sessions", "show", "s_00000001"]));
    await message();
    expect(screen.queryByText(/^Opened by the schedule/)).toBeNull();
    expect(screen.queryByRole("button", { name: /Open schedule/ })).toBeNull();
  });
});

describe("the reasoning picker", () => {
  const FINISH = (reply: object) => ({ ok: true as const, schema: "vt.chat.send.v1", data: { session: CHAT, message: reply, usage: null } });

  it("lists the levels of the harness, sends the one picked with every turn, and forgets it with the harness", async () => {
    levels = { claude: ["low", "high"], agy: [] };
    setTransport(transport([harness("claude"), harness("agy")], [CHAT]));
    renderChat("/chat?session=s_1");
    await message();
    await waitFor(() => expect(runs).toContainEqual(["chat", "reasoning", "claude", "--model", "m1"]));
    await within(openModels()).findByRole("radio", { name: "High" });
    expect(effortLevels()).toEqual(["Default", "Low", "High"]);
    fireEvent.click(within(openModels()).getByRole("radio", { name: "High" }));
    expect(modelChip()).toHaveTextContent("Model 1 High");

    await typeAndSend("first");
    await waitFor(() => expect(streams).toHaveLength(1));
    expect(streams[0]!.argv).toEqual(["chat", "send", "--reasoning", "high", "--", "s_1", "first"]);
    await act(async () => streams[0]!.finish(FINISH({ id: "m_r1", session_id: "s_1", role: "assistant", content: "ok", created_at: "2026-11-30T09:31:00Z" })));

    // the next turn of the same harness keeps it
    await typeAndSend("second");
    await waitFor(() => expect(streams).toHaveLength(2));
    expect(streams[1]!.argv).toEqual(["chat", "send", "--reasoning", "high", "--", "s_1", "second"]);
    await act(async () => streams[1]!.finish(FINISH({ id: "m_r2", session_id: "s_1", role: "assistant", content: "ok", created_at: "2026-11-30T09:32:00Z" })));

    // a harness with no levels has no picker, and the level of the old one is not sent with it
    pickEngine("agy", "Model 1");
    await waitFor(() => expect(effortLevels()).toEqual([]));
    await typeAndSend("third");
    await waitFor(() => expect(streams).toHaveLength(3));
    expect(streams[2]!.argv).toEqual(["chat", "send", "--harness", "agy", "--model", "m1", "--", "s_1", "third"]);
    await act(async () => streams[2]!.finish(FINISH({ id: "m_r3", session_id: "s_1", role: "assistant", content: "ok", created_at: "2026-11-30T09:33:00Z" })));

    // back on the harness that has levels, the pick starts again from the harness's own
    pickEngine("claude", "Model 1");
    await waitFor(() => expect(modelChip()).toHaveTextContent(/^Model 1$/));
    await typeAndSend("fourth");
    await waitFor(() => expect(streams).toHaveLength(4));
    expect(streams[3]!.argv).toEqual(["chat", "send", "--harness", "claude", "--model", "m1", "--", "s_1", "fourth"]);
  });

  it("is not there for a harness whose `chat reasoning` lists nothing", async () => {
    setTransport(transport([harness("claude")], [CHAT]));
    renderChat("/chat?session=s_1");
    await message();
    await waitFor(() => expect(runs).toContainEqual(["chat", "reasoning", "claude", "--model", "m1"]));
    expect(effortLevels()).toEqual([]);
  });
});

describe("the row of a harness that was switched", () => {
  const SEEN = (harnessName: string) => [
    { id: "m_1", session_id: "s_1", role: "user", content: "How did paper do overnight?", created_at: "2026-11-30T09:29:40Z", harness: harnessName },
    { id: "m_2", session_id: "s_1", role: "assistant", content: "Equity is up 0.4 %.", created_at: "2026-11-30T09:30:00Z", harness: harnessName },
  ];
  const two = () => [harness("claude"), harness("agy")];

  it("says that the new harness does not see the earlier messages, and not of the one that wrote them", async () => {
    messages = { s_1: SEEN("claude") };
    setTransport(transport(two(), [CHAT]));
    renderChat("/chat?session=s_1");
    await screen.findByText("Equity is up 0.4 %.");
    switchHarness("agy");
    expect(await screen.findByText("Harness switched to AGY. It does not see the earlier messages of this chat.")).toBeInTheDocument();
    switchHarness("claude");
    expect(await screen.findByText("Harness switched to CLAUDE")).toBeInTheDocument();
  });

  it("does not say it in a chat with no messages, and a plain chat has no default to set", async () => {
    setTransport(transport(two(), [{ ...CHAT, message_count: 0 }]));
    renderChat("/chat?session=s_1");
    await message();
    switchHarness("agy");
    expect(await screen.findByText("Harness switched to AGY")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Use as the agent's default" })).toBeNull();
  });

  it("takes the harness of the chat when its messages do not name one", async () => {
    messages = { s_1: STORED };
    setTransport(transport(two(), [CHAT]));
    renderChat("/chat?session=s_1");
    await screen.findByText("Equity is up 0.4 %.");
    switchHarness("agy");
    expect(await screen.findByText(/^Harness switched to AGY\. It does not see/)).toBeInTheDocument();
  });

  it("makes it the agent's default: the old harness's model and level go with it", async () => {
    messages = { s_2: STORED };
    setTransport(transport(two(), [OLDER]));
    renderChat("/chat?session=s_2");
    await screen.findByText("Equity is up 0.4 %.");
    switchHarness("agy");
    fireEvent.click(await screen.findByRole("button", { name: "Use as the agent's default" }));
    expect(await screen.findByText("AGY is now the default of this agent")).toBeInTheDocument();
    expect(runs).toContainEqual(["bots", "edit", "--harness", "agy", "--clear-model", "--clear-reasoning", "--", "analyst"]);
  });

});
