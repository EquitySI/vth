import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { HarnessInfo } from "../src/api/commands";
import { type CliEvent, type Envelope, setTransport, type Transport } from "../src/api/transport";
import { Composer } from "../src/components/chat/Composer";
import { pickHarness } from "../src/components/chat/harness";
import { HarnessPanel } from "../src/components/chat/HarnessPanel";
import { MessageBody } from "../src/components/chat/Transcript";
import { DeviceProvider, type Device } from "../src/design/primitives";
import { openOptions, pickValue, selectControl } from "../src/design/primitives/testing";
import { parseMarkdownBlocks } from "../src/lib/markdown";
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
/** A read of this command waits for `open` (a slow answer, to see the loading parts). */
let held: { command: string; open: Promise<void> } | null = null;
let made = 0;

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
      if (a === "chat" && b === "reasoning") return { ok: true, schema: "vt.chat.reasoning.v1", data: { harness: argv[2], items: [], source: "static" } };
      if (a === "chat" && b === "sessions" && c === "list") return { ok: true, schema: "vt.chat.sessions.list.v1", data: { items: sessions } };
      if (a === "chat" && b === "sessions" && c === "show") {
        const found = sessions.find((one) => (one as { id: string }).id === argv[3]);
        return { ok: true, schema: "vt.chat.sessions.show.v1", data: { session: found, messages: messages[argv[3] ?? ""] ?? [] } };
      }
      if (a === "bots" && b === "schedules" && c === "list") {
        return { ok: true, schema: "vt.bots.schedules.list.v1", data: { items: [{ bot_id: "analyst", id: "morning-report", name: "Morning report" }], total: 1, scheduler: { enabled: true, running: true } } };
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
  held = null;
  made = 0;
  forgetChatMemory();
});

afterEach(() => {
  runs.length = 0;
  streams.length = 0;
  setTransport(null);
  vi.restoreAllMocks();
});

describe("markdown blocks", () => {
  it("splits paragraphs and fenced code, and an open fence runs to the end", () => {
    expect(parseMarkdownBlocks("one\n\ntwo\n```py\nprint(1)\n```\nthree\n```\nopen")).toEqual([
      { type: "paragraph", text: "one" },
      { type: "paragraph", text: "two" },
      { type: "code", language: "py", code: "print(1)" },
      { type: "paragraph", text: "three" },
      { type: "code", language: "", code: "open" },
    ]);
  });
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
    const options = openOptions("Chat");
    expect(options.map((option) => option.getAttribute("data-value"))).toEqual(expect.arrayContaining(["s_1", "s_2"]));
  });

  it("opens the conversation of /chat?session=<id> and another one from the dropdown", async () => {
    messages = { s_1: STORED };
    setTransport(transport([harness("claude")], [CHAT, OLDER]));
    renderChat("/chat?session=s_1");
    expect(await screen.findByText("Equity is up 0.4 %.")).toBeInTheDocument();
    pickValue("Chat", "s_2");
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
    openOptions("Chat");
    fireEvent.change(screen.getByRole("combobox", { name: "Search Chat" }), { target: { value: "drawdown" } });
    await waitFor(() => expect(runs).toContainEqual(["chat", "search", "drawdown", "--limit", "50"]), { timeout: 3000 });
    expect(await screen.findByText(/the drawdown of the run/)).toBeInTheDocument();
  });

  it("shows the server under the composer, with the harness and model the chat sends with", async () => {
    setTransport(transport([harness("claude")], [CHAT]));
    renderChat();
    expect(await screen.findByText(/workstation/)).toHaveTextContent("claude · m1");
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

  it("sends with the harness and model picked for the chat, and the page attached to it", async () => {
    setTransport(transport([harness("claude"), harness("agy", { default_model: "g1" })], [CHAT]));
    renderChat("/chat?session=s_1&context=%2Fruns%2Fr_67341871");
    await message();
    await waitFor(() => expect(openOptions("Harness and model").length).toBeGreaterThan(1));
    pickValue("Harness and model", "agy:m1");
    await typeAndSend("hello");
    await waitFor(() => expect(streams).toHaveLength(1));
    expect(streams[0]!.argv).toEqual(["chat", "send", "--harness", "agy", "--model", "m1", "--context-url", "/runs/r_67341871", "--", "s_1", "hello"]);
  });

  it("Attach lists the newest runs and datasets, and the one picked goes into the address", async () => {
    setTransport(transport([harness("claude")], [CHAT]));
    renderChat("/chat?session=s_1");
    await message();
    fireEvent.click(screen.getByRole("button", { name: "Attach" }));
    expect(await screen.findByText("r_67341871")).toBeInTheDocument();
    expect(screen.getByText("sample_panel")).toBeInTheDocument();
    fireEvent.click(screen.getByText("r_67341871"));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/chat?session=s_1&context=%2Fruns%2Fr_67341871"));
  });

  it("a harness that is not ready shows its sign-in command and keeps Send closed", async () => {
    setTransport(transport([harness("claude", { status: "planned", login_hint: "claude login" })], [CHAT]));
    renderChat("/chat?session=s_1");
    await screen.findByRole("textbox", { name: "Message" });
    expect(await screen.findByText("claude login")).toBeInTheDocument();
    expect(screen.getByText("Sign in to claude to send messages")).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "Message" }), { target: { value: "hi" } });
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  });

  it("a harness that is not found says it is not set up, with no command to run", async () => {
    setTransport(transport([harness("claude", { status: "not_detected", detected: false, login_hint: null })], [CHAT]));
    renderChat("/chat?session=s_1");
    expect(await screen.findByText(/is not set up on this computer/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  });
});

describe("turn states", () => {
  it("Working, then the reply as it streams, then its time", async () => {
    setTransport(transport([harness("claude")], [CHAT]));
    renderChat("/chat?session=s_1");
    await typeAndSend("hello");
    await waitFor(() => expect(streams).toHaveLength(1));
    expect(screen.getByText("Working…")).toBeInTheDocument();
    // The text stays in the transcript while the turn runs.
    expect(screen.getByText("hello")).toBeInTheDocument();

    act(() => streams[0]!.emit({ event: "delta", text: "partial " }));
    expect(await screen.findByText("partial")).toBeInTheDocument();
    act(() => streams[0]!.emit({ event: "delta", text: "answer" }));
    expect(screen.getByText("partial answer")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Stop" })).toBeInTheDocument();

    const reply = { id: "m_reply", session_id: "s_1", role: "assistant", content: "partial answer", created_at: "2026-11-30T09:31:00Z" };
    messages = { s_1: [...STORED, { id: "m_u", session_id: "s_1", role: "user", content: "hello", created_at: "2026-11-30T09:30:50Z" }, reply] };
    await act(async () => streams[0]!.finish({ ok: true, schema: "vt.chat.send.v1", data: { session: CHAT, message: reply, usage: { input_tokens: 12, output_tokens: 3 } } }));
    expect(await screen.findByText(/12 tokens in, 3 out/)).toBeInTheDocument();
    expect(screen.queryByText("Working…")).toBeNull();
  });

  it("a reply that failed shows the reason, and Send again sends the same text again", async () => {
    setTransport(transport([harness("claude")], [CHAT]));
    renderChat("/chat?session=s_1");
    await typeAndSend("-- odd text");
    await waitFor(() => expect(streams).toHaveLength(1));
    await act(async () =>
      streams[0]!.finish({ ok: false, schema: "vt.error.v1", error: { code: "CONFIG_ERROR", message: "Harness 'claude' exited with code 1" } }),
    );
    expect(await screen.findByText("Harness 'claude' exited with code 1")).toBeInTheDocument();
    expect(screen.getByText("The reply failed")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Send again" }));
    await waitFor(() => expect(streams).toHaveLength(2));
    expect(streams[1]!.argv.slice(-3)).toEqual(["--", "s_1", "-- odd text"]);
  });

  it("Stop cancels the stream and keeps the partial text", async () => {
    setTransport(transport([harness("claude")], [CHAT]));
    renderChat("/chat?session=s_1");
    await typeAndSend("long one");
    await waitFor(() => expect(streams).toHaveLength(1));
    act(() => streams[0]!.emit({ event: "delta", text: "half an answer" }));
    fireEvent.click(await screen.findByRole("button", { name: "Stop" }));
    await waitFor(() => expect(streams[0]!.cancelled).toBe(true));
    expect(await screen.findByText("Stopped before the reply was finished.")).toBeInTheDocument();
    expect(screen.getByText("half an answer")).toBeInTheDocument();
    expect(screen.queryByText("The reply failed")).toBeNull();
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
    pickValue("Chat", "s_2");
    expect(await screen.findByLabelText("Loading the messages")).toBeInTheDocument();
    expect(selectControl("Chat")).toHaveTextContent("Older chat");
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

  it("New chat takes one press: a second press while it works makes no second session", async () => {
    let open: () => void = () => undefined;
    setTransport(transport([harness("claude")], [CHAT]));
    renderChat("/chat?session=s_1");
    await message();
    fireEvent.click(await screen.findByRole("button", { name: "New chat" }));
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

describe("composer keys", () => {
  it("Enter sends and Shift+Enter does not", () => {
    const onSend = vi.fn();
    render(<Composer value="hi" onChange={() => {}} onSend={onSend} onStop={() => {}} busy={false} label="Prompt" placeholder="" />);
    const box = screen.getByRole("textbox", { name: "Prompt" });
    fireEvent.keyDown(box, { key: "Enter", shiftKey: true });
    expect(onSend).not.toHaveBeenCalled();
    fireEvent.keyDown(box, { key: "Enter" });
    expect(onSend).toHaveBeenCalledTimes(1);
  });
});

describe("messages", () => {
  it("a code block has Copy, which copies only its code", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    render(<MessageBody content={"Run this:\n```sh\nvth chat harnesses\n```"} />);
    expect(screen.getByText("sh")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Copy code" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith("vth chat harnesses"));
    expect(await screen.findByText("Copied")).toBeInTheDocument();
  });

  it("folds past 40 lines until opened", () => {
    const content = Array.from({ length: 50 }, (_, i) => `line ${i + 1}`).join("\n");
    render(<MessageBody content={content} />);
    expect(screen.queryByText(/line 45/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show all 50 lines" }));
    expect(screen.getByText(/line 45/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Show less" })).toBeInTheDocument();
  });
});

describe("harness panel", () => {
  it("shows the state, version, a sign-in command to copy and the last failure", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    const onSelect = vi.fn();
    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <HarnessPanel
          harnesses={[
            harness("codex", {
              version: "0.9.1",
              login_hint: "codex login",
              last_turn: { ok: false, at: "2026-11-30T09:15:00Z", code: "CONFIG_ERROR", message: null },
            }),
            harness("claude"),
          ]}
          selected="claude"
          onSelect={onSelect}
          onClose={() => {}}
        />
      </QueryClientProvider>,
    );
    const row = screen.getByTestId("harness-codex");
    expect(within(row).getByText("Ready")).toBeInTheDocument();
    expect(within(row).getByText("0.9.1")).toBeInTheDocument();
    expect(within(row).getByText("codex login")).toBeInTheDocument();
    expect(within(row).getByText(/Last turn failed .*CONFIG_ERROR/)).toBeInTheDocument();
    fireEvent.click(within(row).getByRole("button", { name: "Copy codex login" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith("codex login"));
    fireEvent.click(within(row).getByRole("button", { name: "Use" }));
    expect(onSelect).toHaveBeenCalledWith("codex");
    expect(within(screen.getByTestId("harness-claude")).getByText("In use")).toBeInTheDocument();
  });
});

describe("harness settings", () => {
  it("shows the program and its arguments read-only and saves only the model and enabled state", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    setTransport(transport([]));
    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <HarnessPanel
          harnesses={[harness("claude", { path: "/opt/claude", extra_args: ["--keep-me"] })]}
          selected="claude"
          onSelect={() => {}}
          onClose={() => {}}
        />
      </QueryClientProvider>,
    );
    const row = screen.getByTestId("harness-claude");
    fireEvent.click(within(row).getByRole("button", { name: "CLAUDE Settings" }));

    expect(within(row).getByLabelText("Binary Executable Path")).toHaveTextContent("/opt/claude");
    expect(within(row).getByLabelText("Extra Arguments")).toHaveTextContent("--keep-me");
    expect(within(row).getAllByRole("textbox")).toHaveLength(1);
    const command = "vth chat harnesses set claude --path PATH --arg FLAG";
    fireEvent.click(within(row).getByRole("button", { name: `Copy ${command}` }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(command));

    fireEvent.change(within(row).getByLabelText("Default Model"), { target: { value: "m2" } });
    fireEvent.click(within(row).getByLabelText("Enable this harness"));
    fireEvent.click(within(row).getByRole("button", { name: "Save Settings" }));
    await waitFor(() => expect(runs).toContainEqual(["chat", "harnesses", "set", "claude", "--model", "m2", "--disable"]));
    const sets = runs.filter((argv) => argv[2] === "set");
    expect(sets.map((argv) => argv.includes("--path") || argv.includes("--arg"))).toEqual([false]);
  });
});

describe("on a tablet and a phone", () => {
  it("lists the chats beside the open one on a tablet, and has no pickers or Attach", async () => {
    messages = { s_1: STORED };
    setTransport(transport([harness("claude")], [CHAT, OLDER]));
    renderChat("/chat?session=s_1", TABLET);
    expect(await screen.findByText("Equity is up 0.4 %.")).toBeInTheDocument();
    expect(screen.getAllByText("Morning check").length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: "Attach" })).toBeNull();
    expect(screen.queryByLabelText("Harness and model")).toBeNull();
  });

  it("shows the list first on a phone and opens a chat from it", async () => {
    setTransport(transport([harness("claude")], [CHAT, OLDER]));
    renderChat("/chat", PHONE);
    const row = await screen.findByText("Older chat");
    fireEvent.click(row);
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/chat?session="));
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

  it("opens the session of /chat?session=<id> and shows the line 'Run of <schedule>'", async () => {
    setTransport(transport([harness("claude")], [scheduled, plain]));
    renderChat("/chat?session=s_5d6e7f80");

    expect(await screen.findByText("Run of Morning report, 2026-11-23 02:00 UTC")).toBeInTheDocument();
    expect(runs).toContainEqual(["chat", "sessions", "show", "s_5d6e7f80"]);
    fireEvent.click(screen.getByRole("button", { name: /Open schedule/ }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/bots/schedules?schedule=analyst/morning-report"));
  });

  it("shows no such line on a session no schedule opened", async () => {
    setTransport(transport([harness("claude")], [scheduled, plain]));
    renderChat("/chat?session=s_00000001");

    await waitFor(() => expect(runs).toContainEqual(["chat", "sessions", "show", "s_00000001"]));
    await message();
    expect(screen.queryByText(/^Run of /)).toBeNull();
    expect(screen.queryByRole("button", { name: /Open schedule/ })).toBeNull();
  });
});
