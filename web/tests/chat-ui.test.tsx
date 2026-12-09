import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { HarnessInfo } from "../src/api/commands";
import { type CliEvent, type Envelope, setTransport, type Transport } from "../src/api/transport";
import { Composer } from "../src/components/chat/Composer";
import { HARNESS_KEY, pickHarness } from "../src/components/chat/harness";
import { HarnessPanel } from "../src/components/chat/HarnessPanel";
import { MessageBody } from "../src/components/chat/Transcript";
import { parseMarkdownBlocks } from "../src/lib/markdown";
import { Chat } from "../src/pages/Chat";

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

function transport(harnesses: HarnessInfo[], sessions: unknown[] = []): Transport {
  return {
    async run(argv) {
      runs.push(argv);
      const [a, b, c] = argv;
      if (a === "bots" && b === "list") return { ok: true, schema: "vt.bots.list.v1", data: { items: [] } };
      if (a === "chat" && b === "harnesses") return { ok: true, schema: "vt.chat.harnesses.v1", data: { items: harnesses } };
      if (a === "chat" && b === "models") {
        return { ok: true, schema: "vt.chat.models.v1", data: { harness: argv[2], items: [{ id: "m1", name: "Model 1", is_default: true }], source: "static" } };
      }
      if (a === "chat" && b === "reasoning") return { ok: true, schema: "vt.chat.reasoning.v1", data: { harness: argv[2], items: [], source: "static" } };
      if (a === "chat" && b === "sessions" && c === "list") return { ok: true, schema: "vt.chat.sessions.list.v1", data: { items: sessions } };
      if (a === "chat" && b === "sessions" && c === "show") {
        const found = sessions.find((one) => (one as { id: string }).id === argv[3]);
        return { ok: true, schema: "vt.chat.sessions.show.v1", data: { session: found, messages: [] } };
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

function renderChat(at = "/chat") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 0 } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[at]}>
        <Chat />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

async function typeAndSend(text: string) {
  const box = await screen.findByRole("textbox", { name: "Prompt" });
  fireEvent.change(box, { target: { value: text } });
  await waitFor(() => expect(screen.getByRole("button", { name: /send/i })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: /send/i }));
}

beforeEach(() => {
  localStorage.clear();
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

  it("sends with the stored harness and stores the one used", async () => {
    localStorage.setItem(HARNESS_KEY, "codex");
    setTransport(transport(list));
    renderChat();
    await waitFor(() => expect((screen.getByRole("combobox", { name: "Harness" }) as HTMLSelectElement).value).toBe("codex"));
    const options = within(screen.getByRole("combobox", { name: "Harness" })).getAllByRole("option") as HTMLOptionElement[];
    expect(options.find((o) => o.value === "agy")?.disabled).toBe(true);
    expect(options.find((o) => o.value === "agy")?.textContent).toContain("Not found on this PC");

    fireEvent.change(screen.getByRole("combobox", { name: "Harness" }), { target: { value: "claude" } });
    await typeAndSend("hello");
    await waitFor(() => expect(streams).toHaveLength(1));
    expect(streams[0]!.argv).toEqual(["chat", "send", "--new", "--bot", "father", "--harness", "claude", "--model", "m1", "--", "new", "hello"]);
    expect(localStorage.getItem(HARNESS_KEY)).toBe("claude");
  });

  it("with no ready harness, Send is closed and the composer links to the harness panel", async () => {
    setTransport(transport([harness("agy", { status: "not_detected", login_hint: null })]));
    renderChat();
    expect(await screen.findByText("No harness is ready.")).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "Prompt" }), { target: { value: "hi" } });
    expect(screen.getByRole("button", { name: /send/i })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Open harnesses" }));
    const panel = screen.getByRole("dialog");
    expect(within(panel).getByText("Not found on this PC")).toBeInTheDocument();
    expect(within(panel).getByText("Sign-in: see the CLI's own guide.")).toBeInTheDocument();
  });

  it("a failed last turn shows a notice and Send stays open", async () => {
    const failed = { ok: false, at: "2026-11-30T09:15:00Z", code: "CONFIG_ERROR", message: "Harness 'claude' exited with code 1" };
    setTransport(transport([harness("claude", { last_turn: failed })]));
    renderChat();
    expect(await screen.findByText(/The last turn with CLAUDE failed .*Harness 'claude' exited with code 1/)).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "Prompt" }), { target: { value: "hi" } });
    await waitFor(() => expect(screen.getByRole("button", { name: /send/i })).toBeEnabled());
  });
});

describe("turn states", () => {
  it("Sending, Working for, then Worked for", async () => {
    setTransport(transport([harness("claude")]));
    renderChat();
    await typeAndSend("hello");
    await waitFor(() => expect(streams).toHaveLength(1));
    expect(screen.getByTestId("turn-row")).toHaveAttribute("data-phase", "sending");
    expect(screen.getByText("Sending…")).toBeInTheDocument();
    // The text stays in the transcript while the turn runs.
    expect(screen.getByText("hello")).toBeInTheDocument();

    act(() => streams[0]!.emit({ event: "delta", text: "partial " }));
    expect(screen.getByTestId("turn-row")).toHaveAttribute("data-phase", "streaming");
    expect(screen.getByText(/Working for \d+s/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /stop/i })).toBeInTheDocument();

    await act(async () => streams[0]!.finish({ ok: true, schema: "vt.chat.send.v1", data: { session: { id: "s_1" } } }));
    await waitFor(() => expect(screen.getByTestId("turn-row")).toHaveAttribute("data-phase", "done"));
    expect(screen.getByText(/Worked for \d+s/)).toBeInTheDocument();
  });

  it("not_sent shows the reason, and Retry sends the same text again", async () => {
    const alert = vi.spyOn(window, "alert").mockImplementation(() => {});
    setTransport(transport([harness("claude")]));
    renderChat();
    await typeAndSend("-- odd text");
    await waitFor(() => expect(streams).toHaveLength(1));
    await act(async () =>
      streams[0]!.finish({ ok: false, schema: "vt.error.v1", error: { code: "CONFIG_ERROR", message: "Harness 'claude' exited with code 1" } }),
    );
    expect(await screen.findByText("· Not sent: Harness 'claude' exited with code 1")).toBeInTheDocument();
    expect(screen.getByTestId("turn-row")).toHaveAttribute("data-phase", "not_sent");
    expect(alert).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: /retry/i }));
    await waitFor(() => expect(streams).toHaveLength(2));
    expect(streams[1]!.argv.slice(-3)).toEqual(["--", "new", "-- odd text"]);
    await act(async () => streams[1]!.finish({ ok: true, schema: "vt.chat.send.v1", data: {} }));
    await waitFor(() => expect(screen.getByTestId("turn-row")).toHaveAttribute("data-phase", "done"));
  });

  it("Stop cancels the stream and keeps the partial text", async () => {
    setTransport(transport([harness("claude")]));
    renderChat();
    await typeAndSend("long one");
    await waitFor(() => expect(streams).toHaveLength(1));
    act(() => streams[0]!.emit({ event: "delta", text: "half an answer" }));
    fireEvent.click(screen.getByRole("button", { name: /stop/i }));
    expect(streams[0]!.cancelled).toBe(true);
    await waitFor(() => expect(screen.getByTestId("turn-row")).toHaveAttribute("data-phase", "stopped"));
    expect(screen.getByText("· Stopped")).toBeInTheDocument();
    expect(screen.getByText("half an answer")).toBeInTheDocument();
    expect(screen.queryByText(/Not sent/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /send/i })).toBeInTheDocument();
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

describe("narrow layout", () => {
  it("below md the session list is a drawer opened from the header", async () => {
    const session = { id: "s_9", harness: "claude", model: "m1", conversation_id: null, title: "Drawer chat", created_at: "2026-11-30T00:00:00Z", updated_at: "2026-11-30T00:00:00Z", message_count: 2, bot_id: null, schedule_id: null };
    setTransport(transport([harness("claude")], [session]));
    renderChat();
    await screen.findByText("Drawer chat");
    const rail = screen.getByTestId("chat-sessions-rail");
    expect(rail).toHaveClass("hidden", "md:flex");
    const open = screen.getByRole("button", { name: "Sessions" });
    expect(open).toHaveClass("md:hidden");

    fireEvent.click(open);
    const drawer = screen.getByRole("dialog", { name: "Sessions" });
    expect(drawer).toHaveClass("md:hidden");
    fireEvent.click(within(drawer).getByText("Drawer chat"));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Sessions" })).not.toBeInTheDocument());
    await waitFor(() => expect(runs).toContainEqual(["chat", "sessions", "show", "s_9"]));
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

    const line = await screen.findByTestId("scheduled-line");
    await waitFor(() => expect(line).toHaveTextContent("Run of Morning report, 2026-11-23 02:00 UTC"));
    expect(within(line).getByRole("link")).toHaveAttribute("href", "/bots/schedules?schedule=analyst/morning-report");
    expect(runs).toContainEqual(["chat", "sessions", "show", "s_5d6e7f80"]);
  });

  it("shows no such line on a session no schedule opened", async () => {
    setTransport(transport([harness("claude")], [scheduled, plain]));
    renderChat("/chat?session=s_00000001");

    await waitFor(() => expect(runs).toContainEqual(["chat", "sessions", "show", "s_00000001"]));
    await screen.findByRole("textbox", { name: "Prompt" });
    expect(screen.queryByTestId("scheduled-line")).not.toBeInTheDocument();
  });
});
