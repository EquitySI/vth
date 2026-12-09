import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { DockContextRecord, DockSession } from "../src/api/dock-types";
import { setTransport, type CliEvent, type Envelope, type Transport } from "../src/api/transport";
import { Layout } from "../src/components/Layout";
import { ContextCard } from "../src/components/dock/ContextCard";
import { contextUrlOf } from "../src/components/dock/usePageContext";
import { DOCK_KEY, readDockState, useDockState } from "../src/components/dock/useDockState";
import { I18nProvider } from "../src/lib/i18n";
import { FIXTURE_BOTS_LIST } from "./fixtures/bots";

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

function fakeTransport(): Transport {
  return {
    async run(argv) {
      runs.push(argv);
      const [a, b, c] = argv;
      const bot = argv[argv.indexOf("--bot") + 1];
      if (a === "version") return ok({ version: "0", engine: "x", python: "3" });
      if (a === "bots" && b === "list") return ok(FIXTURE_BOTS_LIST);
      if (a === "chat" && b === "harnesses") return ok({ items: HARNESSES });
      if (a === "chat" && b === "models") return ok({ harness: c, items: [{ id: "m1", name: "M1", is_default: true }], source: "static" });
      if (a === "chat" && b === "reasoning") return ok({ harness: c, items: [], source: "static" });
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
        return ok({});
      })();
      return { cancel() {}, done };
    },
  };
}

function renderApp(initial: string) {
  const router = createMemoryRouter(
    [{
      element: <Layout />,
      children: ["/alphas/:name", "/runs/:id", "/setup", "/"].map((path) => ({ path, element: <div>page {path}</div> })),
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
  sessions = [];
  runs = [];
  streams = [];
  streamEvents = [];
  messages = {};
  setTransport(fakeTransport());
});
afterEach(() => {
  vi.restoreAllMocks();
  setTransport(null);
});

const dock = () => screen.findByTestId("bot-dock");
const prompt = () => screen.getByLabelText("Message to the bot");
const type = (text: string) => fireEvent.change(prompt(), { target: { value: text } });
const sendClick = () => fireEvent.click(screen.getByRole("button", { name: "Send" }));
const sendArgv = () => streams.at(-1) ?? [];

describe("Bot Dock on every page", () => {
  it("shows on an alpha page and a run page, and not on /setup", async () => {
    const view = renderApp("/alphas/x");
    expect(await dock()).toBeInTheDocument();
    view.unmount();
    renderApp("/runs/y");
    expect(await dock()).toBeInTheDocument();
    expect(screen.getByText("Context: /runs/y")).toBeInTheDocument();
  });

  it("is hidden on /setup", async () => {
    renderApp("/setup");
    await screen.findByText("page /setup");
    expect(screen.queryByTestId("bot-dock")).toBeNull();
    expect(screen.queryByTestId("dock-nav-bots")).toBeNull();
  });

  it("opens on the Home of the chief, created by the dock", async () => {
    renderApp("/alphas/x");
    await dock();
    await waitFor(() => expect(runs).toContainEqual(["chat", "sessions", "home", "--bot", "father"]));
    expect(await screen.findByRole("option", { name: "Home" })).toBeInTheDocument();
  });

  it("sends the page as context, and nothing when the switch is off", async () => {
    renderApp("/alphas/x?run=r");
    await dock();
    await screen.findByRole("option", { name: "Home" });
    await waitFor(() => expect(screen.getByLabelText("Message to the bot")).toBeEnabled());
    type("Why is Sharpe negative?");
    sendClick();
    await waitFor(() => expect(streams).toHaveLength(1));
    expect(sendArgv()).toEqual(["chat", "send", "--context-url", "/alphas/x?run=r", "--", "home-father", "Why is Sharpe negative?"]);

    await waitFor(() => expect(screen.getByRole("button", { name: "Send" })).toBeDisabled());
    fireEvent.click(screen.getByRole("switch", { name: "Send page context" }));
    expect(screen.getByText("Page context is off")).toBeInTheDocument();
    type("again");
    await waitFor(() => expect(screen.getByRole("button", { name: "Send" })).toBeEnabled());
    sendClick();
    await waitFor(() => expect(streams).toHaveLength(2));
    expect(sendArgv()).toEqual(["chat", "send", "--", "home-father", "again"]);
  });

  it("names the receiving harness before sending", async () => {
    renderApp("/alphas/x");
    await dock();
    expect(await screen.findByText("Context: /alphas/x · sent to claude")).toBeInTheDocument();
  });

  it("lists Home first, then the other sessions, then History", async () => {
    sessions = [
      session("old-home", { home_until: "2026-11-30T10:00:00Z", title: "Home until 2026-11-30 10:00 UTC", updated_at: "2026-11-30T10:00:00Z" }),
      session("older", { title: "Older chat", updated_at: "2026-11-29T10:00:00Z" }),
      session("newer", { title: "Newer chat", updated_at: "2026-12-01T09:00:00Z" }),
    ];
    renderApp("/");
    const picker = await screen.findByRole("combobox", { name: "Session" });
    await waitFor(() => expect(within(picker).getAllByRole("option").length).toBe(4));
    expect(within(picker).getAllByRole("option").map((o) => o.textContent)).toEqual(["Home", "Newer chat", "Older chat", "Home until 2026-11-30 10:00 UTC"]);
    expect(within(picker).getByRole("group", { name: "History" })).toBeInTheDocument();
  });

  it("renews Home with --if-home after the person confirms", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderApp("/");
    await screen.findByRole("option", { name: "Home" });
    fireEvent.click(await screen.findByRole("button", { name: "Renew Home" }));
    await waitFor(() => expect(runs).toContainEqual(["chat", "sessions", "renew", "--bot", "father", "--if-home", "home-father"]));
    // the old Home is now in History, and the new one is open
    await waitFor(() => expect(screen.getByRole("group", { name: "History" })).toBeInTheDocument());
  });

  it("does not renew when the person declines", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(false);
    renderApp("/");
    await screen.findByRole("option", { name: "Home" });
    fireEvent.click(await screen.findByRole("button", { name: "Renew Home" }));
    expect(runs.some((r) => r[2] === "renew")).toBe(false);
  });

  it("changes the harness of the session and warns that earlier messages are not seen", async () => {
    renderApp("/");
    await screen.findByRole("option", { name: "Home" });
    const pill = await screen.findByRole("combobox", { name: "Harness" });
    await waitFor(() => expect(within(pill).getAllByRole("option").length).toBe(2));
    fireEvent.change(pill, { target: { value: "codex" } });
    await waitFor(() => expect(runs).toContainEqual(["chat", "sessions", "harness", "home-father", "--harness", "codex"]));
    expect(await screen.findByText(/does not see the earlier messages/)).toBeInTheDocument();
  });

  it("opens the dock on a bot from the nav", async () => {
    renderApp("/");
    // The bots are in the sidebar's tree (Spec 16 section 13.1); a press on a bot's name points the dock at it.
    const nav = await screen.findByRole("navigation", { name: "Main navigation" });
    fireEvent.click(await within(nav).findByRole("link", { name: /Analyst/ }));
    await waitFor(() => expect(runs).toContainEqual(["chat", "sessions", "home", "--bot", "analyst"]));
    expect(JSON.parse(localStorage.getItem(DOCK_KEY) ?? "{}").bot).toBe("analyst");
  });

  it("shows the context card of a stored message", async () => {
    messages["home-father"] = [
      { id: "m1", session_id: "home-father", role: "user", content: "What does this do?", created_at: NOW, context: contextRecord },
    ];
    renderApp("/alphas/x");
    const card = await screen.findByTestId("context-card");
    expect(within(card).getByText("Context sent to claude")).toBeInTheDocument();
    expect(within(card).getByText("page: /alphas/x?run=r")).toBeInTheDocument();
    expect(within(card).getByText("alpha: x · lookback 20")).toBeInTheDocument();
  });
});

const contextRecord: DockContextRecord = {
  url: "/alphas/x?run=r",
  kind: "alpha",
  summary: ["alpha: x · lookback 20", "run: r · sharpe 1.2"],
  bytes: 321,
  truncated: false,
  redacted: 0,
  sent_to: "claude",
  ids: { alpha: "x" },
  text: "<vth-page-context>\nurl: /alphas/x?run=r\n</vth-page-context>",
};

describe("ContextCard", () => {
  it("shows the summary and the harness, and opens the exact block", () => {
    render(
      <I18nProvider>
        <ContextCard context={contextRecord} />
      </I18nProvider>,
    );
    expect(screen.getByText("Context sent to claude")).toBeInTheDocument();
    expect(screen.getByText("run: r · sharpe 1.2")).toBeInTheDocument();
    expect(screen.queryByLabelText("The block that was sent")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Context sent to claude/ }));
    expect(screen.getByLabelText("The block that was sent").textContent).toContain("url: /alphas/x?run=r");
  });

  it("says what was cut or removed", () => {
    render(
      <I18nProvider>
        <ContextCard context={{ ...contextRecord, truncated: true, redacted: 2 }} />
      </I18nProvider>,
    );
    expect(screen.getByText(/cut to fit the limit/)).toBeInTheDocument();
    expect(screen.getByText(/2 line\(s\) removed/)).toBeInTheDocument();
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
    expect(contextUrlOf("/alphas/x", "?run=r")).toBe("/alphas/x?run=r");
    expect(contextUrlOf("/paper", "?session=s1&tab=a")).toBe("/paper?session=s1&tab=a");
    expect(contextUrlOf("/alphas/x", "?pool=a,b&sort=sharpe")).toBe("/alphas/x?pool=a%2Cb&sort=sharpe");
    expect(contextUrlOf("/alphas/a b", "")).toBe("/alphas/a%20b");
    expect(contextUrlOf("/alphas/x", "?run=a%2Bb!")).toBe("/alphas/x?run=a%2Bb%21");
  });

  it("sends nothing for a page it cannot name", () => {
    expect(contextUrlOf("/alphas/%2e%2e/x", "")).toBeNull();
    expect(contextUrlOf("/a//b", "")).toBeNull();
    expect(contextUrlOf(`/${"a".repeat(8100)}`, "")).toBeNull();
  });
});
