import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type { BotInfo } from "../src/api/bots-types";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { DeviceProvider } from "../src/design/primitives";
import { Bots } from "../src/pages/Bots";
import { BotWorkspace } from "../src/pages/BotWorkspace";
import type { HarnessRow } from "../src/screens/chat/providers";
import { CLAUDE_CODE, fakePlugins, harnessEntry, missingRow, oldRow, row } from "./chat-plugins-fake";
import { FIXTURE_BOT_ANALYST, FIXTURE_FATHER } from "./fixtures/bots";

// The Agents list, an agent's page, New agent and Hire with harnesses that plugins bring (FINAL-7608): one the app has never
// heard of has its own name and the neutral mark, and one whose plugin is gone names the plugin with its Install button.

vi.setConfig({ testTimeout: 30_000 });
beforeAll(() => configure({ asyncUtilTimeout: 5000 }));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const starts = (argv: string[], ...prefix: string[]) => prefix.every((part, index) => argv[index] === part);

const DEMO = row("demo-harness", { display_name: "Demo Harness" });
const GONE = missingRow("claude", "equitysi/claude-code");
const bot = (harness: string | null, over: Partial<BotInfo> = {}): BotInfo => ({ ...FIXTURE_BOT_ANALYST, harness: { name: harness, model: null, reasoning: null }, ...over }) as BotInfo;
const FATHER = { ...FIXTURE_FATHER, replying: false, paused: false, last_spoke_at: null } as BotInfo;
const template = (id: string, role: string, harness: string) => ({ id, version: 1, name: `${role} agent`, description: `Does the ${role} work.`, skills: [], role, department: "research", harness, model: "", head: false, reach: ["data"], avatar: { style: 2, tint: 1 }, available: true, reason: null });

interface Server {
  harnesses: HarnessRow[];
  bots?: BotInfo[];
  templates?: unknown[];
}

const seen: string[][] = [];

function serve({ harnesses, bots = [FATHER, bot("demo-harness")], templates = [] }: Server): Transport {
  return {
    async run(argv) {
      seen.push(argv);
      if (starts(argv, "bots", "show")) return ok(bots.find((one) => one.id === "analyst") ?? bots[0]);
      if (starts(argv, "bots", "list")) return ok({ items: bots, total: bots.length });
      if (starts(argv, "bots", "templates", "list")) return ok({ items: templates, total: templates.length });
      if (starts(argv, "bots", "avatar")) return ok({ bot_id: argv.at(-1), style: 1, tint: null, picture: null });
      if (starts(argv, "bots", "needs")) return ok({ bot_id: "analyst", items: [], total: 0, closed: 0, marked: 0 });
      if (starts(argv, "bots", "schedules")) return ok({ items: [], total: 0, scheduler: { enabled: true, running: true } });
      if (starts(argv, "bots", "profile", "show")) return ok({ bot: "analyst", template: null, files: {}, skills: [] });
      if (starts(argv, "bots", "edit")) return ok(FIXTURE_BOT_ANALYST);
      if (starts(argv, "bots", "create")) return ok({ ...FIXTURE_BOT_ANALYST, id: "new" });
      if (starts(argv, "chat", "harnesses")) return ok({ items: harnesses });
      return ok({ items: [], total: 0 });
    },
    stream: () => ({ done: Promise.resolve(ok({})), cancel: () => undefined }),
  };
}

function Where() {
  const location = useLocation();
  return <span data-testid="where">{`${location.pathname}${location.search}`}</span>;
}

function open(server: Server, at: string, platform: "pc" | "app" = "pc") {
  setTransport(serve(server));
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <DeviceProvider value={{ platform, widthClass: platform === "pc" ? "tabletWide" : "phone" }}>
        <MemoryRouter initialEntries={[at]}>
          <Routes>
            <Route path="/agents" element={<Bots />} />
            <Route path="/agents/:id" element={<BotWorkspace />} />
            <Route path="*" element={<span>elsewhere</span>} />
          </Routes>
          <Where />
        </MemoryRouter>
      </DeviceProvider>
    </QueryClientProvider>,
  );
}

const where = () => screen.getByTestId("where").textContent;
const REVIEW = "/plugins?change=install:equitysi.claude-code@1.2.0";

beforeEach(() => {
  seen.length = 0;
  localStorage.clear();
  fakePlugins();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  setTransport(null);
});

describe("an agent on a harness the app does not know", () => {
  it("has that harness's name and the neutral mark in the list", async () => {
    open({ harnesses: [DEMO, row("claude", { display_name: "Claude Code" })] }, "/agents");
    const line = (await screen.findByText("Demo Harness")).closest('tr, [role="row"]') as HTMLElement;
    expect(line).toHaveTextContent(FIXTURE_BOT_ANALYST.name);
    expect(line).not.toHaveTextContent("Claude");
    expect(line.querySelector('[data-harness="none"]')).toHaveAttribute("data-initials", "DE");
  });

  it("has it on its page and among the harnesses of its settings", async () => {
    open({ harnesses: [DEMO, row("claude", { display_name: "Claude Code" })] }, "/agents/analyst?tab=settings");
    expect(await screen.findByRole("button", { name: "Harness: Demo Harness. Default harness of this agent" })).toBeInTheDocument();
    const answers = (await screen.findByText("How it answers")).closest("section") as HTMLElement;
    const trigger = within(answers).getByRole("button", { name: /Harness.*Demo Harness/ });
    fireEvent.click(trigger);
    const options = within(screen.getByRole("listbox", { name: "Harness" })).getAllByRole("option").map((option) => option.textContent);
    expect(options.slice(-2)).toEqual([expect.stringContaining("Claude Code"), expect.stringContaining("Demo Harness")]);
    expect(screen.queryByText(/needs the plugin/)).toBeNull();
  });

  it("keeps its own word when no row lists it, as with a vth from before the harness plugins", async () => {
    open({ harnesses: [oldRow("claude"), oldRow("codex")] }, "/agents/analyst");
    expect(await screen.findByRole("button", { name: "Harness: demo-harness. Default harness of this agent" })).toBeInTheDocument();
    expect(screen.queryByText(/needs the plugin/)).toBeNull();
  });
});

describe("an agent whose plugin is not here", () => {
  it.each(["pc", "app"] as const)("says so on its page (%s)", async (platform) => {
    open({ harnesses: [GONE, DEMO], bots: [FATHER, bot("claude")] }, "/agents/analyst", platform);
    expect(await screen.findByText("This agent needs the plugin Claude Code")).toBeInTheDocument();
    expect(screen.getByText("Until then it cannot answer. Its chats and files stay here.")).toBeInTheDocument();
    if (platform === "app") {
      expect(screen.queryByRole("button", { name: /^Install/ })).toBeNull();
      return;
    }
    fireEvent.click(await screen.findByRole("button", { name: "Install Claude Code" }));
    expect(where()).toBe(REVIEW);
  });

  it("is a template's too: the harness of the template is said, never another's", async () => {
    const templates = [template("quant", "Quant", "claude"), template("risk", "Risk", "demo-harness")];
    open({ harnesses: [GONE, DEMO], bots: [FATHER], templates }, "/agents");
    fireEvent.click(await screen.findByRole("button", { name: "Hire the whole team" }));
    const dialog = await screen.findByRole("dialog", { name: "Hire 2 agents" });
    expect(await within(dialog).findByText("This agent needs the plugin Claude Code")).toBeInTheDocument();
    expect(within(dialog).getByText(/Demo Harness/)).toBeInTheDocument();
    fireEvent.click(await within(dialog).findByRole("button", { name: "Install Claude Code" }));
    expect(where()).toBe(REVIEW);
    expect(seen.filter((argv) => starts(argv, "bots", "create"))).toEqual([]);
  });

  it("names the plugin of every harness the hired agents miss", async () => {
    fakePlugins({ entries: [CLAUDE_CODE, harnessEntry("equitysi.codex", "Codex", { latest: "2.0.0" })] });
    const templates = [template("a", "A", "claude"), template("b", "B", "claude"), template("c", "C", "codex")];
    open({ harnesses: [GONE, missingRow("codex", "equitysi/codex")], bots: [FATHER], templates }, "/agents");
    fireEvent.click(await screen.findByRole("button", { name: "Hire the whole team" }));
    expect(await screen.findByText("These agents need the plugin Claude Code")).toBeInTheDocument();
    expect(await screen.findByText("This agent needs the plugin Codex")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Install Codex" })).toBeInTheDocument();
  });

  it("and one whose saved harness is the default says nothing of a plugin", async () => {
    open({ harnesses: [GONE, DEMO], bots: [FATHER, bot(null)] }, "/agents/analyst");
    await screen.findByRole("tablist", { name: "Agent" });
    await waitFor(() => expect(seen.some((argv) => starts(argv, "chat", "harnesses"))).toBe(true));
    expect(screen.queryByText(/needs the plugin/)).toBeNull();
  });
});
