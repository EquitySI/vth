import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { DeviceProvider, type Device } from "../src/design/primitives";
import { I18nBridge } from "../src/i18n";
import { I18nProvider, LOCALE_KEY } from "../src/lib/i18n";
import { Chat, forgetChatMemory } from "../src/pages/Chat";
import type { HarnessRow } from "../src/screens/chat/providers";
import { CLAUDE_CODE, fakePlugins, harnessEntry, missingRow, offers, oldRow, pairable, row } from "./chat-plugins-fake";

// The Chat page with harnesses that plugins bring (FINAL-7608): one the app has never heard of, one whose plugin is gone,
// none at all, and the rows of a vth from before the harness plugins.

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const no = (message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code: "CONFIG_ERROR", message } });

const AT = "2026-11-30T09:00:00Z";
const session = (id: string, harness: string, over: Record<string, unknown> = {}) => ({ id, harness, model: "default", reasoning: null, conversation_id: null, title: `Chat ${id}`, created_at: AT, updated_at: AT, message_count: 2, bot_id: null, schedule_id: null, ...over });
const STARTERS = [
  { plugin: "equitysi/claude-code", kind: "harness", group: "chat", line: "Claude Code in the chat: starts the program claude.", program_found: false },
  { plugin: "acme/demo", kind: "harness", group: "chat", line: "Demo in the chat: starts the program demo.", program_found: true },
  { plugin: "equitysi/twap", kind: "execution", group: "execution", line: "Splits an order." },
];

interface Server {
  harnesses: HarnessRow[] | null;
  sessions?: ReturnType<typeof session>[];
  messages?: unknown[];
  bots?: unknown[];
  starters?: unknown[] | null;
  refuseNew?: string;
}

const runs: string[][] = [];

function serve({ harnesses, sessions = [], messages = [], bots = [], starters = STARTERS, refuseNew }: Server): Transport {
  return {
    async run(argv) {
      runs.push(argv);
      const [a, b, c] = argv;
      if (a === "bots" && b === "list") return ok({ items: bots });
      if (a === "plugins" && b === "list") return starters ? ok({ items: [], starter: starters }) : no("The list is locked.");
      if (a === "chat" && b === "harnesses") return harnesses ? ok({ items: harnesses }) : no("The harnesses did not load.");
      if (a === "chat" && b === "models") return ok({ harness: argv[2], items: [{ id: "demo-1", name: "Demo One", is_default: true }], source: "static" });
      if (a === "chat" && b === "reasoning") return ok({ harness: argv[2], items: [], source: "static" });
      if (a === "chat" && b === "sessions" && c === "new") return refuseNew ? no(refuseNew) : ok(session("s_new", "demo-harness"));
      if (a === "chat" && b === "sessions" && c === "list") return ok({ items: sessions });
      if (a === "chat" && b === "sessions" && c === "show") return ok({ session: sessions.find((one) => one.id === argv[3]), messages, items: [] });
      if (a === "bots" && b === "avatar") return ok({ bot_id: argv.at(-1), style: 0, tint: null, picture: null });
      return ok({ items: [] });
    },
    stream: () => ({ done: Promise.resolve(ok({})), cancel: () => undefined }),
  };
}

function Where() {
  const location = useLocation();
  return <span data-testid="where">{`${location.pathname}${location.search}`}</span>;
}

function open(server: Server, at = "/chat", { device, locale = "en" }: { device?: Device; locale?: "en" | "vi" } = {}) {
  localStorage.setItem(LOCALE_KEY, locale);
  setTransport(serve(server));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 0 } } });
  render(
    <QueryClientProvider client={client}>
      <I18nProvider>
        <I18nBridge>
          <DeviceProvider value={device ?? { platform: "pc", widthClass: "tabletWide" }}>
            <MemoryRouter initialEntries={[at]}>
              <Chat />
              <Where />
            </MemoryRouter>
          </DeviceProvider>
        </I18nBridge>
      </I18nProvider>
    </QueryClientProvider>,
  );
}

const where = () => screen.getByTestId("where").textContent;
const reply = (harness: string | null) => [
  { id: "m1", role: "user", content: "hello", created_at: AT, harness, model: null, context: null },
  { id: "m2", role: "assistant", content: "echo: hello", created_at: AT, harness, model: "demo-1", context: null },
];

beforeEach(() => {
  runs.length = 0;
  localStorage.clear();
  forgetChatMemory();
  fakePlugins();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  setTransport(null);
});

describe("a chat of a harness the app does not know", () => {
  const known = { harnesses: [row("claude", { display_name: "Claude Code" }), row("demo-harness", { display_name: "Demo Harness" })], sessions: [session("s_1", "demo-harness")], messages: reply("demo-harness") };

  it("has its own name in the header, under the answer, under the composer and on the harness button, with the neutral mark", async () => {
    open(known);
    expect(await screen.findByText(/09:00 · Demo Harness · Demo One/)).toBeInTheDocument();
    const button = screen.getByRole("button", { name: "Harness: Demo Harness. Switch harness for this chat" });
    expect(button.querySelector('[data-harness="none"]')).toHaveAttribute("data-initials", "DE");
    expect(screen.getByText("Demo Harness · default model")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Message" })).toHaveAttribute("placeholder", "Ask Demo Harness, @ to mention agents or files");
    expect(document.body.textContent).not.toContain("Claude");
  });

  it("is a row of the harness menu like every other, the ready ones first", async () => {
    open({ ...known, harnesses: [row("agy", { display_name: "Antigravity", status: "not_detected", detected: false, state: "not-installed" }), row("codex", { display_name: "Codex", state: "needs-login" }), ...known.harnesses] });
    fireEvent.click(await screen.findByRole("button", { name: /^Harness: Demo Harness/ }));
    const names = within(await screen.findByRole("menu", { name: "Switch harness for this chat" })).getAllByRole("menuitemradio").map((option) => option.textContent);
    expect(names).toEqual(["Claude CodeReady", "Demo HarnessReady", "CodexSign-in needed", "AntigravityNot found on this PC"]);
  });

  it("shows words of a plugin as text only", async () => {
    const name = '<img src="https://example.org/x.png" onerror="alert(1)">';
    open({ ...known, harnesses: [row("demo-harness", { display_name: name })] });
    expect((await screen.findAllByText((text) => text.includes(name))).length).toBeGreaterThan(0);
    expect(document.querySelector("img")).toBeNull();
  });
});

describe("a chat whose plugin is not here", () => {
  const gone = { harnesses: [missingRow("claude", "equitysi/claude-code"), row("demo-harness", { display_name: "Demo Harness" })], sessions: [session("s_1", "claude")], messages: reply("claude") };

  it("keeps its messages under their harness, says which plugin it needs, and Install opens the review of the Plugins page", async () => {
    const calls = fakePlugins();
    open(gone);
    expect(await screen.findByText("This chat needs the plugin Claude Code")).toBeInTheDocument();
    expect(screen.getByText(/09:00 · claude · demo-1/)).toBeInTheDocument();
    expect(screen.getByText("The messages above stay here. You can also pick another harness below.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    const install = screen.getByRole("button", { name: "Install Claude Code" });
    install.focus();
    expect(install).toHaveFocus();
    fireEvent.click(install);
    expect(where()).toBe("/plugins?change=install:equitysi.claude-code@1.2.0");
    // The button only opens the review: nothing was prepared or applied.
    expect(calls.filter((call) => !call.startsWith("GET "))).toEqual([]);
  });

  it("answers again with another harness picked in the composer", async () => {
    open(gone);
    await screen.findByText("This chat needs the plugin Claude Code");
    fireEvent.click(screen.getByRole("button", { name: /^Harness: claude/ }));
    const menu = await screen.findByRole("menu", { name: "Switch harness for this chat" });
    expect(within(menu).getByRole("menuitemradio", { name: /claude/ })).toHaveTextContent("Its plugin is not installed");
    fireEvent.click(within(menu).getByRole("menuitemradio", { name: /Demo Harness/ }));
    await waitFor(() => expect(screen.queryByText("This chat needs the plugin Claude Code")).toBeNull());
  });

  it("has no Install button on a computer that is not the PC, and says why", async () => {
    fakePlugins({ may: offers({ local: false }) });
    open(gone);
    expect(await screen.findByText(/This page is not the one on the PC that runs vth/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Install/ })).toBeNull();
  });

  it("has no Install button on a phone, and says why", async () => {
    open(gone, "/chat?session=s_1", { device: { platform: "app", widthClass: "phone" } });
    expect(await screen.findByText("This chat needs the plugin Claude Code")).toBeInTheDocument();
    expect(screen.getByText(/This page is not the one on the PC that runs vth/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Install/ })).toBeNull();
  });

  it("shows the command where a click cannot install, with the reason", async () => {
    fakePlugins({ may: offers() });
    open(gone);
    expect(await screen.findByText("vth plugins install equitysi/claude-code --version 1.2.0")).toBeInTheDocument();
    expect(screen.getByText(/does not run in the foreground of a terminal/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Install/ })).toBeNull();
  });

  it("says to restart when it is installed and not loaded, and what is wrong when it does not run", async () => {
    fakePlugins({ entries: [{ ...CLAUDE_CODE, installed: true, current: "1.2.0", restart_pending: true }] });
    open(gone);
    expect(await screen.findByText("The plugin is installed. Restart vth to load it.")).toBeInTheDocument();
    cleanup();
    fakePlugins({ entries: [{ ...CLAUDE_CODE, installed: true, current: "1.2.0" }] });
    open({ ...gone, harnesses: [missingRow("claude", "equitysi/claude-code", { hint: "The harness 'claude' is in the package 'x', but it needs another vth." })] });
    expect(await screen.findByText("The harness 'claude' is in the package 'x', but it needs another vth.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Install/ })).toBeNull();
  });

  it("names the plugin by its id and says the PC's own words when the catalog does not load, or does not list it", async () => {
    fakePlugins({ entries: null, may: null });
    open(gone);
    expect(await screen.findByText("This chat needs the plugin equitysi/claude-code")).toBeInTheDocument();
    expect(await screen.findByText(/Run: vth plugins install equitysi\/claude-code/)).toBeInTheDocument();
  });

  it("of a harness no known plugin has says so, with where to look", async () => {
    open({ ...gone, harnesses: [missingRow("claude", null)] });
    expect(await screen.findByText("This chat needs the harness claude")).toBeInTheDocument();
    expect(screen.getByText(/Look for its plugin with: vth plugins catalog --kind harness/)).toBeInTheDocument();
  });

  it("is said in Vietnamese too", async () => {
    open(gone, "/chat", { locale: "vi" });
    expect(await screen.findByText("Chat này cần plugin Claude Code")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cài plugin Claude Code" })).toBeInTheDocument();
  });

  it("of the default is offered in New chat, when the PC refuses the chat for it", async () => {
    const lost = missingRow("claude", "equitysi/claude-code");
    const bot = { id: "analyst", name: "Analyst", enabled: true, harness: { name: null, model: null } };
    open({ harnesses: [lost, row("demo-harness")], bots: [bot], refuseNew: lost.hint ?? "" });
    fireEvent.click(await screen.findByRole("button", { name: "New chat" }));
    const dialog = await screen.findByRole("dialog", { name: "New chat" });
    await waitFor(() => expect(runs.filter((argv) => argv[1] === "harnesses").length).toBeGreaterThan(1));
    fireEvent.click(within(dialog).getByRole("button", { name: "Start chat" }));
    expect(await within(dialog).findByText("This chat needs the plugin Claude Code")).toBeInTheDocument();
    fireEvent.click(await within(dialog).findByRole("button", { name: "Install Claude Code" }));
    expect(where()).toBe("/plugins?change=install:equitysi.claude-code@1.2.0");
  });
});

describe("a PC with no harness at all", () => {
  it("says a chat needs a harness plugin and lists the suggested ones, the ones whose program is here first", async () => {
    fakePlugins({ entries: [CLAUDE_CODE, harnessEntry("acme.demo", "Demo", { latest: "0.1.0" })] });
    open({ harnesses: [] });
    expect(await screen.findByText(/A chat needs a harness plugin/)).toBeInTheDocument();
    const rows = within(await screen.findByRole("list", { name: "Suggested harness plugins" })).getAllByRole("listitem");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("Program found on this PC");
    expect(rows[1]).toHaveTextContent("Program not found on this PC");
    await waitFor(() => expect(within(rows[0]!).getByRole("button", { name: "Install Demo" })).toBeInTheDocument());
    fireEvent.click(within(rows[0]!).getByRole("button", { name: "Install Demo" }));
    expect(where()).toBe("/plugins?change=install:acme.demo@0.1.0");
  });

  it("is also one whose every harness is missing its plugin, but not one whose list did not load", async () => {
    open({ harnesses: [missingRow("claude", "equitysi/claude-code")] });
    expect(await screen.findByText(/A chat needs a harness plugin/)).toBeInTheDocument();
    cleanup();
    open({ harnesses: null });
    expect(await screen.findByText(/A chat can be with an agent or with the harness alone/)).toBeInTheDocument();
    expect(screen.queryByText(/A chat needs a harness plugin/)).toBeNull();
  });

  it("says why it has no button on another computer once, and still shows the states", async () => {
    fakePlugins({ may: offers({ local: false }) });
    open({ harnesses: [] });
    expect(await screen.findByText(/This page is not the one on the PC that runs vth/)).toBeInTheDocument();
    expect(screen.getByText("Program found on this PC")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Install/ })).toBeNull();
  });

  it("tells a list that did not load and one with nothing in it", async () => {
    open({ harnesses: [], starters: null });
    expect(await screen.findByText("The suggested plugins did not load")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
    cleanup();
    open({ harnesses: [], starters: [] });
    fireEvent.click(await screen.findByRole("button", { name: "Open the marketplace" }));
    expect(where()).toBe("/plugins/marketplace");
  });

  it("is said in Vietnamese too", async () => {
    open({ harnesses: [] }, "/chat", { locale: "vi" });
    expect(await screen.findByText(/Chat cần một plugin harness/)).toBeInTheDocument();
    expect(await screen.findByText("Có chương trình trên máy này")).toBeInTheDocument();
    expect(await screen.findByText("Không có chương trình trên máy này")).toBeInTheDocument();
  });
});

describe("a vth from before the harness plugins", () => {
  it("shows its harnesses, and one that it does not list under its own name", async () => {
    fakePlugins({ may: pairable() });
    open({ harnesses: [oldRow("claude", { display_name: "Claude Code" }), oldRow("codex", { status: "not_detected", detected: false })], sessions: [session("s_1", "demo-harness")], messages: reply(null) });
    expect(await screen.findByRole("button", { name: "Harness: demo-harness. Switch harness for this chat" })).toBeInTheDocument();
    expect(screen.getByText("echo: hello")).toBeInTheDocument();
    expect(screen.queryByText(/needs the plugin/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /^Harness: demo-harness/ }));
    const names = within(await screen.findByRole("menu", { name: "Switch harness for this chat" })).getAllByRole("menuitemradio").map((option) => option.textContent);
    expect(names.slice(0, 2)).toEqual(["Claude CodeReady", "codexNot found on this PC"]);
  });
});
