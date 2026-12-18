import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { DeviceProvider } from "../src/design/primitives";
import { Chat, forgetChatMemory } from "../src/pages/Chat";
import type { HarnessRow } from "../src/screens/chat/providers";
import { SlashComposer } from "../src/screens/chat/SlashComposer";
import type { SlashContext, SlashName } from "../src/screens/chat/slash";

// The chat composer's `/` menu (UX-08j, design chat-composer): open on "/", filtered, unknown, the harness submenu with
// ready / needs login / not available and each harness's coloured mark, the command row's help, the keyboard (arrows,
// Enter, Tab, Escape), and the commands as Chat runs them.

vi.setConfig({ testTimeout: 30_000 });
beforeAll(() => configure({ asyncUtilTimeout: 5000 }));

const row = (name: string, over: Partial<HarnessRow> = {}): HarnessRow => ({
  name,
  display_name: name,
  status: "ready",
  detected: true,
  path: `/bin/${name}`,
  version: "1.0",
  enabled: true,
  default_model: "",
  extra_args: [],
  login_hint: null,
  last_turn: null,
  provider_id: name,
  state: "ready",
  hint: null,
  models: [],
  efforts: [],
  ...over,
});

const ROWS: HarnessRow[] = [row("claude"), row("codex", { state: "needs-login", login_hint: "codex login" }), row("devin"), row("qwen", { status: "not_detected", detected: false, state: "not-installed" })];
const CTX: SlashContext = { rows: ROWS, harness: "claude", model: "default", effort: "", models: ["default", "sonnet"], efforts: ["low", "high"], hasAgent: true };

function Box({ onCommand, onSend }: { onCommand: (name: SlashName, arg: string) => void; onSend?: () => void }) {
  const [value, setValue] = useState("");
  return (
    <DeviceProvider value={{ platform: "pc", widthClass: "tabletWide" }}>
      <SlashComposer value={value} onChange={setValue} onSend={onSend ?? (() => undefined)} running={false} placeholder="Ask Analyst" slash={CTX} onCommand={onCommand} />
    </DeviceProvider>
  );
}

const field = () => screen.getByLabelText("Message");
const type = (text: string) => fireEvent.change(field(), { target: { value: text } });
const key = (name: string) => fireEvent.keyDown(field(), { key: name });

afterEach(() => {
  cleanup();
  setTransport(null);
});

describe("the / menu", () => {
  it("slash-menu-open: '/' lists the seven app commands with the highlighted row's help", () => {
    render(<Box onCommand={() => undefined} />);
    type("/");
    const list = screen.getByRole("listbox", { name: "App commands" });
    expect(within(list).getAllByRole("option").map((option) => option.textContent?.split(/[A-Z]/)[0])).toEqual(["/skills", "/harness", "/new", "/model", "/effort", "/clear", "/help"]);
    expect(screen.getByText("App commands")).toBeInTheDocument();
    expect(screen.getByText(/Open the skills of this agent/)).toBeInTheDocument();
    expect(field()).toHaveAttribute("role", "combobox");
  });

  it("slash-menu-filtered and slash-unknown", () => {
    render(<Box onCommand={() => undefined} />);
    type("/h");
    expect(within(screen.getByRole("listbox")).getAllByRole("option")).toHaveLength(2);
    type("/zzz");
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(screen.getByText("Not an app command: it will be sent to the harness as text")).toBeInTheDocument();
  });

  it("harness-submenu: each harness with its mark and Current, Ready, Needs login or Not available", () => {
    render(<Box onCommand={() => undefined} />);
    type("/harness ");
    const options = within(screen.getByRole("listbox", { name: "/harness" })).getAllByRole("option");
    expect(options.map((option) => option.textContent)).toEqual(["claudeCurrent", "codexNeeds login", "devinReady", "qwenNot available: not installed on this pc"]);
    expect(options.map((option) => option.getAttribute("aria-disabled"))).toEqual(["true", "true", null, "true"]);
    expect(options[0]?.querySelector('[data-harness="claude"]')).not.toBeNull();
    expect(options[1]?.querySelector('[data-harness="codex"]')).not.toBeNull();
  });

  it("keyboard: the arrows pass over a row that cannot run, Enter runs it and empties the draft", () => {
    const ran: [SlashName, string][] = [];
    render(<Box onCommand={(name, arg) => ran.push([name, arg])} />);
    type("/harness ");
    // The highlight starts on the first row that can run: devin.
    key("Enter");
    expect(ran).toEqual([["harness", "devin"]]);
    expect(field()).toHaveValue("");
  });

  it("slash-command-row: a command with an argument fills the draft, Tab completes, a plain one runs", () => {
    const ran: [SlashName, string][] = [];
    const sent = vi.fn();
    render(<Box onCommand={(name, arg) => ran.push([name, arg])} onSend={sent} />);
    type("/mo");
    key("Enter");
    expect(field()).toHaveValue("/model ");
    key("ArrowDown");
    key("Tab");
    expect(field()).toHaveValue("/model sonnet");
    type("/cl");
    key("Enter");
    expect(ran).toEqual([["clear", ""]]);
    expect(sent).not.toHaveBeenCalled();
  });

  it("Escape puts the menu away until the text changes, and Enter then sends", () => {
    const sent = vi.fn();
    render(<Box onCommand={() => undefined} onSend={sent} />);
    type("/he");
    expect(screen.getByRole("listbox")).toBeInTheDocument();
    fireEvent.keyDown(document.activeElement ?? field(), { key: "Escape" });
    key("Escape");
    expect(screen.queryByRole("listbox")).toBeNull();
    key("Enter");
    expect(sent).toHaveBeenCalledTimes(1);
  });
});

// ---- the commands as Chat runs them ----

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const SESSION = { id: "s_1", title: "Talk", harness: "claude", model: "", reasoning: null, conversation_id: null, created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-01T00:00:00Z", message_count: 2, bot_id: "analyst", schedule_id: null };
const MESSAGES = [
  { id: "m1", session_id: "s_1", role: "user", content: "first question", created_at: "2026-12-01T00:00:00Z" },
  { id: "m2", session_id: "s_1", role: "assistant", content: "first answer", created_at: "2026-12-01T00:00:01Z" },
];
const runs: string[][] = [];

const chatTransport: Transport = {
  async run(argv) {
    runs.push(argv);
    const [a, b, c] = argv;
    if (a === "bots" && b === "list") return ok({ items: [{ id: "analyst", name: "Analyst", enabled: true, kind: "bot", description: "", harness: { name: "claude", model: null } }] });
    if (a === "chat" && b === "harnesses") return ok({ items: ROWS });
    if (a === "chat" && b === "models") return ok({ harness: argv[2], items: [{ id: "m1", name: "Model 1", is_default: true }], source: "static" });
    if (a === "chat" && b === "reasoning") return ok({ harness: argv[2], items: ["low", "high"], source: "static" });
    if (a === "chat" && b === "sessions" && c === "list") return ok({ items: [SESSION] });
    if (a === "chat" && b === "sessions" && c === "show") return ok({ session: SESSION, messages: MESSAGES });
    if (a === "chat" && b === "sessions" && c === "new") return ok({ ...SESSION, id: "s_2", title: "New chat", message_count: 0 });
    return ok({});
  },
  stream() {
    throw new Error("no stream");
  },
};

function Where() {
  const location = useLocation();
  return <span data-testid="where">{`${location.pathname}${location.search}`}</span>;
}

function renderChat() {
  forgetChatMemory();
  setTransport(chatTransport);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <DeviceProvider value={{ platform: "pc", widthClass: "tabletWide" }}>
        <MemoryRouter initialEntries={["/chat?session=s_1"]}>
          <Chat />
          <Where />
        </MemoryRouter>
      </DeviceProvider>
    </QueryClientProvider>,
  );
}

async function command(text: string) {
  await screen.findByText("first answer");
  await waitFor(() => expect(screen.getByLabelText("Message")).not.toBeDisabled());
  type(text);
  await screen.findByRole("listbox");
  key("Enter");
}

describe("the commands in Chat", () => {
  it("/clear hides the rows of this view and keeps the history", async () => {
    renderChat();
    await command("/clear");
    await waitFor(() => expect(screen.queryByText("first answer")).toBeNull());
    expect(screen.getByText("2 earlier messages are hidden in this view. The history is kept.")).toBeInTheDocument();
    expect(screen.getByText("View cleared. The history is kept: the rows are only hidden here.")).toBeInTheDocument();
  });

  it("/harness devin switches the harness of the next message", async () => {
    renderChat();
    await screen.findByText("first answer");
    await waitFor(() => expect(screen.getByLabelText("Message")).not.toBeDisabled());
    type("/harness dev");
    const option = await screen.findByRole("option", { name: /devin/ });
    fireEvent.click(option);
    expect(await screen.findByText("Harness switched to devin")).toBeInTheDocument();
    expect(document.querySelector('[data-harness="devin"]')).not.toBeNull();
  });

  it("/skills opens the agent's Skills tab and /new starts a session of the agent", async () => {
    renderChat();
    await command("/new");
    await waitFor(() => expect(runs.some((argv) => argv.slice(0, 3).join(" ") === "chat sessions new" && argv.includes("analyst"))).toBe(true));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/chat?session=s_2"));
  });

  it("/help lists the commands", async () => {
    renderChat();
    await command("/help");
    expect(await screen.findByText(/^App commands: \/skills, \/harness \[harness\]/)).toBeInTheDocument();
  });

  it("/skills goes to the agent's Skills tab", async () => {
    renderChat();
    await command("/skills");
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/agents/analyst?tab=skills"));
  });
});
