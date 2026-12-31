import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { FIXTURE_BOT_ANALYST, FIXTURE_BOTS_LIST } from "../../../tests/fixtures/bots";
import type { DockSession } from "../../api/dock-types";
import { setTransport, type CliEvent, type Envelope, type Transport } from "../../api/transport";
import { openOptions, pickValue } from "../../design/primitives/testing";
import { I18nProvider } from "../../lib/i18n";
import { BotWorkspace } from "../../pages/BotWorkspace";
import { Bots } from "../../pages/Bots";
import { Chat } from "../../pages/Chat";
import { Layout } from "../Layout";
import { homeRenewed } from "./homeRenewed";
import { DOCK_KEY, readDockState } from "./useDockState";

// The Agent Dock follows a Home that is renewed on a page of the same window: the real pages and the real dock over one
// made-up PC, which can hold an answer back and gives it as it was when the question came.

vi.setConfig({ testTimeout: 30_000 });
beforeAll(() => configure({ asyncUtilTimeout: 5000 }));

vi.mock("../../api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });
const NOW = "2026-12-01T10:00:00Z";
const HARNESS = { name: "claude", display_name: "Claude", status: "ready", detected: true, path: "/bin/claude", version: "1", enabled: true, default_model: "m1", extra_args: [], provider_id: "claude", state: "ready", models: [], efforts: [] };

interface Turn {
  session: string;
  text: string;
  cancelled: boolean;
  emit: (event: CliEvent) => void;
  /** The PC stores the question and the reply, then the stream ends. */
  end: (reply: string) => void;
}

let sessions: DockSession[] = [];
let messages: Record<string, unknown[]> = {};
let runs: string[][] = [];
let turns: Turn[] = [];
let homes = 0;
/** Called for each command of a `chat sessions` read: a promise holds its answer back, an envelope replaces it. */
let hold: (argv: string[]) => Promise<void> | Envelope | null = () => null;
let renewFails = false;

const session = (id: string, patch: Partial<DockSession> = {}): DockSession => ({ id, harness: "claude", model: "m1", reasoning: null, conversation_id: null, title: id, created_at: NOW, updated_at: NOW, message_count: 0, bot_id: "analyst", schedule_id: null, home: false, home_until: null, ...patch });
const stored = (id: string, role: "user" | "assistant", content: string) => ({ id, role, content, created_at: NOW, harness: "claude", model: "m1", context: null });

/** What the PC does for `chat sessions renew`: the old Home ends, a new and empty one starts. */
function renewOnPc(bot: string) {
  const old = sessions.find((entry) => entry.bot_id === bot && entry.home);
  homes += 1;
  const home = session(`${bot}-home-${homes}`, { bot_id: bot, home: true, title: "Home" });
  sessions = [...sessions.map((entry) => (entry === old ? { ...entry, home: false, home_until: NOW, title: `Old Home ${entry.id}` } : entry)), home];
  return { home, previous: old ?? null };
}

function answer(argv: string[]): Envelope {
  const [a, b, c] = argv;
  const bot = argv[argv.indexOf("--bot") + 1];
  if (a === "version") return ok({ version: "0", engine: "x", python: "3" });
  if (a === "bots" && b === "list") return ok(FIXTURE_BOTS_LIST);
  if (a === "bots" && b === "show") return ok({ ...FIXTURE_BOT_ANALYST, harness: { name: "claude", model: null, reasoning: null } });
  if (a === "bots" && b === "needs") return ok({ bot_id: "analyst", items: [], total: 0, closed: 0 });
  if (a === "bots" && b === "profile") return ok({ bot: "analyst", template: null, files: {}, skills: [] });
  if (a === "bots" && b === "avatar") return ok({ bot_id: "analyst", style: 1, tint: null, picture: null });
  if (a === "bots" || a === "departments") return ok({ items: [], total: 0 });
  if (a === "chat" && b === "harnesses") return ok({ items: [HARNESS] });
  if (a === "chat" && b === "models") return ok({ harness: c, items: [{ id: "m1", name: "M1", is_default: true }], source: "static" });
  if (a === "chat" && b === "reasoning") return ok({ harness: c, items: [], source: "static" });
  if (a === "chat" && b === "sessions" && c === "home") return ok({ session: sessions.find((entry) => entry.bot_id === bot && entry.home), created: false });
  if (a === "chat" && b === "sessions" && c === "renew") return renewFails ? fail("BOT_CONFLICT", "Home was renewed in another window.") : ok(renewOnPc(String(bot)));
  if (a === "chat" && b === "sessions" && c === "list") {
    const items = sessions.filter((entry) => !argv.includes("--bot") || entry.bot_id === bot);
    return ok({ items, total: items.length });
  }
  if (a === "chat" && b === "sessions" && c === "show") {
    const found = sessions.find((entry) => argv.includes(entry.id));
    return found ? ok({ session: found, messages: messages[found.id] ?? [], items: [] }) : fail("CONFIG_ERROR", "not found");
  }
  return fail("offline", "offline");
}

const transport: Transport = {
  async run(argv) {
    runs.push(argv);
    const now = answer(argv);
    const held = argv[1] === "sessions" ? hold(argv) : null;
    if (held instanceof Promise) {
      await held;
      return now;
    }
    return held ?? now;
  },
  stream(argv, onEvent) {
    const [id, text] = argv.slice(-2) as [string, string];
    let finish: (envelope: Envelope) => void = () => undefined;
    const done = new Promise<Envelope>((resolve) => {
      finish = resolve;
    });
    const turn: Turn = {
      session: id,
      text,
      cancelled: false,
      emit: onEvent,
      end: (reply) => {
        const at = `${id}-${(messages[id] ?? []).length}`;
        const message = stored(`${at}-reply`, "assistant", reply);
        messages[id] = [...(messages[id] ?? []), stored(`${at}-asked`, "user", text), message];
        finish(ok({ session: {}, message: { ...message, session_id: id }, usage: null }));
      },
    };
    turns.push(turn);
    return {
      done,
      cancel() {
        turn.cancelled = true;
        finish(fail("CANCELLED", "cancelled"));
      },
    };
  },
};

function renderApp(initial: string) {
  Object.defineProperty(window, "innerWidth", { configurable: true, writable: true, value: 1600 });
  const router = createMemoryRouter(
    [
      {
        element: <Layout />,
        children: [
          { path: "/agents", element: <Bots /> },
          { path: "/agents/:id", element: <BotWorkspace /> },
          { path: "/chat", element: <Chat /> },
          { path: "/", element: <p>the overview</p> },
        ],
      },
    ],
    { initialEntries: [initial] },
  );
  const view = render(
    <I18nProvider>
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    </I18nProvider>,
  );
  return { ...view, go: (to: string) => act(() => router.navigate(to)) };
}

/** A renewal on another page, without its page: the PC renews, then the page tells of it. */
const renewElsewhere = async (bot = "analyst") => {
  renewOnPc(bot);
  await act(async () => homeRenewed(bot));
};
/** Reads of the dock for this agent since the last `runs = []`. */
const homeReads = (bot = "analyst") => runs.filter((argv) => argv.join(" ") === `chat sessions home --bot ${bot}`).length;
const showsSession = (id: string) => runs.filter((argv) => argv[2] === "show" && argv.includes(id)).length;
/** Holds back what matches from now on; the function gives the answers held so far and stops holding. */
const holding = (matches: (argv: string[]) => boolean) => {
  let free: () => void = () => undefined;
  const until = new Promise<void>((resolve) => {
    free = resolve;
  });
  hold = (argv) => (matches(argv) ? until : null);
  return () => {
    hold = () => null;
    return act(async () => free());
  };
};

const setDock = (change: Record<string, unknown> = {}) => localStorage.setItem(DOCK_KEY, JSON.stringify({ open: true, width: 560, bot: "analyst", sessionByBot: {}, sendContext: true, ...change }));

beforeEach(() => {
  localStorage.clear();
  setDock();
  homes = 1;
  sessions = [
    session("analyst-home-1", { home: true, title: "Home" }),
    session("analyst-notes", { title: "Notes" }),
    session("father-home-1", { bot_id: "father", home: true, title: "Home" }),
  ];
  messages = { "analyst-notes": [stored("n1", "user", "a note")], "father-home-1": [stored("f1", "user", "hello chief")] };
  runs = [];
  turns = [];
  hold = () => null;
  renewFails = false;
  setTransport(transport);
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  setTransport(null);
  Object.defineProperty(window, "innerWidth", { configurable: true, writable: true, value: 1024 });
});

const dock = () => within(screen.getByTestId("bot-dock"));
const field = () => dock().getByRole("textbox", { name: "Message" });
const type = (text: string) => fireEvent.change(field(), { target: { value: text } });
const press = (name: string) => fireEvent.click(dock().getByRole("button", { name }));
/** The dock shows this session of the agent and has read it. */
const shows = async (name: string) => {
  await screen.findByTestId("bot-dock");
  await waitFor(() => expect(within(screen.getByTestId("bot-dock")).getByRole("combobox", { name: "Session" })).toHaveTextContent(name));
};
const empty = () => waitFor(() => expect(dock().getByText(/^Ready to chat with /)).toBeInTheDocument());
/** Sends a message in the dock and waits until its reply was read back from the PC. */
const talk = async (text: string, reply: string) => {
  const count = turns.length;
  type(text);
  await waitFor(() => expect(dock().getByRole("button", { name: "Send" })).toBeEnabled());
  press("Send");
  await waitFor(() => expect(turns).toHaveLength(count + 1));
  await act(async () => turns[count]!.end(reply));
  expect(await dock().findByText(reply)).toBeInTheDocument();
  await waitFor(() => expect(screen.queryByText("Updating")).toBeNull());
};
/** Renew Home in the New session menu of the open page, after the question. */
const renewOnPage = async () => {
  fireEvent.click(await within(screen.getAllByRole("main")[0]!).findByRole("button", { name: "New session" }));
  fireEvent.click(await screen.findByRole("menuitem", { name: /Renew Home session/ }));
  fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Renew Home" }));
};

describe("a Home renewed on a page of this window", () => {
  it("the page of the agent: the dock shows the new, empty Home, and the old one is under History", async () => {
    renderApp("/agents/analyst");
    await shows("Home");
    await talk("hello", "echo: hello");
    await renewOnPage();
    expect(await screen.findByText("Home renewed")).toBeInTheDocument();
    await waitFor(() => expect(dock().queryByText("echo: hello")).toBeNull());
    await empty();
    expect(openOptions("Session").map((option) => option.getAttribute("data-value"))).toEqual(["analyst-home-2", "analyst-notes", "analyst-home-1"]);
  });

  it("the list of agents: the dock shows the new Home", async () => {
    renderApp("/agents");
    await shows("Home");
    await talk("hello", "echo: hello");
    fireEvent.click(await screen.findByRole("button", { name: "Actions of analyst" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /New session/ }));
    fireEvent.click(within(await screen.findByRole("dialog", { name: "New session with Analyst" })).getByRole("menuitem", { name: /Renew Home session/ }));
    fireEvent.click(within(await screen.findByRole("dialog", { name: "Renew the Home session of Analyst?" })).getByRole("button", { name: "Renew Home" }));
    expect(await screen.findByText("Home renewed")).toBeInTheDocument();
    await empty();
    expect(dock().queryByText("echo: hello")).toBeNull();
  });

  it("the Chat page, which covers the dock: the new Home is there on the next page", async () => {
    messages["analyst-home-1"] = [stored("h1", "user", "an old question")];
    const app = renderApp("/");
    await shows("Home");
    expect(await dock().findByText("an old question")).toBeInTheDocument();
    await app.go("/chat?session=analyst-home-1");
    fireEvent.click(await screen.findByRole("button", { name: "Chat actions" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Renew Home/ }));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Renew Home" }));
    await waitFor(() => expect(sessions.some((entry) => entry.id === "analyst-home-2")).toBe(true));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await app.go("/");
    await shows("Home");
    await empty();
    expect(dock().queryByText("an old question")).toBeNull();
  });

  it("a renewal that fails changes nothing and reads nothing in the dock", async () => {
    renderApp("/agents/analyst");
    await shows("Home");
    await talk("hello", "echo: hello");
    renewFails = true;
    runs = [];
    await renewOnPage();
    expect(await screen.findByText("Home was renewed in another window.")).toBeInTheDocument();
    expect(dock().getByText("echo: hello")).toBeInTheDocument();
    expect(homeReads()).toBe(0);
    expect(showsSession("analyst-home-1")).toBe(0);
  });
});

describe("the dock that hears of a renewed Home", () => {
  beforeEach(() => {
    messages["analyst-home-1"] = [stored("h1", "user", "an old question")];
  });

  it("does not read or change on another agent", async () => {
    setDock({ bot: "father" });
    renderApp("/");
    await shows("Home");
    expect(await dock().findByText("hello chief")).toBeInTheDocument();
    runs = [];
    await renewElsewhere();
    expect(runs).toEqual([]);
    expect(dock().getByText("hello chief")).toBeInTheDocument();
  });

  it("does not read or change on a session that is not the Home; Home in its picker is then the new one", async () => {
    setDock({ sessionByBot: { analyst: "analyst-notes" } });
    renderApp("/");
    await shows("Notes");
    expect(await dock().findByText("a note")).toBeInTheDocument();
    runs = [];
    await renewElsewhere();
    expect(runs).toEqual([]);
    expect(dock().getByText("a note")).toBeInTheDocument();
    pickValue("Session", "analyst-home-1");
    await empty();
    expect(showsSession("analyst-home-2")).toBe(1);
  });

  it("hidden, it reads when it is shown, and shows the new Home, also when Home was once kept by its id", async () => {
    setDock({ sessionByBot: { analyst: "analyst-home-1" } });
    renderApp("/");
    expect(await screen.findByText("an old question")).toBeInTheDocument();
    await waitFor(() => expect(readDockState().sessionByBot).toEqual({}));
    expect(showsSession("analyst-home-1")).toBe(1);
    press("Close the dock");
    await waitFor(() => expect(screen.queryByTestId("bot-dock")).toBeNull());
    runs = [];
    await renewElsewhere();
    expect(runs).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Agent Dock" }));
    await shows("Home");
    await empty();
    expect(screen.queryByText("an old question")).toBeNull();
  });

  it("an answer of the old read that comes after the renewal does not bring the old Home back", async () => {
    renderApp("/");
    await shows("Home");
    expect(await dock().findByText("an old question")).toBeInTheDocument();
    const release = holding((argv) => argv[2] === "show" && argv.includes("analyst-home-1"));
    type("hello");
    press("Send");
    await waitFor(() => expect(turns).toHaveLength(1));
    runs = [];
    await act(async () => turns[0]!.end("echo: hello"));
    await waitFor(() => expect(showsSession("analyst-home-1")).toBe(1));
    await renewElsewhere();
    await empty();
    await release();
    await empty();
    expect(dock().queryByText("an old question")).toBeNull();
    expect(dock().queryByText("echo: hello")).toBeNull();
  });

  it("two renewals one after the other end on the last Home, whatever answers last", async () => {
    renderApp("/");
    expect(await screen.findByText("an old question")).toBeInTheDocument();
    const release = holding((argv) => argv[2] === "show" && argv.includes("analyst-home-2"));
    await renewElsewhere();
    await waitFor(() => expect(showsSession("analyst-home-2")).toBe(1));
    messages["analyst-home-3"] = [stored("h3", "user", "in the last Home")];
    await renewElsewhere();
    expect(await dock().findByText("in the last Home")).toBeInTheDocument();
    await release();
    expect(dock().getByText("in the last Home")).toBeInTheDocument();
    expect(openOptions("Session")[0]).toHaveAttribute("data-value", "analyst-home-3");
  });

  it("a turn that runs goes on in the old Home: its words and its end are not shown, and the new Home takes a message", async () => {
    renderApp("/");
    expect(await screen.findByText("an old question")).toBeInTheDocument();
    type("a long job");
    press("Send");
    await waitFor(() => expect(turns).toHaveLength(1));
    act(() => turns[0]!.emit({ event: "delta", text: "first words" }));
    expect(await dock().findByText("first words")).toBeInTheDocument();

    await renewElsewhere();
    await empty();
    expect(turns[0]!.cancelled).toBe(false);
    act(() => turns[0]!.emit({ event: "delta", text: " and late words" }));
    expect(dock().queryByText(/first words|late words|a long job/)).toBeNull();
    expect(dock().queryByText(/is replying/)).toBeNull();

    // A message to the new Home goes out while the old turn still runs, and each reply stays in its own Home.
    type("a fresh start");
    press("Send");
    await waitFor(() => expect(turns).toHaveLength(2));
    expect(turns[1]).toMatchObject({ session: "analyst-home-2", text: "a fresh start" });
    act(() => turns[1]!.emit({ event: "delta", text: "new words" }));
    expect(await dock().findByText("new words")).toBeInTheDocument();
    runs = [];
    await act(async () => turns[0]!.end("the job is done"));
    expect(dock().queryByText("the job is done")).toBeNull();
    expect(dock().getByText("new words")).toBeInTheDocument();
    expect(homeReads()).toBe(0);
    await act(async () => turns[1]!.end("a fresh reply"));
    expect(await dock().findByText("a fresh reply")).toBeInTheDocument();
    pickValue("Session", "analyst-home-1");
    expect(await dock().findByText("the job is done")).toBeInTheDocument();
    expect(turns.map((turn) => turn.cancelled)).toEqual([false, false]);
  });

  it("the old Home shows its running turn from History, and Stop there ends that turn only", async () => {
    renderApp("/");
    expect(await screen.findByText("an old question")).toBeInTheDocument();
    type("a long job");
    press("Send");
    await waitFor(() => expect(turns).toHaveLength(1));
    act(() => turns[0]!.emit({ event: "delta", text: "first words" }));
    await renewElsewhere();
    await empty();
    type("a fresh start");
    press("Send");
    await waitFor(() => expect(turns).toHaveLength(2));
    await act(async () => turns[1]!.end("a fresh reply"));
    expect(await dock().findByText("a fresh reply")).toBeInTheDocument();
    pickValue("Session", "analyst-home-1");
    expect(await dock().findByText("first words")).toBeInTheDocument();
    press("Stop");
    await waitFor(() => expect(turns.map((turn) => turn.cancelled)).toEqual([true, false]));
  });

  it("the draft stays while the read is slow and when it fails, and nothing goes to the old Home meanwhile", async () => {
    renderApp("/");
    expect(await screen.findByText("an old question")).toBeInTheDocument();
    type("half a thought");
    const release = holding((argv) => argv[2] === "home");
    await renewElsewhere();
    expect(field()).toHaveValue("half a thought");
    expect(field()).toBeEnabled();
    expect(dock().queryByText("an old question")).toBeNull();
    expect(dock().getByRole("button", { name: "Send" })).toBeDisabled();
    type("half a thought, and more");
    await release();
    await empty();
    expect(field()).toHaveValue("half a thought, and more");

    hold = (argv) => (argv[2] === "home" ? fail("offline", "The PC is away.") : null);
    await renewElsewhere();
    expect(await dock().findByText("The PC is away.")).toBeInTheDocument();
    expect(field()).toHaveValue("half a thought, and more");
    expect(turns).toHaveLength(0);
    // The next renewal reads again.
    hold = () => null;
    await renewElsewhere();
    await empty();
    expect(field()).toHaveValue("half a thought, and more");
  });

  it("reads once for one renewal", async () => {
    renderApp("/");
    expect(await screen.findByText("an old question")).toBeInTheDocument();
    runs = [];
    await renewElsewhere();
    await empty();
    expect(homeReads()).toBe(1);
  });

  it("listens while it is open, across pages, and leaves no listener behind", async () => {
    let listeners = 0;
    const add = window.addEventListener.bind(window);
    const remove = window.removeEventListener.bind(window);
    vi.spyOn(window, "addEventListener").mockImplementation((...args: Parameters<typeof add>) => {
      listeners += args[0] === "vt-home-renewed" ? 1 : 0;
      add(...args);
    });
    vi.spyOn(window, "removeEventListener").mockImplementation((...args: Parameters<typeof remove>) => {
      listeners -= args[0] === "vt-home-renewed" ? 1 : 0;
      remove(...args);
    });
    const app = renderApp("/");
    await shows("Home");
    expect(listeners).toBe(1);
    await app.go("/agents/analyst");
    await shows("Home");
    expect(listeners).toBe(1);
    press("Close the dock");
    await waitFor(() => expect(listeners).toBe(0));
    fireEvent.click(screen.getByRole("button", { name: "Agent Dock" }));
    await waitFor(() => expect(listeners).toBe(1));
    app.unmount();
    expect(listeners).toBe(0);
  });
});
