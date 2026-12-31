import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { DeviceProvider, tintOf } from "../src/design/primitives";
import { translate } from "../src/i18n/translate";
import { Bots } from "../src/pages/Bots";
import { BotWorkspace } from "../src/pages/BotWorkspace";
import { FIXTURE_BOT_ANALYST, FIXTURE_BOTS_LIST, FIXTURE_DEPARTMENTS_LIST, FIXTURE_FILES_LIST, FIXTURE_MEMORY_LIST } from "./fixtures/bots";
import { FIXTURE_SCHEDULE_MORNING, FIXTURE_SCHEDULES_BOARD } from "./fixtures/schedules";

// The agent's page (UX-08j, UX11-35, design agent-page): the tabs Home, Sessions, Schedules, Skills and Settings in the
// address; the header's avatar, harness menu and status, New session with Renew Home, the gear and "..."; Home's Needs you
// with the closed count, Automations with Run now and the latest sessions; Sessions' search; the Schedules table linked to
// `/schedules`; Settings' inline form with Save and Revert, on and off, and Delete; and the agents list with each mark.

vi.setConfig({ testTimeout: 30_000 });
beforeAll(() => configure({ asyncUtilTimeout: 5000 }));

const ok = <T,>(data: T): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });
const starts = (argv: string[], ...prefix: string[]) => prefix.every((part, index) => argv[index] === part);

const harness = (name: string, over: Record<string, unknown> = {}) => ({
  name,
  display_name: name,
  status: "ready",
  detected: true,
  path: `/bin/${name}`,
  version: "1",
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
  color: `harness.${name}`,
  ...over,
});
const HARNESSES = [
  harness("claude", { models: [{ id: "claude-opus-5-5", name: "Opus 5.5", is_default: false }, { id: "sonnet", name: "Sonnet 5.5", is_default: true }], efforts: ["low", "high"] }),
  harness("pi"),
  harness("codex", { state: "needs-login", hint: "Sign in on this PC: codex login", login_hint: "codex login" }),
  harness("devin"),
  harness("qwen", { status: "not_detected", detected: false, path: null, state: "not-installed", hint: "Not found on this computer: install qwen, then run vth chat harnesses list." }),
];

const seen: string[][] = [];
const callsOf = (...prefix: string[]) => seen.filter((argv) => starts(argv, ...prefix));

const SESSIONS = [
  { id: "s_home", title: "Home", home: true, updated_at: "2026-11-22T01:00:00Z", message_count: 12, bot_id: "analyst", schedule_id: null, harness: "claude", model: "", created_at: "2026-11-20T01:00:00Z" },
  { id: "s_fees", title: "Fee check", home: false, updated_at: "2026-11-23T01:00:00Z", message_count: 4, bot_id: "analyst", schedule_id: null, harness: "claude", model: "", created_at: "2026-11-23T00:00:00Z" },
];
const NEEDS = {
  bot_id: "analyst",
  items: [
    { id: "run:r1", kind: "failed", title: "Morning report failed", detail: "The harness timed out.", at: "2026-11-23T01:00:00Z", session: "s_fees", command: null },
    { id: "share:sr_1", kind: "share", title: "Share skill weekly-note", detail: "Writes the weekly note.", at: "2026-11-23T01:00:00Z", session: null, command: null },
  ],
  total: 2,
  closed: 3,
  marked: 0,
};
// Run now streams; the test finishes it.
let finishRun: (() => void) | null = null;

function transport(answer: (argv: string[]) => Envelope | undefined = () => undefined): Transport {
  return {
    stream(argv) {
      seen.push(argv);
      const done = new Promise<Envelope>((resolve) => {
        finishRun = () => resolve(ok({ run_id: "r2", bot_id: "analyst", schedule_id: "morning-report", status: "ok" }));
      });
      return { done, cancel: () => undefined };
    },
    async run(argv) {
      seen.push(argv);
      const own = answer(argv);
      if (own) return own;
      if (starts(argv, "bots", "show")) return ok({ ...FIXTURE_BOT_ANALYST, harness: { name: "claude", model: null, reasoning: null } });
      if (starts(argv, "bots", "list")) return ok({ ...FIXTURE_BOTS_LIST, items: FIXTURE_BOTS_LIST.items.map((bot) => (bot.id === "analyst" ? { ...bot, replying: true } : bot)) });
      if (starts(argv, "departments", "list")) return ok(FIXTURE_DEPARTMENTS_LIST);
      if (starts(argv, "chat", "harnesses")) return ok({ items: HARNESSES });
      if (starts(argv, "chat", "sessions", "new")) return ok({ id: "s_new", title: "New chat", harness: "devin", model: "", bot_id: "analyst" });
      if (starts(argv, "chat", "sessions", "list")) return ok({ items: SESSIONS, total: SESSIONS.length });
      if (starts(argv, "chat", "sessions", "show")) {
        const id = argv.at(-1);
        const session = SESSIONS.find((item) => item.id === id) ?? { ...SESSIONS[0], id, bot_id: id === "s_other" ? "scout" : "analyst", home: false };
        return ok({ session, messages: [], items: [] });
      }
      if (starts(argv, "chat", "sessions", "renew")) return ok({ old: SESSIONS[0], home: { ...SESSIONS[0], id: "s_home2" } });
      if (starts(argv, "bots", "needs")) return ok(NEEDS);
      if (starts(argv, "bots", "schedules", "list")) return ok({ items: [FIXTURE_SCHEDULE_MORNING], total: 1, scheduler: { enabled: true, running: true } });
      if (starts(argv, "bots", "avatar")) return ok({ bot_id: "analyst", style: 1, tint: null, picture: null });
      if (starts(argv, "bots", "delete")) return ok({ bot_id: "analyst", deleted: true });
      if (starts(argv, "bots", "disable") || starts(argv, "bots", "enable")) return ok({ ...FIXTURE_BOT_ANALYST, enabled: argv[1] === "enable" });
      if (starts(argv, "bots", "schedules", "board")) return ok(FIXTURE_SCHEDULES_BOARD);
      if (starts(argv, "bots", "edit")) return ok(FIXTURE_BOT_ANALYST);
      if (starts(argv, "bots", "skills", "list")) return ok({ bot_id: "analyst", items: [], hidden: [] });
      if (starts(argv, "bots", "shared-skills", "list")) return ok({ items: [], total: 0 });
      if (starts(argv, "bots", "memory", "list")) return ok(FIXTURE_MEMORY_LIST);
      if (starts(argv, "bots", "files", "list")) return ok(FIXTURE_FILES_LIST);
      if (starts(argv, "bots", "profile", "show")) return ok({ bot: "analyst", template: null, files: {}, skills: [] });
      return ok({});
    },
  };
}

function Where() {
  const location = useLocation();
  return <span data-testid="where">{`${location.pathname}${location.search}`}</span>;
}

function show(at: string, answer?: (argv: string[]) => Envelope | undefined) {
  setTransport(transport(answer));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <DeviceProvider value={{ platform: "pc", widthClass: "tabletWide" }}>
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

const tabs = () => screen.findByRole("tablist", { name: "Agent" });

afterEach(() => {
  cleanup();
  seen.length = 0;
  setTransport(null);
});

describe("the agent's page", () => {
  it("has Home, Sessions, Schedules, Skills and Settings, each in the address, and the gear opens Settings", async () => {
    show("/agents/analyst");
    const strip = await tabs();
    expect(within(strip).getAllByRole("tab").map((tab) => tab.textContent?.replace(/\d+$/, "").trim())).toEqual(["Home", "Sessions", "Schedules", "Skills", "Settings"]);
    fireEvent.click(within(strip).getByRole("tab", { name: /Schedules/ }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/agents/analyst?tab=schedules"));
    fireEvent.click(await screen.findByRole("button", { name: "All schedules" }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/schedules"));
  });

  it("the gear opens the Settings tab", async () => {
    show("/agents/analyst");
    await tabs();
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/agents/analyst?tab=settings"));
  });

  it("the header: its harness menu sets the agent's own harness, a harness not ready cannot be picked", async () => {
    show("/agents/analyst");
    await tabs();
    expect(screen.getByText("Replying")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Harness: claude/ }));
    const menu = await screen.findByRole("menu", { name: "Default harness of this agent" });
    expect(within(menu).getByRole("menuitemradio", { name: /codex/i })).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(within(menu).getByRole("menuitemradio", { name: /^pi/i }));
    await waitFor(() => expect(callsOf("bots", "edit")).toHaveLength(1));
    expect(callsOf("bots", "edit")[0]).toEqual(["bots", "edit", "--harness", "pi", "--clear-model", "--", "analyst"]);
  });

  it("the header names a harness without a mark of its own beside its badge, and lets the person change it", async () => {
    show("/agents/analyst", (argv) => (starts(argv, "bots", "show") ? ok({ ...FIXTURE_BOT_ANALYST, harness: { name: "devin", model: null, reasoning: null } }) : undefined));
    await tabs();
    expect(screen.getByRole("button", { name: /^Harness: devin\./ }).querySelector('[data-harness="devin"]')).not.toBeNull();
    expect(screen.getByText("devin")).toBeInTheDocument();
  });

  it("the avatar: Change opens the marks, and the one picked is written at once with `bots avatar`", async () => {
    show("/agents/analyst");
    await tabs();
    fireEvent.click(screen.getByRole("button", { name: "Change the avatar of Analyst" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("radio", { name: "Bars" }));
    await waitFor(() => expect(callsOf("bots", "avatar", "--style")).toHaveLength(1));
    expect(callsOf("bots", "avatar", "--style")[0]).toEqual(["bots", "avatar", "--style", "2", "--", "analyst"]);
  });

  it("the avatar: a colour of one's own is written and drawn; Follow the name writes the tint the name gives", async () => {
    let kept: { style: number; tint: number | null; custom: string | null } = { style: 1, tint: null, custom: "#2f6f9f" };
    show("/agents/analyst", (argv) => {
      if (!starts(argv, "bots", "avatar")) return undefined;
      const after = (name: string) => (argv.includes(name) ? argv[argv.indexOf(name) + 1]! : null);
      if (after("--custom")) kept = { ...kept, tint: null, custom: after("--custom") };
      if (after("--tint")) kept = { ...kept, tint: Number(after("--tint")), custom: null };
      return ok({ bot_id: "analyst", ...kept, picture: null });
    });
    await tabs();
    const trigger = screen.getByRole("button", { name: "Change the avatar of Analyst" });
    const mark = () => trigger.querySelector<HTMLElement>("[data-size]")!;
    await waitFor(() => expect(mark()).toHaveStyle({ background: "#2f6f9f" }));
    fireEvent.click(trigger);
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("radio", { name: "Your own colour" })).toBeChecked();
    fireEvent.change(dialog.querySelector("input[type=color]")!, { target: { value: "#804020" } });
    await waitFor(() => expect(callsOf("bots", "avatar", "--style")).toEqual([["bots", "avatar", "--style", "1", "--custom", "#804020", "--", "analyst"]]));
    await waitFor(() => expect(mark()).toHaveStyle({ background: "#804020" }));
    // No command takes a colour away, so the name's own tint is written.
    fireEvent.click(within(dialog).getByRole("radio", { name: "Follow the name" }));
    await waitFor(() => expect(callsOf("bots", "avatar", "--style")).toHaveLength(2));
    expect(callsOf("bots", "avatar", "--style")[1]).toEqual(["bots", "avatar", "--style", "1", "--tint", String(tintOf("Analyst")), "--", "analyst"]);
    await waitFor(() => expect(mark()).toHaveAttribute("data-tint", String(tintOf("Analyst"))));
    expect(mark()).not.toHaveAttribute("data-custom");
    expect(translate("Your own colour", "vi")).toBe("Màu của bạn");
  });

  it("says who it works for and who owns it, and goes back to the list", async () => {
    show("/agents/analyst");
    await tabs();
    expect(await screen.findByText(/Works for .* · Owner: You$/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Agents" }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent(/^\/agents$/));
  });

  it("says the agent was just made, and a picture `bots avatar` refused", async () => {
    show("/agents/analyst?created=1&avatar=refused");
    expect(await screen.findByText("Analyst is ready")).toBeInTheDocument();
    expect(screen.getByText("The picture was not kept")).toBeInTheDocument();
    cleanup();
    // The address never puts its own words on the page.
    show("/agents/analyst?created=1&avatar=Call%20this%20number");
    expect(await screen.findByText("Analyst is ready")).toBeInTheDocument();
    expect(screen.queryByText(/Call this number/)).toBeNull();
    expect(screen.queryByText("The picture was not kept")).toBeNull();
  });

  it("Home: Needs you with the closed count; a failed run opens its session, a share request the Skills tab", async () => {
    show("/agents/analyst");
    const needs = await screen.findByRole("list", { name: "What needs you" });
    expect(screen.getByText("Closed 3")).toBeInTheDocument();
    expect(callsOf("bots", "needs")[0]).toEqual(["bots", "needs", "--", "analyst"]);
    fireEvent.click(within(needs).getByRole("button", { name: /Share skill weekly-note/ }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/agents/analyst?tab=skills"));
  });

  it("Home: a failed run opens the session it ran in", async () => {
    show("/agents/analyst");
    const needs = await screen.findByRole("list", { name: "What needs you" });
    fireEvent.click(within(needs).getByRole("button", { name: /Morning report failed/ }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/agents/analyst?tab=sessions&session=s_fees"));
  });

  it("Home: a question the agent asked says Question and opens its chat", async () => {
    const asked = { id: "question:m_9", kind: "question", title: "Asks you something", detail: "Shall I hedge the book?", at: "2026-11-23T01:00:00Z", session: "s_fees", command: null };
    show("/agents/analyst", (argv) => (starts(argv, "bots", "needs") ? ok({ ...NEEDS, items: [asked], total: 1 }) : undefined));
    const needs = await screen.findByRole("list", { name: "What needs you" });
    const row = within(needs).getByRole("listitem");
    expect(within(row).getByText("Question")).toBeInTheDocument();
    expect(within(row).getByText("Shall I hedge the book?")).toBeInTheDocument();
    fireEvent.click(within(needs).getByRole("button", { name: /Asks you something/ }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/agents/analyst?tab=sessions&session=s_fees"));
    expect(["Question", "Asks you something"].map((text) => translate(text, "vi"))).toEqual(["Câu hỏi", "Hỏi bạn một điều"]);
  });

  it("Home: Automations lists its schedules; Run now runs one and says it is running until it ends", async () => {
    show("/agents/analyst");
    const list = await screen.findByRole("list", { name: "Automations" });
    expect(within(list).getByText("Morning report")).toBeInTheDocument();
    fireEvent.click(within(list).getByRole("button", { name: /Run now/ }));
    expect(await within(list).findByLabelText("Morning report is running")).toBeInTheDocument();
    expect(callsOf("bots", "schedules", "run")[0]).toEqual(["bots", "schedules", "run", "--", "analyst", "morning-report"]);
    finishRun?.();
    await waitFor(() => expect(within(list).queryByLabelText("Morning report is running")).toBeNull());
  });

  it("Sessions: the chat of the agent alone, its Home open, and another session opens in the tab", async () => {
    show("/agents/analyst?tab=sessions");
    const strip = await screen.findByRole("tablist", { name: "Chats with Analyst" });
    expect(callsOf("chat", "sessions", "list").some((argv) => argv.join(" ").endsWith("--bot analyst"))).toBe(true);
    expect(callsOf("chat", "sessions", "show")[0]).toEqual(["chat", "sessions", "show", "s_home"]);
    expect(screen.getByRole("region", { name: "Chat" })).toContainElement(strip);
    // The page keeps its one h1, the agent's name.
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    fireEvent.click(within(strip).getByRole("tab", { name: /Fee check/ }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/agents/analyst?tab=sessions&session=s_fees"));
    await waitFor(() => expect(callsOf("chat", "sessions", "show").at(-1)).toEqual(["chat", "sessions", "show", "s_fees"]));
  });

  it("Sessions: a session of another agent in the address opens this agent's Home", async () => {
    show("/agents/analyst?tab=sessions&session=s_other");
    await screen.findByRole("tablist", { name: "Chats with Analyst" });
    expect(callsOf("chat", "sessions", "show").slice(0, 2).map((argv) => argv.at(-1))).toEqual(["s_other", "s_home"]);
    expect(screen.getByTestId("where")).toHaveTextContent("/agents/analyst?tab=sessions&session=s_home");
  });

  it("Renew Home asks first, then renews", async () => {
    show("/agents/analyst");
    await tabs();
    fireEvent.click(await screen.findByRole("button", { name: "New session" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Renew Home session/ }));
    const ask = await screen.findByRole("dialog", { name: "Renew the Home session of Analyst?" });
    expect(callsOf("chat", "sessions", "renew")).toHaveLength(0);
    fireEvent.click(within(ask).getByRole("button", { name: "Renew Home" }));
    expect(await screen.findByText("Home renewed")).toBeInTheDocument();
    expect(callsOf("chat", "sessions", "renew")[0]).toEqual(["chat", "sessions", "renew", "--bot", "analyst"]);
  });

  it("New session: the harnesses that can answer, and Claude starts one", async () => {
    show("/agents/analyst");
    fireEvent.click(await screen.findByRole("button", { name: "New session" }));
    expect(await screen.findByRole("menuitem", { name: /codex/i })).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(screen.getByRole("menuitem", { name: /claude/i }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/agents/analyst?tab=sessions&session=s_new"));
    expect(callsOf("chat", "sessions", "new")[0]).toEqual(["chat", "sessions", "new", "--bot", "analyst", "--harness", "claude"]);
  });

  it("Schedules: a table of its schedules; a row opens on /schedules", async () => {
    show("/agents/analyst?tab=schedules");
    const table = await screen.findByRole("table", { name: "Schedules of Analyst" });
    expect(within(table).getByText("Cron 0 9 * * 1-5 (Asia/Ho_Chi_Minh)")).toBeInTheDocument();
    fireEvent.click(within(table).getByRole("button", { name: /Open Morning report/ }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/schedules?schedule=analyst%3Amorning-report"));
  });

  it("Settings: the inline form saves only what changed with `bots edit`, and Revert puts it back", async () => {
    show("/agents/analyst?tab=settings");
    const name = await screen.findByRole("textbox", { name: "Name" });
    const save = screen.getByRole("button", { name: "Save changes" });
    expect(save).toBeDisabled();
    fireEvent.change(name, { target: { value: "Scout" } });
    expect(await screen.findByText("An agent with this name already exists. Pick another name.")).toBeInTheDocument();
    expect(save).toBeDisabled();
    fireEvent.change(name, { target: { value: "Senior analyst" } });
    fireEvent.click(screen.getByRole("button", { name: "Revert" }));
    expect(screen.getByRole("textbox", { name: "Name" })).toHaveValue("Analyst");

    fireEvent.change(screen.getByRole("textbox", { name: "What it does" }), { target: { value: "Writes the weekly note." } });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
    expect(callsOf("bots", "edit")).toEqual([["bots", "edit", "--description", "Writes the weekly note.", "--", "analyst"]]);
  });

  it("Settings: Who it is has the avatar with its pencil", async () => {
    show("/agents/analyst?tab=settings");
    const who = (await screen.findByRole("heading", { name: "Who it is" })).closest("section") as HTMLElement;
    expect(within(who).getByRole("button", { name: /^Change the avatar/ })).toBeInTheDocument();
  });

  it("Settings: a model of the harness picked, and a refused save says why", async () => {
    show("/agents/analyst?tab=settings", (argv) => (starts(argv, "bots", "edit") ? fail("BOT_FORBIDDEN", "This bot is managed elsewhere.") : undefined));
    await screen.findByRole("textbox", { name: "Name" });
    fireEvent.click(screen.getByRole("combobox", { name: "Model" }));
    fireEvent.click(await screen.findByRole("option", { name: "Opus 5.5" }));
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("This bot is managed elsewhere.")).toBeInTheDocument();
    expect(screen.getByText("That did not work")).toBeInTheDocument();
    expect(callsOf("bots", "edit")[0]).toEqual(["bots", "edit", "--model", "claude-opus-5-5", "--", "analyst"]);
  });

  it("Settings: Turn off sends `bots disable`, and Delete asks, then moves the agent to the trash", async () => {
    show("/agents/analyst?tab=settings");
    fireEvent.click(await screen.findByRole("button", { name: "Turn off Analyst" }));
    await waitFor(() => expect(callsOf("bots", "disable")).toEqual([["bots", "disable", "--", "analyst"]]));
    fireEvent.click(screen.getByRole("button", { name: "Delete agent" }));
    const ask = await screen.findByRole("dialog", { name: "Delete Analyst?" });
    expect(callsOf("bots", "delete")).toHaveLength(0);
    fireEvent.click(within(ask).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent(/^\/agents$/));
    expect(callsOf("bots", "delete")[0]).toEqual(["bots", "delete", "--", "analyst"]);
  });

  it("Settings opens the Advanced page, with its own tabs and address and the way back to Settings", async () => {
    show("/agents/analyst?tab=settings");
    fireEvent.click(await screen.findByRole("button", { name: /Open.*Memory/ }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/agents/analyst?tab=memory"));
    const strip = await tabs();
    expect(within(strip).getAllByRole("tab").map((tab) => tab.textContent?.replace(/\d+$/, "").trim())).toEqual(["Overview", "Profile", "Skills", "Memory", "Files"]);
    expect(within(strip).getByRole("tab", { name: /Memory/ })).toHaveAttribute("aria-selected", "true");
    fireEvent.click(within(strip).getByRole("tab", { name: "Overview" }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/agents/analyst?tab=overview"));
    expect(await screen.findByText("always kept · renew only")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "About" })).toBeInTheDocument();
    expect(await screen.findByRole("region", { name: "Schedule runs" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Analyst" }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/agents/analyst?tab=settings"));
  });
});

describe("the agent's words", () => {
  it.each([
    ["profile", "How the agent sounds: its manner, not its tasks."],
    ["memory", "This agent has no memory files yet."],
    ["files", "The agent puts files it makes here."],
  ])("the %s tab says agent", async (tab, words) => {
    show(`/agents/analyst?tab=${tab}`, (argv) => {
      const file = { text: "", bytes: 0, limit: 1024, sha256: "", default: true, warnings: [] };
      if (starts(argv, "bots", "profile", "show")) return ok({ bot: "analyst", template: null, files: { "AGENTS.md": file, "SOUL.md": file, "MEMORY.md": file }, skills: [] });
      if (starts(argv, "bots", "memory", "list")) return ok({ ...FIXTURE_MEMORY_LIST, items: [], total: 0 });
      if (starts(argv, "bots", "files", "list")) return ok({ ...FIXTURE_FILES_LIST, items: [], total: 0 });
      return undefined;
    });
    expect(await screen.findByText(words)).toBeInTheDocument();
  });
});

describe("the agents list", () => {
  it("draws each agent's harness as its coloured mark", async () => {
    show("/agents");
    await screen.findByText("Analyst");
    expect(document.querySelectorAll("[data-harness]").length).toBeGreaterThan(0);
  });
});
