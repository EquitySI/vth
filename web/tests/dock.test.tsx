import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { DockContextRecord, DockSession } from "../src/api/dock-types";
import { setTransport, type CliEvent, type Envelope, type Transport } from "../src/api/transport";
import { Layout } from "../src/components/Layout";
import { contextUrlOf } from "../src/components/dock/usePageContext";
import { DOCK_KEY, readDockState, useDockState } from "../src/components/dock/useDockState";
import { openOptions, selectControl } from "../src/design/primitives/testing";
import { I18nProvider } from "../src/lib/i18n";
import { FIXTURE_BOTS_LIST } from "./fixtures/bots";
import { effortLevels, modelChip, openModels, pickEngine, switchHarness } from "./chat-pickers";

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const NOW = "2026-12-01T10:00:00Z";
const session = (id: string, patch: Partial<DockSession> = {}): DockSession => ({
  id,
  harness: "claude",
  model: "m1",
  reasoning: null,
  conversation_id: "conv-1",
  title: id,
  created_at: NOW,
  updated_at: NOW,
  message_count: 0,
  bot_id: "father",
  schedule_id: null,
  home: false,
  home_until: null,
  ...patch,
});
const HARNESSES = ["claude", "codex"].map((name) => ({
  name,
  display_name: name === "claude" ? "Claude" : "Codex",
  status: "ready",
  detected: true,
  path: `/bin/${name}`,
  version: "1",
  enabled: true,
  default_model: "m1",
  extra_args: [],
}));

let sessions: DockSession[] = [];
let runs: string[][] = [];
let streams: string[][] = [];
let streamEvents: CliEvent[] = [];
let messages: Record<string, unknown[]> = {};
/** The harnesses are listed as not signed in. */
let notReady = false;
/** What the stream ends with: null is a result with the message the harness wrote. */
let streamEnd: Envelope | null = null;
/** The stream waits for `release` before it ends. */
let hold = false;
let release: (() => void) | null = null;
/** The levels `chat reasoning` lists, by harness; a harness with none lists none. */
let levels: Record<string, string[]> = {};

function fakeTransport(): Transport {
  return {
    async run(argv) {
      runs.push(argv);
      const [a, b, c] = argv;
      const bot = argv[argv.indexOf("--bot") + 1];
      if (a === "version") return ok({ version: "0", engine: "x", python: "3" });
      if (a === "bots" && b === "list") return ok(FIXTURE_BOTS_LIST);
      if (a === "remote" && b === "status") return ok({ running: true, server: { name: "workstation" }, devices: { active: 0 }, pending_codes: 0 });
      if (a === "chat" && b === "harnesses") {
        return ok({ items: notReady ? HARNESSES.map((h) => ({ ...h, status: "detected", login_hint: `${h.name} login` })) : HARNESSES });
      }
      if (a === "chat" && b === "models") return ok({ harness: c, items: [{ id: "m1", name: "M1", is_default: true }], source: "static" });
      if (a === "chat" && b === "reasoning") return ok({ harness: c, items: levels[String(c)] ?? [], source: "static" });
      if (a === "chat" && b === "sessions" && c === "home") {
        const home = sessions.find((s) => s.bot_id === bot && s.home);
        if (home) return ok({ session: home, created: false });
        const made = session(`home-${bot}`, { bot_id: bot, home: true, title: "Home" });
        sessions.push(made);
        return ok({ session: made, created: true });
      }
      if (a === "chat" && b === "sessions" && c === "renew") {
        const old = sessions.find((s) => s.bot_id === bot && s.home)!;
        old.home = false;
        old.home_until = NOW;
        old.title = "Home until 2026-12-01 10:00 UTC";
        const made = session(`home2-${bot}`, { bot_id: bot, home: true, title: "Home" });
        sessions.push(made);
        return ok({ home: made, previous: old });
      }
      if (a === "chat" && b === "sessions" && c === "new") {
        const made = session("made-1", { bot_id: bot });
        sessions.push(made);
        return ok(made);
      }
      if (a === "chat" && b === "sessions" && c === "harness") {
        const target = sessions.find((s) => s.id === argv[3])!;
        const next = argv[argv.indexOf("--harness") + 1]!;
        const reset = next !== target.harness;
        target.harness = next;
        return ok({ session: target, conversation_reset: reset });
      }
      if (a === "chat" && b === "sessions" && c === "list") {
        const only = argv.includes("--bot") ? bot : null;
        return ok({ items: sessions.filter((s) => only === null || s.bot_id === only) });
      }
      if (a === "chat" && b === "sessions" && c === "show") {
        const found = sessions.find((s) => s.id === argv[3]);
        return found ? ok({ session: found, messages: messages[found.id] ?? [] }) : { ok: false, schema: "vt.error.v1", error: { code: "CONFIG_ERROR", message: "not found" } };
      }
      return { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
    },
    stream(argv, onEvent) {
      streams.push(argv);
      const done = (async () => {
        await Promise.resolve();
        for (const ev of streamEvents) onEvent(ev);
        if (hold) {
          await new Promise<void>((resolve) => {
            release = resolve;
          });
        }
        const text = streamEvents.map((ev) => (ev.event === "delta" ? String(ev.text) : "")).join("") || "ok";
        const message = { id: `m_reply_${streams.length}`, session_id: "home-father", role: "assistant", content: text, created_at: NOW };
        return streamEnd ?? ok({ session: {}, message, usage: null });
      })();
      return { cancel() {}, done };
    },
  };
}

function Where() {
  const location = useLocation();
  return <span data-testid="where">{`${location.pathname}${location.search}`}</span>;
}

function renderApp(initial: string) {
  const router = createMemoryRouter(
    [{
      element: <Layout />,
      children: ["/research/alphas/:name", "/research/runs/:id", "/setup", "/chat", "/"].map((path) => ({ path, element: <div>page {path}<Where /></div> })),
    }],
    { initialEntries: [initial] },
  );
  return render(
    <I18nProvider>
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    </I18nProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
  // The dock starts closed (SH-19); these tests open it the way the top bar's toggle leaves it.
  localStorage.setItem(DOCK_KEY, JSON.stringify({ open: true, width: 560, bot: "father", sessionByBot: {}, sendContext: true }));
  sessions = [];
  runs = [];
  streams = [];
  streamEvents = [];
  messages = {};
  notReady = false;
  streamEnd = null;
  hold = false;
  release = null;
  levels = {};
  setTransport(fakeTransport());
});
afterEach(() => {
  vi.restoreAllMocks();
  setTransport(null);
});

const dock = () => screen.findByTestId("bot-dock");
const prompt = () => screen.getByRole("textbox", { name: "Message" });
const type = (text: string) => fireEvent.change(prompt(), { target: { value: text } });
const sendClick = () => fireEvent.click(screen.getByRole("button", { name: "Send" }));
const sendArgv = () => streams.at(-1) ?? [];
/** The dock is ready to send: Home is open and the composer takes text. */
const ready = async () => {
  await dock();
  await waitFor(() => expect(selectControl("Session")).toHaveTextContent("Home"));
  await waitFor(() => expect(prompt()).toBeEnabled());
};

/** The switch of the composer that sends the open page: its title names the page. */
const pageSwitch = () => screen.getByRole("switch", { name: "Page context" });

describe("Bot Dock on every page", () => {
  it("shows on an alpha page and a run page, and not on /setup", async () => {
    const view = renderApp("/research/alphas/x");
    expect(await dock()).toBeInTheDocument();
    view.unmount();
    renderApp("/research/runs/y");
    expect(await dock()).toBeInTheDocument();
    await waitFor(() => expect(pageSwitch()).toHaveAttribute("title", "Page context: /research/runs/y"));
  });

  it("is hidden on /setup", async () => {
    renderApp("/setup");
    await screen.findByText("page /setup");
    expect(screen.queryByTestId("bot-dock")).toBeNull();
    expect(screen.queryByTestId("dock-nav-bots")).toBeNull();
  });

  it("opens on the Home of the chief, created by the dock", async () => {
    renderApp("/research/alphas/x");
    await dock();
    await waitFor(() => expect(runs).toContainEqual(["chat", "sessions", "home", "--bot", "father"]));
    await waitFor(() => expect(selectControl("Session")).toHaveTextContent("Home"));
  });

  it("never opens by itself: a closed dock is the top bar's toggle, and a click opens it", async () => {
    localStorage.setItem(DOCK_KEY, JSON.stringify({ open: false, width: 380, bot: "father", sessionByBot: {}, sendContext: true }));
    renderApp("/research/alphas/x");
    await screen.findByText("page /research/alphas/:name");
    expect(screen.queryByTestId("bot-dock")).toBeNull();
    expect(runs.some((argv) => argv[0] === "chat" && ["home", "show"].includes(argv[2] ?? ""))).toBe(false);
    expect(screen.queryByRole("button", { name: "Open Bot Dock" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Agent Dock" }));
    expect(await dock()).toBeInTheDocument();
    await waitFor(() => expect(runs).toContainEqual(["chat", "sessions", "home", "--bot", "father"]));
  });

  it("reads the first time with the loading part of the messages, and a read again keeps the data and says Updating", async () => {
    let release: () => void = () => undefined;
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    const inner = fakeTransport();
    setTransport({
      ...inner,
      async run(argv, stdin) {
        if (argv[0] === "chat" && argv[1] === "sessions" && argv[2] === "show") {
          await held;
        }
        return inner.run(argv, stdin);
      },
    });
    renderApp("/research/alphas/x");
    await dock();
    expect(await screen.findByLabelText("Loading messages")).toBeInTheDocument();
    release();
    await waitFor(() => expect(screen.queryByLabelText("Loading messages")).toBeNull());
    await waitFor(() => expect(prompt()).toBeEnabled());
    // A second read: a turn that ends reads the session again, with its messages on the page.
    let again: () => void = () => undefined;
    const second = new Promise<void>((resolve) => {
      again = resolve;
    });
    setTransport({
      ...inner,
      async run(argv, stdin) {
        if (argv[0] === "chat" && argv[1] === "sessions" && argv[2] === "show") {
          await second;
        }
        return inner.run(argv, stdin);
      },
    });
    type("hello");
    sendClick();
    await waitFor(() => expect(streams).toHaveLength(1));
    expect(await screen.findByText("Updating", {}, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.queryByLabelText("Loading messages")).toBeNull();
    again();
    await waitFor(() => expect(screen.queryByText("Updating")).toBeNull());
  });

  it("sends the page as context, and nothing once the switch is off", async () => {
    renderApp("/research/alphas/x?run=r");
    await ready();
    type("Why is Sharpe negative?");
    sendClick();
    await waitFor(() => expect(streams).toHaveLength(1));
    expect(sendArgv()).toEqual(["chat", "send", "--context-url", "/research/alphas/x?run=r", "--", "home-father", "Why is Sharpe negative?"]);

    await waitFor(() => expect(screen.getByRole("button", { name: "Send" })).toBeDisabled());
    expect(pageSwitch()).toHaveAttribute("aria-checked", "true");
    expect(screen.getByText("The open page is sent in the background, not shown here.")).toBeInTheDocument();
    fireEvent.click(pageSwitch());
    expect(JSON.parse(localStorage.getItem(DOCK_KEY) ?? "{}").sendContext).toBe(false);
    type("again");
    await waitFor(() => expect(screen.getByRole("button", { name: "Send" })).toBeEnabled());
    sendClick();
    await waitFor(() => expect(streams).toHaveLength(2));
    expect(sendArgv()).toEqual(["chat", "send", "--", "home-father", "again"]);
  });

  it("shows the address of the main view as its context line, without the account key", async () => {
    renderApp("/research/alphas/x?run=r&account=binance%3Amain");
    await ready();
    expect(pageSwitch()).toHaveAttribute("title", "Page context: /research/alphas/x?run=r");
    expect((await dock()).textContent).not.toContain("binance");
    type("hi");
    sendClick();
    await waitFor(() => expect(streams).toHaveLength(1));
    expect(sendArgv()).toEqual(["chat", "send", "--context-url", "/research/alphas/x?run=r", "--", "home-father", "hi"]);
  });

  it("names the server and the harness under the composer", async () => {
    renderApp("/research/alphas/x");
    await ready();
    expect(await screen.findByText(/workstation/)).toHaveTextContent("claude");
  });

  it("lists Home first, then the other sessions, then History", async () => {
    sessions = [
      session("old-home", { home_until: "2026-11-30T10:00:00Z", title: "Home until 2026-11-30 10:00 UTC", updated_at: "2026-11-30T10:00:00Z" }),
      session("older", { title: "Older chat", updated_at: "2026-11-29T10:00:00Z" }),
      session("newer", { title: "Newer chat", updated_at: "2026-12-01T09:00:00Z" }),
    ];
    renderApp("/");
    await ready();
    const options = openOptions("Session");
    expect(options.map((option) => option.getAttribute("data-value"))).toEqual(["home-father", "newer", "older", "old-home"]);
    expect(options.map((option) => option.textContent)).toEqual(expect.arrayContaining([expect.stringContaining("Home until 2026-11-30 10:00 UTC")]));
    expect(screen.getByText("History")).toBeInTheDocument();
  });

  it("has no Renew Home: the agent's page renews it", async () => {
    renderApp("/");
    await ready();
    expect(screen.queryByRole("button", { name: "Renew Home" })).toBeNull();
  });

  it("takes text while the first read runs, and Send waits for it", async () => {
    let open: () => void = () => undefined;
    const held = new Promise<void>((resolve) => {
      open = resolve;
    });
    const inner = fakeTransport();
    setTransport({
      ...inner,
      async run(argv, stdin) {
        if (argv[0] === "chat" && argv[1] === "sessions" && argv[2] === "home") {
          await held;
        }
        return inner.run(argv, stdin);
      },
    });
    renderApp("/");
    await dock();
    const field = prompt();
    expect(field).toBeEnabled();
    type("typed early");
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    open();
    await waitFor(() => expect(screen.getByRole("button", { name: "Send" })).toBeEnabled());
    // The same field, with its text and its focus.
    expect(prompt() === field).toBe(true);
    expect(field).toHaveValue("typed early");
  });

  it("an empty session is ready to chat", async () => {
    renderApp("/");
    await ready();
    expect(await screen.findByText(/^Ready to chat with /)).toBeInTheDocument();
  });

  it("starts a session with New session and opens it", async () => {
    renderApp("/");
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "New session" }));
    await waitFor(() => expect(runs).toContainEqual(["chat", "sessions", "new", "--bot", "father"]));
    await waitFor(() => expect(JSON.parse(localStorage.getItem(DOCK_KEY) ?? "{}").sessionByBot).toEqual({ father: "made-1" }));
  });

  it("sends with the harness and model picked under the composer", async () => {
    renderApp("/");
    await ready();
    pickEngine("codex", "M1");
    type("hello");
    sendClick();
    await waitFor(() => expect(streams).toHaveLength(1));
    expect(sendArgv()).toEqual(["chat", "send", "--harness", "codex", "--model", "m1", "--context-url", "/", "--", "home-father", "hello"]);
  });

  it("has the model popover of Chat: the levels of the harness, sent with every turn, forgotten with the harness", async () => {
    levels = { claude: ["low", "high"], codex: ["minimal"] };
    renderApp("/");
    await ready();
    await within(openModels()).findByRole("radio", { name: "High" });
    expect(effortLevels()).toEqual(["Default", "Low", "High"]);
    fireEvent.click(within(openModels()).getByRole("radio", { name: "High" }));
    type("hello");
    sendClick();
    await waitFor(() => expect(streams).toHaveLength(1));
    expect(sendArgv()).toEqual(["chat", "send", "--reasoning", "high", "--context-url", "/", "--", "home-father", "hello"]);
    await waitFor(() => expect(screen.getByRole("button", { name: "Send" })).toBeDisabled());
    await waitFor(() => expect(prompt()).toBeEnabled());
    type("again");
    sendClick();
    await waitFor(() => expect(streams).toHaveLength(2));
    expect(sendArgv()).toEqual(["chat", "send", "--reasoning", "high", "--context-url", "/", "--", "home-father", "again"]);
    await waitFor(() => expect(prompt()).toBeEnabled());

    pickEngine("codex", "M1");
    await within(openModels()).findByRole("radio", { name: "Minimal" });
    expect(effortLevels()).toEqual(["Default", "Minimal"]);
    expect(modelChip()).toHaveTextContent(/^M1$/);
    type("other");
    sendClick();
    await waitFor(() => expect(streams).toHaveLength(3));
    expect(sendArgv()).toEqual(["chat", "send", "--harness", "codex", "--model", "m1", "--context-url", "/", "--", "home-father", "other"]);
  });

  it("has no levels for a harness with no levels", async () => {
    renderApp("/");
    await ready();
    await waitFor(() => expect(runs.some((argv) => argv[1] === "reasoning")).toBe(true));
    expect(effortLevels()).toEqual([]);
  });

  it("the row of a switched harness says that it does not see the earlier messages, and makes it the default", async () => {
    messages = {
      "home-father": [
        { id: "m_1", session_id: "home-father", role: "user", content: "an earlier question", created_at: NOW, harness: "claude" },
        { id: "m_2", session_id: "home-father", role: "assistant", content: "an earlier answer", created_at: NOW, harness: "claude" },
      ],
    };
    sessions = [session("home-father", { home: true, title: "Home", message_count: 2 })];
    renderApp("/");
    await ready();
    await screen.findByText("an earlier answer");
    switchHarness("codex");
    expect(await screen.findByText(/^Harness switched to codex\. It does not see the earlier messages of this chat\.$/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Use as the agent's default" }));
    await waitFor(() => expect(runs).toContainEqual(["bots", "edit", "--harness", "codex", "--clear-model", "--clear-reasoning", "--", "father"]));
  });

  it("a harness that is not ready shows its reason and keeps Send closed", async () => {
    notReady = true;
    renderApp("/");
    await dock();
    expect(await screen.findByText("The harness claude is not ready.")).toBeInTheDocument();
    type("hello");
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  });

  it("shows a reply while it streams, then what the PC stored, and keeps the partial text of a failed one", async () => {
    streamEvents = [{ event: "delta", text: "echo: " }, { event: "delta", text: "hi" }];
    streamEnd = { ok: false, schema: "vt.error.v1", error: { code: "HARNESS", message: "claude exited with code 1" } };
    renderApp("/");
    await ready();
    type("hi");
    sendClick();
    expect(await screen.findByRole("group", { name: "The reply failed" })).toHaveTextContent("claude exited with code 1");
    expect(screen.getByText("echo: hi")).toBeInTheDocument();
    streamEnd = null;
    streamEvents = [{ event: "delta", text: "again" }];
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(streams).toHaveLength(2));
    expect(streams[1]).toEqual(streams[0]);
  });

  // QA-05 N-09: after a reload a turn that failed is only its stored marker. The dock shows it as the Chat page does.
  describe("a failed turn after a reload", () => {
    const stored = (id: string, role: string, content: string, extra: Record<string, unknown> = {}) => ({ id, session_id: "home-father", role, content, created_at: NOW, harness: "claude", context: null, ...extra });
    const MARKER = "The reply failed. Harness 'agy' exited with code 3.";

    it("shows the failure row with the stored sentence and Retry, and not the marker as a message", async () => {
      messages["home-father"] = [stored("m1", "user", "dock fails [[crash]]"), stored("m2", "assistant", MARKER)];
      renderApp("/");
      await ready();
      const notice = await screen.findByRole("group", { name: "The reply failed" });
      expect(notice).toHaveTextContent("Harness 'agy' exited with code 3.");
      expect(within(notice).getByRole("button", { name: "Retry" })).toBeInTheDocument();
      expect(screen.queryByText(MARKER)).toBeNull();
      expect(screen.getByText("dock fails [[crash]]")).toBeInTheDocument();
    });

    it("an older marker with no sentence still shows the failure row, with the whole marker as its reason", async () => {
      messages["home-father"] = [stored("m1", "user", "hi"), stored("m2", "assistant", "The reply failed (CONFIG_ERROR).")];
      renderApp("/");
      await ready();
      expect(await screen.findByRole("group", { name: "The reply failed" })).toHaveTextContent("The reply failed (CONFIG_ERROR).");
      expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
    });

    it("shows no notice for a chat that does not end in a marker, nor for an earlier reply that starts with those words", async () => {
      messages["home-father"] = [
        stored("m1", "user", "a"),
        stored("m2", "assistant", MARKER),
        stored("m3", "user", "b"),
        stored("m4", "assistant", "echo: b"),
      ];
      renderApp("/");
      await ready();
      expect(await screen.findByText("echo: b")).toBeInTheDocument();
      expect(screen.queryByRole("group", { name: "The reply failed" })).toBeNull();
      expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
      expect(screen.getByText(MARKER)).toBeInTheDocument();
    });

    it("Retry sends the message before the marker once, with the page it went with, and the failure row goes", async () => {
      messages["home-father"] = [
        stored("m1", "user", "earlier"),
        stored("m2", "assistant", "echo: earlier"),
        stored("m3", "user", "What does this do?", { context: contextRecord }),
        stored("m4", "assistant", MARKER),
      ];
      hold = true;
      renderApp("/");
      await ready();
      const again = await screen.findByRole("button", { name: "Retry" });
      fireEvent.click(again);
      fireEvent.click(again);
      await waitFor(() => expect(streams).toHaveLength(1));
      expect(streams[0]!.slice(-2)).toEqual(["home-father", "What does this do?"]);
      expect(streams[0]).toContain(contextRecord.url);
      await waitFor(() => expect(screen.queryByRole("button", { name: "Retry" })).toBeNull());
      expect(streams).toHaveLength(1);
      release?.();
    });

    it("a marker with no message of the person before it shows the failure row without Retry", async () => {
      messages["home-father"] = [stored("m1", "assistant", MARKER)];
      renderApp("/");
      await ready();
      expect(await screen.findByRole("group", { name: "The reply failed" })).toHaveTextContent("Harness 'agy' exited with code 3.");
      expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
    });

    it("a turn that fails in this window shows one failure row, not the stored marker as well, and Retry sends its text", async () => {
      messages["home-father"] = [stored("m1", "user", "hi"), stored("m2", "assistant", MARKER)];
      streamEnd = { ok: false, schema: "vt.error.v1", error: { code: "HARNESS", message: "agy exited with code 3: crashed" } };
      renderApp("/");
      await ready();
      await screen.findByRole("group", { name: "The reply failed" });
      type("again please");
      sendClick();
      await waitFor(() => expect(screen.getByRole("group", { name: "The reply failed" })).toHaveTextContent("agy exited with code 3: crashed"));
      expect(screen.getAllByRole("group", { name: "The reply failed" })).toHaveLength(1);
      streamEnd = null;
      fireEvent.click(screen.getByRole("button", { name: "Retry" }));
      await waitFor(() => expect(streams).toHaveLength(2));
      expect(streams[1]!.slice(-1)).toEqual(["again please"]);
    });
  });

  it("opens the dock on a bot from the nav", async () => {
    renderApp("/");
    // The bots are in the sidebar's tree (Spec 16 section 13.1); a press on a bot's name points the dock at it.
    const nav = await screen.findByRole("navigation", { name: "Main navigation" });
    fireEvent.click(await within(nav).findByRole("link", { name: /Analyst/ }));
    await waitFor(() => expect(runs).toContainEqual(["chat", "sessions", "home", "--bot", "analyst"]));
    expect(JSON.parse(localStorage.getItem(DOCK_KEY) ?? "{}").bot).toBe("analyst");
  });

  it("never prints the page that went with a message", async () => {
    messages["home-father"] = [
      { id: "m1", session_id: "home-father", role: "user", content: "What does this do?", created_at: NOW, harness: "claude", context: contextRecord },
    ];
    renderApp("/research/alphas/x");
    expect(await screen.findByText("What does this do?")).toBeInTheDocument();
    expect(screen.queryByText("What was sent")).toBeNull();
    expect(screen.queryByText(/bytes to claude/)).toBeNull();
  });

  it("Open in Chat opens the session with the page attached", async () => {
    renderApp("/research/alphas/x?run=r");
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "Open in Chat" }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/chat?session=home-father&context=%2Fresearch%2Falphas%2Fx%3Frun%3Dr"));
  });

  it("Ctrl+Shift+D hides the dock and shows it again", async () => {
    renderApp("/research/alphas/x");
    await ready();
    fireEvent.keyDown(document.body, { code: "KeyD", ctrlKey: true, shiftKey: true });
    await waitFor(() => expect(screen.queryByTestId("bot-dock")).toBeNull());
    expect(JSON.parse(localStorage.getItem(DOCK_KEY) ?? "{}").open).toBe(false);
    fireEvent.keyDown(document.body, { code: "KeyD", ctrlKey: true, shiftKey: true });
    expect(await dock()).toBeInTheDocument();
  });

  it("marks the Agent Dock button while a turn runs in a hidden dock", async () => {
    hold = true;
    renderApp("/research/alphas/x");
    await ready();
    type("hello");
    sendClick();
    await waitFor(() => expect(streams).toHaveLength(1));
    expect(screen.getByRole("button", { name: "Agent Dock" })).toBeInTheDocument();
    fireEvent.keyDown(document.body, { code: "KeyD", ctrlKey: true, shiftKey: true });
    await waitFor(() => expect(screen.queryByTestId("bot-dock")).toBeNull());
    expect(screen.getByRole("button", { name: "Agent Dock, an agent is answering" })).toBeInTheDocument();
    release?.();
    await waitFor(() => expect(screen.getByRole("button", { name: "Agent Dock" })).toBeInTheDocument());
  });
});

const contextRecord: DockContextRecord = {
  url: "/research/alphas/x?run=r",
  kind: "alpha",
  summary: ["alpha: x · lookback 20", "run: r · sharpe 1.2"],
  bytes: 321,
  truncated: false,
  redacted: 0,
  sent_to: "claude",
  ids: { alpha: "x" },
  text: "<vth-page-context>\nurl: /alphas/x?run=r\n</vth-page-context>",
};

// FINAL-79: the side chat draws a question another agent sent as the Chat page does.
describe("a question another agent sent", () => {
  it("is the card of that agent with the way to its chat, not the person's bubble", async () => {
    const asked = (id: string, role: string, content: string, extra: Record<string, unknown> = {}) => ({ id, session_id: "home-father", role, content, created_at: NOW, harness: "claude", context: null, ...extra });
    messages["home-father"] = [asked("m1", "user", "Report on mom_demo", { from_agent: { bot_id: "analyst", session_id: "s_aaaaaaaaaaaa" } }), asked("m2", "assistant", "Here it is")];
    renderApp("/");
    await ready();
    const card = await screen.findByRole("article", { name: "Analyst to Father, replied" });
    expect(card).toHaveTextContent("Report on mom_demo");
    expect(within(card).getByRole("link", { name: "Open Analyst's chat" })).toHaveAttribute("href", "/chat?session=s_aaaaaaaaaaaa");
    expect(screen.queryByRole("article", { name: /^You, / })).toBeNull();
  });
});

describe("dock state", () => {
  it("survives a reload", () => {
    const first = renderHook(() => useDockState());
    act(() => first.result.current[1]({ open: false, bot: "analyst", width: 500, sendContext: false, sessionByBot: { analyst: "s1" } }));
    first.unmount();
    const second = renderHook(() => useDockState());
    expect(second.result.current[0]).toEqual({ open: false, bot: "analyst", width: 500, sendContext: false, sessionByBot: { analyst: "s1" } });
  });

  it("tolerates a broken localStorage", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("denied");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("denied");
    });
    const view = renderHook(() => useDockState());
    expect(view.result.current[0].bot).toBe("father");
    act(() => view.result.current[1]({ bot: "analyst" }));
    expect(view.result.current[0].bot).toBe("analyst");
  });

  it("falls back to the defaults for stored text that is not a state", () => {
    localStorage.setItem(DOCK_KEY, "{not json");
    expect(readDockState().sendContext).toBe(true);
    localStorage.setItem(DOCK_KEY, JSON.stringify({ open: "yes", width: "wide", bot: 7, sessionByBot: { a: 3, b: "s" }, sendContext: null }));
    const state = readDockState();
    expect(state).toMatchObject({ bot: "father", sendContext: true, sessionByBot: { b: "s" } });
    expect(typeof state.open).toBe("boolean");
    expect(state.width).toBeGreaterThanOrEqual(320);
  });
});

describe("page context URL", () => {
  it("keeps the path and the run or session key, encoded to what --context-url accepts", () => {
    expect(contextUrlOf("/research/alphas/x", "?run=r")).toBe("/research/alphas/x?run=r");
    expect(contextUrlOf("/paper", "?session=s1&tab=a")).toBe("/paper?session=s1&tab=a");
    expect(contextUrlOf("/research/alphas/x", "?pool=a,b&sort=sharpe")).toBe("/research/alphas/x?pool=a%2Cb&sort=sharpe");
    expect(contextUrlOf("/research/alphas/a b", "")).toBe("/research/alphas/a%20b");
    expect(contextUrlOf("/research/alphas/x", "?run=a%2Bb!")).toBe("/research/alphas/x?run=a%2Bb%21");
  });

  it("sends nothing for a page it cannot name", () => {
    expect(contextUrlOf("/research/alphas/%2e%2e/x", "")).toBeNull();
    expect(contextUrlOf("/a//b", "")).toBeNull();
    expect(contextUrlOf(`/${"a".repeat(8100)}`, "")).toBeNull();
  });
});
