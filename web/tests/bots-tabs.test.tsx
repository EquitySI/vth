import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { DockSession } from "../src/api/dock-types";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { DeviceProvider } from "../src/design/primitives";
import { BotWorkspace } from "../src/pages/BotWorkspace";
import { NewChats } from "../src/screens/bot-detail/NewChats";
import {
  FIXTURE_BOT_ANALYST,
  FIXTURE_BOT_HELPER,
  FIXTURE_BOTS_LIST,
  FIXTURE_DEPARTMENTS_LIST,
  FIXTURE_FATHER,
  FIXTURE_FILES_LIST,
  FIXTURE_MEMORY_LIST,
} from "./fixtures/bots";
import { FIXTURE_SCHEDULES_BOARD } from "./fixtures/schedules";

// The bot workspace (Spec 16 section 18.22, Spec 39 section 8, UX11-35): the design's page over `bots show`, `bots profile
// show`, the memory and files commands and the bot's runs. Each editor loads and saves through its command as built.

const ok = <T,>(data: T): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });
const starts = (argv: string[], ...prefix: string[]) => prefix.every((part, index) => argv[index] === part);

const SHA = { agents: "a".repeat(64), soul: "b".repeat(64), memory: "c".repeat(64) };
const PROFILE = {
  bot: "analyst",
  template: "quant-researcher",
  files: {
    "AGENTS.md": { text: "# Analyst\nReads the runs.", bytes: 24, sha256: SHA.agents, default: false },
    "SOUL.md": { text: "Dry and exact.", bytes: 14, sha256: SHA.soul, default: false },
    "MEMORY.md": { text: "# Memory\n- 2026-11-20: likes momentum", bytes: 36, sha256: SHA.memory, default: false },
  },
  skills: [
    { name: "weekly-report", description: "Write the weekly report.", source: "own", path: ".agents/skills/weekly-report/SKILL.md" },
    { name: "schedules", description: "How to use schedules.", source: "builtin", path: ".vt/skills/schedules/SKILL.md" },
  ],
};
const SKILLS_LIST = {
  bot_id: "analyst",
  items: [
    { name: "weekly-report", description: "Write the weekly report.", bytes: 100, sha256: "d".repeat(64), updated_at: "2026-11-22T05:00:00Z", valid: true, problem: null, source: "own", path: ".agents/skills/weekly-report/SKILL.md" },
    { name: "broken", description: "", bytes: 10, sha256: "e".repeat(64), updated_at: "2026-11-22T05:00:00Z", valid: false, problem: "name is missing", source: "own", path: ".agents/skills/broken/SKILL.md" },
  ],
};
const session = (id: string, title: string, over: Partial<DockSession> = {}): DockSession => ({
  id,
  harness: "claude",
  model: "sonnet",
  reasoning: null,
  conversation_id: null,
  title,
  created_at: "2026-11-23T01:00:00Z",
  updated_at: "2026-11-23T01:30:00Z",
  message_count: 3,
  bot_id: "analyst",
  schedule_id: null,
  home: false,
  home_until: null,
  ...over,
});
const SESSIONS = [
  session("s_new", "Weekly digest run", { updated_at: "2026-11-23T02:00:00Z", schedule_id: "weekly-digest" }),
  session("s_home", "Home", { home: true, updated_at: "2026-11-22T01:00:00Z", message_count: 12 }),
  session("s_old", "Old thoughts", { updated_at: "2026-11-20T01:00:00Z" }),
];
const MEMORY_FILES = {
  ...FIXTURE_MEMORY_LIST,
  items: [
    { file: "MEMORY.md", bytes: 36, sha256: SHA.memory, updated_at: "2026-11-22T05:00:00Z" },
    { file: "notes.md", bytes: 2048, sha256: "f".repeat(64), updated_at: "2026-11-21T05:00:00Z" },
  ],
  total_bytes: 2084,
};
const FILES_ROOT = {
  ...FIXTURE_FILES_LIST,
  items: [
    { name: "reports", path: "reports", type: "dir", bytes: null, updated_at: "2026-11-22T05:00:00Z" },
    { name: "notes.txt", path: "notes.txt", type: "file", bytes: 42, updated_at: "2026-11-22T05:00:00Z" },
  ],
};
const FILES_REPORTS = { ...FIXTURE_FILES_LIST, path: "reports", items: [{ name: "q4.csv", path: "reports/q4.csv", type: "file", bytes: 900, updated_at: "2026-11-22T06:00:00Z" }] };

const seen: { argv: string[]; stdin?: string | undefined }[] = [];
const callsOf = (...prefix: string[]) => seen.filter((call) => starts(call.argv, ...prefix));

interface Options {
  bot?: typeof FIXTURE_BOT_ANALYST;
  /** Answers a call itself; return undefined to fall through to the fixtures. */
  answer?: (argv: string[], stdin?: string) => Envelope | Promise<Envelope> | undefined;
}

function fixtureAnswer(argv: string[], options: Options): Envelope {
  const bot = options.bot ?? FIXTURE_BOT_ANALYST;
  if (starts(argv, "bots", "show")) return ok({ ...bot, template: "quant-researcher" });
  if (starts(argv, "bots", "list")) return ok(FIXTURE_BOTS_LIST);
  if (starts(argv, "departments", "list")) return ok(FIXTURE_DEPARTMENTS_LIST);
  if (starts(argv, "chat", "sessions", "list")) return ok({ items: SESSIONS, total: SESSIONS.length });
  if (starts(argv, "bots", "memory", "list")) return ok(MEMORY_FILES);
  if (starts(argv, "bots", "profile", "show")) return ok(PROFILE);
  if (starts(argv, "bots", "skills", "list")) return ok(SKILLS_LIST);
  if (starts(argv, "bots", "memory", "show")) {
    const file = argv.at(-1);
    return ok({ bot_id: "analyst", file, text: file === "notes.md" ? "Remember the Q4 close." : PROFILE.files["MEMORY.md"].text, bytes: 36, sha256: SHA.memory, updated_at: "2026-11-22T05:00:00Z" });
  }
  if (starts(argv, "bots", "files", "list")) return ok(argv.includes("reports") ? FILES_REPORTS : FILES_ROOT);
  if (starts(argv, "bots", "schedules", "board")) return ok(FIXTURE_SCHEDULES_BOARD);
  if (starts(argv, "bots", "agent", "set") || starts(argv, "bots", "soul", "set") || starts(argv, "bots", "memory", "set")) {
    return ok({ bot_id: "analyst", bytes: 1, sha256: "9".repeat(64), updated_at: "2026-11-23T03:00:00Z" });
  }
  if (starts(argv, "bots", "edit")) return ok({ ...bot, name: "Renamed" });
  if (starts(argv, "bots", "enable") || starts(argv, "bots", "disable")) return ok({ ...bot, enabled: argv[1] === "enable" });
  if (starts(argv, "chat", "harnesses")) return ok({ items: [{ name: "claude", display_name: "Claude", status: "ready", detected: true, path: null, version: null, enabled: true, default_model: "", extra_args: [] }] });
  return ok({});
}

function transport(options: Options): Transport {
  return {
    async run(argv, stdin) {
      seen.push({ argv, stdin });
      const own = options.answer?.(argv, stdin);
      if (own !== undefined) return own;
      return fixtureAnswer(argv, options);
    },
    stream() {
      throw new Error("no stream");
    },
  };
}

function Probe() {
  const location = useLocation();
  return <span data-testid="location">{`${location.pathname}${location.search}`}</span>;
}

function renderWorkspace(initial = "/agents/analyst", options: Options = {}, device: "pc" | "phone" | "tablet" = "pc") {
  setTransport(transport(options));
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const invalidate = vi.spyOn(queryClient, "invalidateQueries");
  render(
    <QueryClientProvider client={queryClient}>
      <DeviceProvider value={device === "pc" ? { platform: "pc", widthClass: "tabletWide" } : { platform: "app", widthClass: device }}>
        <MemoryRouter initialEntries={[initial]}>
          <Routes>
            <Route path="/agents/:id" element={<BotWorkspace />} />
            <Route path="*" element={<span>elsewhere</span>} />
          </Routes>
          <Probe />
        </MemoryRouter>
      </DeviceProvider>
    </QueryClientProvider>,
  );
  return { invalidate };
}

const loaded = () => screen.findByRole("heading", { name: "Analyst", level: 1 });

// The settings popup of the Advanced page: opened from Profile, Edit; `general` moves to its General tab.
async function openSettings(name = "Analyst", general = false) {
  await screen.findByRole("heading", { name, level: 1 });
  const edit = (await screen.findAllByRole("button", { name: /^Edit/ }))[0]!;
  fireEvent.click(edit);
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByRole("heading", { name: `Settings of ${name}` })).toBeInTheDocument();
  if (general) {
    fireEvent.click(await within(dialog).findByRole("tab", { name: "General" }));
    await within(dialog).findByLabelText("Description");
  } else {
    await within(dialog).findByRole("textbox", { name: /AGENTS\.md|SOUL\.md|MEMORY\.md/ });
  }
  return dialog;
}

/** The "..." menu beside the title: Turn off or Turn on. */
async function turn(word: "Turn off" | "Turn on") {
  fireEvent.click(await screen.findByRole("button", { name: "More" }));
  fireEvent.click(await screen.findByRole("menuitem", { name: new RegExp(word) }));
}

afterEach(() => {
  cleanup();
  seen.length = 0;
  setTransport(null);
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("a chat added while the page is open", () => {
  it("is named with its agent", () => {
    render(<NewChats changes={[{ name: "Analyst", title: "Fees of May", at: "s_9" }]} />);
    expect(screen.getByText("Analyst has a new chat")).toBeInTheDocument();
    expect(screen.getByText(/^Fees of May\./)).toBeInTheDocument();
  });
});

describe("the workspace's first read", () => {
  it("draws the bot as a detail part with its name, then the page", async () => {
    renderWorkspace("/agents/analyst", { answer: (argv) => (starts(argv, "bots", "show") ? new Promise<Envelope>((resolve) => setTimeout(() => resolve(fixtureAnswer(argv, {})), 50)) : undefined) });
    const part = screen.getByLabelText("Loading the agent");
    expect(part).toHaveAttribute("role", "status");
    expect(part).toHaveAttribute("data-shape", "detail");
    await loaded();
    expect(screen.queryByLabelText("Loading the agent")).not.toBeInTheDocument();
  });

  it("draws the profile and a memory file as text parts, and the files as a table part", async () => {
    const profile = renderWorkspace("/agents/analyst?tab=profile", { answer: (argv) => (starts(argv, "bots", "profile") ? new Promise<Envelope>((resolve) => setTimeout(() => resolve(fixtureAnswer(argv, {})), 80)) : undefined) });
    expect(await screen.findByLabelText("Loading the profile")).toHaveAttribute("data-shape", "text");
    expect(await screen.findByRole("heading", { name: "AGENTS.md" })).toBeInTheDocument();
    expect(profile.invalidate).not.toHaveBeenCalled();
    cleanup();
    setTransport(null);

    renderWorkspace("/agents/analyst?tab=memory&file=notes.md", {
      answer: (argv) => (starts(argv, "bots", "memory", "show") ? new Promise<Envelope>((resolve) => setTimeout(() => resolve(fixtureAnswer(argv, {})), 80)) : undefined),
    });
    expect(await screen.findByLabelText("Loading notes.md")).toHaveAttribute("data-shape", "text");
    expect(await screen.findByText("Remember the Q4 close.")).toBeInTheDocument();
    cleanup();
    setTransport(null);

    renderWorkspace("/agents/analyst?tab=files", { answer: (argv) => (starts(argv, "bots", "files") ? new Promise<Envelope>((resolve) => setTimeout(() => resolve(fixtureAnswer(argv, {})), 80)) : undefined) });
    expect(await screen.findByLabelText("Loading the files")).toHaveAttribute("data-shape", "table");
    expect(await screen.findByRole("table", { name: "Files" })).toBeInTheDocument();
  });

  it("shows the refusal with Try again when the bot does not load", async () => {
    let failing = true;
    renderWorkspace("/agents/ghost", { answer: (argv) => (starts(argv, "bots", "show") && failing ? fail("CONFIG_ERROR", "bot 'ghost' does not exist") : undefined) });
    expect(await screen.findByText("The agent did not load")).toBeInTheDocument();
    expect(screen.getByText("bot 'ghost' does not exist")).toBeInTheDocument();
    failing = false;
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await loaded();
  });
});

describe("Home and the runs", () => {
  it("lists the latest sessions, the newest first, and opens one in the Sessions tab", async () => {
    renderWorkspace();
    await loaded();
    const latest = await screen.findByRole("list", { name: "Latest sessions" });
    const titles = within(latest).getAllByRole("listitem").map((item) => within(item).getAllByText(/^(Home|Weekly digest run|Old thoughts)$/)[0]?.textContent);
    expect(titles).toEqual(["Weekly digest run", "Home", "Old thoughts"]);
    expect(within(latest).getByText("Scheduled")).toBeInTheDocument();
    expect(callsOf("chat", "sessions", "list")[0]?.argv).toEqual(["chat", "sessions", "list", "--bot", "analyst", "--limit", "100"]);

    fireEvent.click(within(latest).getByRole("button", { name: /Weekly digest run/ }));
    expect(screen.getByTestId("location")).toHaveTextContent("/agents/analyst?tab=sessions&session=s_new");
  });

  it("lists the bot's latest runs under its schedules, from the board of the last 7 days, each opening its chat", async () => {
    renderWorkspace("/agents/analyst?tab=schedules");
    const table = await screen.findByRole("region", { name: "Schedule runs" });
    expect(callsOf("bots", "schedules", "board")[0]?.argv).toEqual(["bots", "schedules", "board", "--range", "7d", "--bot", "analyst"]);
    expect(within(table).getByText("Weekly digest")).toBeInTheDocument();
    expect(within(table).getByText("OK")).toBeInTheDocument();
    expect(within(table).getByText("Failed")).toBeInTheDocument();

    // A run opens the chat it started.
    fireEvent.click(within(table).getAllByRole("button", { name: /^Open chat of Weekly digest/ })[0]!);
    expect(screen.getByTestId("location")).toHaveTextContent("/agents/analyst?tab=sessions&session=s_5d6e7f80");
  });

  it("links to every run and schedule of the bot", async () => {
    renderWorkspace("/agents/analyst?tab=schedules");
    fireEvent.click(await screen.findByRole("button", { name: "All runs and schedules" }));
    expect(screen.getByTestId("location")).toHaveTextContent("/schedules/runs?range=7d&bot=analyst");
  });

  it("loads the runs on their own: a refused board does not touch the page", async () => {
    renderWorkspace("/agents/analyst?tab=schedules", { answer: (argv) => (starts(argv, "bots", "schedules", "board") ? fail("SCHEDULE_INVALID", "the board is busy") : undefined) });
    expect(await screen.findByText("The runs did not load")).toBeInTheDocument();
    expect(screen.getByText("the board is busy")).toBeInTheDocument();
    expect(screen.getByRole("tablist", { name: "Agent" })).toBeInTheDocument();
  });

  it("says who the bot is: its department and its harness and model, with no id in the title", async () => {
    renderWorkspace();
    await loaded();
    expect(await screen.findByText(/^Research \(head\) · Works for .* · Owner: You$/)).toBeInTheDocument();
    expect(await screen.findByText("sonnet")).toBeInTheDocument();
    expect(screen.queryByText("@analyst")).not.toBeInTheDocument();
  });

  it("shows how full the memory is and warns over its limit", async () => {
    renderWorkspace("/agents/analyst?tab=memory", { bot: { ...FIXTURE_BOT_ANALYST, stats: { ...FIXTURE_BOT_ANALYST.stats, memory_bytes: 1_200_000, over_limit: true } } });
    expect(await screen.findByText("Memory is over its limit")).toBeInTheDocument();
  });
});

describe("the addresses of today", () => {
  it("opens a chat of the agent in its Sessions tab from ?tab=chat&session=", async () => {
    renderWorkspace("/agents/analyst?tab=chat&session=s_old");
    await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent("/agents/analyst?tab=sessions&session=s_old"));
  });

  it.each([
    ["/agents/analyst?tab=chat", "/agents/analyst?tab=sessions"],
    ["/agents/analyst?tab=overview", "/agents/analyst?tab=overview"],
    ["/agents/analyst?tab=instructions", "/agents/analyst?tab=profile"],
    ["/agents/analyst?tab=settings", "/agents/analyst?tab=settings"],
    ["/agents/analyst?tab=schedules", "/agents/analyst?tab=schedules"],
    ["/agents/analyst?tab=sessions", "/agents/analyst?tab=sessions"],
    ["/agents/analyst?tab=activity", "/agents/analyst"],
    ["/agents/analyst?tab=skills", "/agents/analyst?tab=skills"],
    ["/agents/analyst?tab=memory", "/agents/analyst?tab=memory"],
    ["/agents/analyst?tab=files", "/agents/analyst?tab=files"],
  ])("%s lands on %s", async (from, to) => {
    renderWorkspace(from);
    await loaded();
    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe(to));
  });

  it("keeps the tab, the memory file and the folder in the address", async () => {
    renderWorkspace("/agents/analyst?tab=files");
    await screen.findByRole("table", { name: "Files" });
    fireEvent.click(screen.getByRole("button", { name: "reports folder" }));
    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/agents/analyst?tab=files&folder=reports"), { timeout: 2000 });
    expect(await screen.findByText("q4.csv")).toBeInTheDocument();
    expect(callsOf("bots", "files", "list").at(-1)?.argv).toEqual(["bots", "files", "list", "--path", "reports", "--", "analyst"]);
  });
});

describe("the profile, skills, memory and files tabs", () => {
  it("shows AGENTS.md and SOUL.md and the memory the bot holds", async () => {
    renderWorkspace("/agents/analyst?tab=profile");
    expect(await screen.findByRole("heading", { name: "SOUL.md" })).toBeInTheDocument();
    expect(screen.getByText(/Reads the runs\./)).toBeInTheDocument();
    expect(screen.getByText("Dry and exact.")).toBeInTheDocument();
  });

  it("lists the skills of `bots skills list` with where each comes from, and the one that does not parse with its problem", async () => {
    renderWorkspace("/agents/analyst?tab=skills");
    const list = await screen.findByRole("list", { name: "Skills" });
    expect(within(list).getByText("weekly-report")).toBeInTheDocument();
    expect(within(list).getAllByText("Own")).toHaveLength(2);
    expect(within(list).getByText("Invalid")).toBeInTheDocument();
    expect(within(list).getByText("Not used: name is missing")).toBeInTheDocument();
    expect(screen.getByText("One skill is not valid")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Own 2" })).toBeInTheDocument();
  });

  it("reads a memory file when it is picked, and keeps the picked one in the address", async () => {
    renderWorkspace("/agents/analyst?tab=memory");
    const files = await screen.findByRole("list", { name: "Memory files" });
    expect(await screen.findByText(/likes momentum/)).toBeInTheDocument();
    fireEvent.click(within(files).getByRole("button", { name: /notes\.md/ }));
    expect(await screen.findByText("Remember the Q4 close.")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/agents/analyst?tab=memory&file=notes.md"), { timeout: 2000 });
    expect(callsOf("bots", "memory", "show").map((call) => call.argv.at(-1))).toEqual(["MEMORY.md", "notes.md"]);
  });
});

describe("the settings popup: each editor loads and saves through its command", () => {
  it("sends nothing for an untouched form: Save stays off", async () => {
    renderWorkspace("/agents/analyst?tab=profile");
    const dialog = await openSettings();
    expect(within(dialog).getByRole("button", { name: "Save" })).toBeDisabled();
    expect(callsOf("bots", "agent", "set")).toHaveLength(0);
  });

  it("writes AGENTS.md with `bots agent set --if-match` and the typed text, and nothing else", async () => {
    const { invalidate } = renderWorkspace("/agents/analyst?tab=profile");
    const dialog = await openSettings();
    fireEvent.click(within(dialog).getByRole("tab", { name: "AGENTS.md" }));
    fireEvent.change(within(dialog).getByRole("textbox", { name: "AGENTS.md" }), { target: { value: "# Analyst\nReads the runs.\nAnswer in one paragraph." } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    await waitFor(() => expect(callsOf("bots", "agent", "set")).toHaveLength(1));
    const call = callsOf("bots", "agent", "set")[0]!;
    expect(call.argv).toEqual(["bots", "agent", "set", "--if-match", SHA.agents, "--", "analyst", "-"]);
    expect(call.stdin).toBe("# Analyst\nReads the runs.\nAnswer in one paragraph.");
    expect(callsOf("bots", "soul", "set")).toHaveLength(0);
    expect(callsOf("bots", "memory", "set")).toHaveLength(0);
    expect(callsOf("bots", "edit")).toHaveLength(0);
    // The popup closes, and the other lists of bots read again.
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["bots"] });
  });

  it("writes SOUL.md and MEMORY.md with their own commands, each with the digest it was loaded with", async () => {
    renderWorkspace("/agents/analyst?tab=profile");
    const dialog = await openSettings();
    fireEvent.click(within(dialog).getByRole("tab", { name: "SOUL.md" }));
    fireEvent.change(within(dialog).getByRole("textbox", { name: "SOUL.md" }), { target: { value: "Warm and brief." } });
    fireEvent.click(within(dialog).getByRole("tab", { name: "MEMORY.md" }));
    fireEvent.change(within(dialog).getByRole("textbox", { name: "MEMORY.md" }), { target: { value: "# Memory\n- 2026-11-23: asked for brevity" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    await waitFor(() => expect(callsOf("bots", "soul", "set")).toHaveLength(1));
    await waitFor(() => expect(callsOf("bots", "memory", "set")).toHaveLength(1));
    expect(callsOf("bots", "soul", "set")[0]).toMatchObject({ argv: ["bots", "soul", "set", "--if-match", SHA.soul, "--", "analyst", "-"], stdin: "Warm and brief." });
    expect(callsOf("bots", "memory", "set")[0]).toMatchObject({
      argv: ["bots", "memory", "set", "--if-match", SHA.memory, "--", "analyst", "MEMORY.md", "-"],
      stdin: "# Memory\n- 2026-11-23: asked for brevity",
    });
    expect(callsOf("bots", "agent", "set")).toHaveLength(0);
  });

  it("edits the general fields with `bots edit`, only the ones that changed, and names no id", async () => {
    renderWorkspace("/agents/analyst?tab=profile");
    const dialog = await openSettings("Analyst", true);
    expect(within(dialog).getByLabelText("Name")).toHaveValue("Analyst");
    fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "Senior analyst" } });
    fireEvent.change(within(dialog).getByLabelText("Model"), { target: { value: "opus" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    await waitFor(() => expect(callsOf("bots", "edit")).toHaveLength(1));
    expect(callsOf("bots", "edit")[0]!.argv).toEqual(["bots", "edit", "--name", "Senior analyst", "--model", "opus", "--", "analyst"]);
    expect(callsOf("bots", "agent", "set")).toHaveLength(0);
  });

  it("writes once for a double press on Save, and the button says it is saving", async () => {
    renderWorkspace("/agents/analyst?tab=profile", { answer: (argv) => (starts(argv, "bots", "soul", "set") ? new Promise<Envelope>((resolve) => setTimeout(() => resolve(fixtureAnswer(argv, {})), 120)) : undefined) });
    const dialog = await openSettings();
    fireEvent.click(within(dialog).getByRole("tab", { name: "SOUL.md" }));
    fireEvent.change(within(dialog).getByRole("textbox", { name: "SOUL.md" }), { target: { value: "Short." } });
    const save = within(dialog).getByRole("button", { name: "Save" });

    fireEvent.click(save);
    await waitFor(() => expect(save).toHaveAttribute("aria-busy", "true"));
    fireEvent.click(save);
    fireEvent.click(save);

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(callsOf("bots", "soul", "set")).toHaveLength(1);
  });

  it("shows a conflict on its tab, writes the other files, and overwrites only on a click", async () => {
    let conflict = true;
    renderWorkspace("/agents/analyst?tab=profile", {
      answer: (argv) => {
        if (starts(argv, "bots", "agent", "set") && conflict && argv.includes("--if-match")) return fail("BOT_CONFLICT", "AGENTS.md changed");
        return undefined;
      },
    });
    const dialog = await openSettings();
    fireEvent.click(within(dialog).getByRole("tab", { name: "AGENTS.md" }));
    fireEvent.change(within(dialog).getByRole("textbox", { name: "AGENTS.md" }), { target: { value: "Mine." } });
    fireEvent.click(within(dialog).getByRole("tab", { name: "SOUL.md" }));
    fireEvent.change(within(dialog).getByRole("textbox", { name: "SOUL.md" }), { target: { value: "Also mine." } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    await waitFor(() => expect(callsOf("bots", "soul", "set")).toHaveLength(1));
    fireEvent.click(within(dialog).getByRole("tab", { name: "AGENTS.md" }));
    expect(await within(dialog).findByText(/AGENTS\.md changed on disk since you opened it/)).toBeInTheDocument();
    expect(callsOf("bots", "agent", "set")).toHaveLength(1);

    conflict = false;
    fireEvent.click(within(dialog).getByRole("button", { name: "Overwrite" }));
    await waitFor(() => expect(callsOf("bots", "agent", "set")).toHaveLength(2));
    expect(callsOf("bots", "agent", "set")[1]!.argv).toEqual(["bots", "agent", "set", "--", "analyst", "-"]);
    expect(callsOf("bots", "agent", "set")[1]!.stdin).toBe("Mine.");
  });

  it("shows what the command refused and keeps what was typed", async () => {
    renderWorkspace("/agents/analyst?tab=profile", { answer: (argv) => (starts(argv, "bots", "soul", "set") ? fail("BOT_FORBIDDEN", "SOUL.md is a link") : undefined) });
    const dialog = await openSettings();
    fireEvent.click(within(dialog).getByRole("tab", { name: "SOUL.md" }));
    fireEvent.change(within(dialog).getByRole("textbox", { name: "SOUL.md" }), { target: { value: "Typed." } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    expect(await within(dialog).findByText(/SOUL\.md is a link/)).toBeInTheDocument();
    expect(within(dialog).getByRole("textbox", { name: "SOUL.md" })).toHaveValue("Typed.");
  });

  it("holds the chief's general fields fixed and offers it no Turn off or Delete", async () => {
    renderWorkspace("/agents/father?tab=profile", { bot: FIXTURE_FATHER as typeof FIXTURE_BOT_ANALYST });
    await screen.findByRole("heading", { name: "Father", level: 1 });
    expect(screen.queryByRole("button", { name: "More" })).not.toBeInTheDocument();
    const dialog = await openSettings("Father", true);
    expect(screen.queryByRole("button", { name: /^Turn off/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete agent" })).not.toBeInTheDocument();
    expect(within(dialog).getByLabelText("Name")).toHaveAttribute("readonly");
    expect(within(dialog).getByLabelText("Description")).toHaveAttribute("readonly");
  });

  it("opens on the file the Profile tab was asked to edit", async () => {
    renderWorkspace("/agents/analyst?tab=profile");
    await loaded();
    await screen.findByText("Dry and exact.");
    fireEvent.click(screen.getAllByRole("button", { name: /^Edit/ })[0]!);
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("heading", { name: "Settings of Analyst" })).toBeInTheDocument();
    expect(within(dialog).getByRole("tab", { name: /AGENTS|SOUL|MEMORY/, selected: true })).toBeInTheDocument();

    fireEvent.click(within(dialog).getByText("Close"));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });
});

describe("Turn off and Turn on", () => {
  it("turns the bot off with `bots disable` from the More menu, and reads the page again", async () => {
    let enabled = true;
    const { invalidate } = renderWorkspace("/agents/analyst", {
      answer: (argv) => {
        if (starts(argv, "bots", "disable")) {
          enabled = false;
          return new Promise<Envelope>((resolve) => setTimeout(() => resolve(ok({ ...FIXTURE_BOT_ANALYST, enabled: false })), 100));
        }
        if (starts(argv, "bots", "show")) return ok({ ...FIXTURE_BOT_ANALYST, enabled, template: null });
        return undefined;
      },
    });
    await loaded();
    await turn("Turn off");

    expect(await screen.findByText("Analyst is off")).toBeInTheDocument();
    expect(callsOf("bots", "disable")).toHaveLength(1);
    expect(callsOf("bots", "disable")[0]!.argv).toEqual(["bots", "disable", "--", "analyst"]);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["bots"] });
    // No new session until it is on again.
    expect(screen.getByRole("button", { name: "New session" })).toBeDisabled();
  });

  it("turns on a bot that is off with `bots enable`, and shows what a refusal said", async () => {
    let refuse = true;
    renderWorkspace("/agents/helper", {
      bot: FIXTURE_BOT_HELPER,
      answer: (argv) => (starts(argv, "bots", "enable") && refuse ? fail("BOT_FORBIDDEN", "the harness is not ready") : undefined),
    });
    const off = await screen.findByText("Helper is off");
    fireEvent.click(within(off.closest("[role=status], section, div") as HTMLElement).getByRole("button", { name: "Turn on" }));
    expect(await screen.findByText("the harness is not ready")).toBeInTheDocument();

    refuse = false;
    await turn("Turn on");
    await waitFor(() => expect(callsOf("bots", "enable")).toHaveLength(2));
  });
});

describe("reading again", () => {
  it("keeps the page on a second read and says Updating when it is slow", async () => {
    let shows = 0;
    renderWorkspace("/agents/analyst", {
      answer: (argv) => {
        if (starts(argv, "bots", "show")) {
          shows += 1;
          if (shows > 1) return new Promise<Envelope>((resolve) => setTimeout(() => resolve(fixtureAnswer(argv, {})), 700));
        }
        return undefined;
      },
    });
    await loaded();
    await turn("Turn off");

    // The old page stays while the answer is on the way: no loading part replaces it.
    await waitFor(() => expect(callsOf("bots", "show")).toHaveLength(2));
    expect(screen.getByRole("heading", { name: "Analyst", level: 1 })).toBeInTheDocument();
    expect(screen.queryByLabelText("Loading the agent")).not.toBeInTheDocument();
    expect(await screen.findByText("Updating", {}, { timeout: 1500 })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText("Updating")).not.toBeInTheDocument(), { timeout: 2000 });
  });

  it("reads the bot again on a timer with no mark and keeps the page", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    renderWorkspace();
    await loaded();
    expect(callsOf("bots", "show")).toHaveLength(1);
    expect(screen.queryByText("Updating")).not.toBeInTheDocument();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(15_100);
    });
    await waitFor(() => expect(callsOf("bots", "show")).toHaveLength(2));
    expect(screen.queryByText("Updating")).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Analyst", level: 1 })).toBeInTheDocument();
  });
});

describe("the page below 1024 px", () => {
  it("has the agent with its harness, New session and the tabs Home, Sessions and Skills on a phone", async () => {
    renderWorkspace("/agents/analyst", {}, "phone");
    await loaded();
    expect(screen.getAllByRole("tab").map((tab) => tab.textContent?.replace(/\s*\d+$/, "").trim())).toEqual(["Home", "Sessions", "Skills"]);
    expect(screen.getByRole("button", { name: /New session/ })).toBeEnabled();
    expect(await screen.findByRole("heading", { name: "Needs you" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Automations" })).toBeInTheDocument();
    // Settings, the picture, Advanced and Delete stay on the PC, and the phone never reads the profile.
    expect(screen.queryByRole("button", { name: "Settings" })).toBeNull();
    expect(callsOf("bots", "profile")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Agents" }));
    await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent(/^\/agents$/));
  });

  it("opens a session in Chat from its Sessions tab, Home first", async () => {
    renderWorkspace("/agents/analyst?tab=sessions", {}, "phone");
    await loaded();
    const rows = within(await screen.findByRole("list", { name: "Sessions" })).getAllByRole("listitem");
    expect(rows.map((row) => row.textContent)).toEqual([expect.stringContaining("Home"), expect.stringContaining("Weekly digest run"), expect.stringContaining("Old thoughts")]);
    fireEvent.click(screen.getByRole("button", { name: /Weekly digest run/ }));
    await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent("/chat?session=s_new"));
  });

  it("turns an agent that is off on again", async () => {
    renderWorkspace("/agents/analyst", { bot: { ...FIXTURE_BOT_ANALYST, enabled: false } }, "phone");
    await loaded();
    fireEvent.click(await screen.findByRole("button", { name: "Turn on" }));
    await waitFor(() => expect(callsOf("bots", "enable")).toHaveLength(1));
  });

  it("keeps the list beside the page on a tablet, with the open agent marked", async () => {
    renderWorkspace("/agents/analyst", {}, "tablet");
    await loaded();
    const card = await screen.findByRole("button", { name: /^Analyst/ });
    expect(card).toHaveAttribute("aria-current", "page");
    expect(screen.queryByRole("button", { name: "Agents" })).toBeNull();
  });
});
