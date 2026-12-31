import { describe, expect, it } from "vitest";
import { clampDock, dockLimit, dockMode, dockWidthText, widthForDrag, widthForKey } from "../src/screens/dock/size";
import { availabilityOf, availabilityText, missingAmong, providerInfoOf, providerRows, unavailableReason, type HarnessRow } from "../src/screens/chat/providers";
import { completionOf, helpText, pickOf, ranText, slashMenu, slashParts, SLASH_COMMANDS, SLASH_UNKNOWN, type SlashContext } from "../src/screens/chat/slash";
import {
  countsLine,
  initialSkillsUi,
  installPrompt,
  nameProblem,
  rowActions,
  skillCounts,
  skillRows,
  skillsReducer,
  visibleSkills,
  SKILLS_PAGE,
  type SkillsListData,
} from "../src/screens/bot-detail/skills";
import { botAddressOf, botPlaceOf, advancedTabOf } from "../src/screens/bot-detail/botDetail";
import { agentChatAddress } from "../src/screens/bot-detail/agentChat";
import { currentAddress } from "../src/screens/bot-detail/legacy";

// The pure parts of UX-08j: the dock's width (360/560/960, 16 or 64 px a key, the page keeps 640 px, a sheet under 900 px),
// the providers of the harness rows, the `/` menu's seven commands and the harness submenu, the Skills tab's rows, chips,
// counts and Install prompt, and the agent page's addresses.

const row = (name: string, over: Partial<HarnessRow> = {}): HarnessRow => ({
  name,
  display_name: name,
  status: "ready",
  detected: true,
  path: `/usr/bin/${name}`,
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

const ROWS: HarnessRow[] = [
  row("codex", { state: "needs-login", hint: "Sign in on this PC: codex login", login_hint: "codex login" }),
  row("claude", { models: [{ id: "sonnet", name: "Sonnet 5.5", is_default: true }], efforts: ["low", "high"] }),
  row("qwen", { status: "not_detected", detected: false, path: null, state: "not-installed" }),
  row("pi", { status: "disabled", enabled: false }),
  row("mystery"),
];

const ctx = (over: Partial<SlashContext> = {}): SlashContext => ({
  rows: ROWS,
  harness: "claude",
  model: "default",
  effort: "",
  models: ["default", "sonnet"],
  efforts: ["low", "high"],
  hasAgent: true,
  ...over,
});

describe("the dock width", () => {
  it("is 360 to 960 and leaves the page 640 px", () => {
    expect(dockLimit(0)).toBe(960);
    expect(dockLimit(2000)).toBe(960);
    expect(dockLimit(1200)).toBe(560);
    expect(dockLimit(900)).toBe(360);
    expect(clampDock(100, 2000)).toBe(360);
    expect(clampDock(5000, 2000)).toBe(960);
    expect(clampDock(800, 1200)).toBe(560);
  });

  it("moves 16 px a key and 64 px with Shift; Left widens, Home and End are the ends", () => {
    expect(widthForKey("ArrowLeft", false, 560, 2000)).toBe(576);
    expect(widthForKey("ArrowRight", false, 560, 2000)).toBe(544);
    expect(widthForKey("ArrowLeft", true, 560, 2000)).toBe(624);
    expect(widthForKey("ArrowRight", true, 560, 2000)).toBe(496);
    expect(widthForKey("Home", false, 560, 2000)).toBe(360);
    expect(widthForKey("End", false, 560, 1400)).toBe(760);
    expect(widthForKey("a", false, 560, 2000)).toBeNull();
    expect(widthForKey("ArrowRight", false, 360, 2000)).toBe(360);
  });

  it("follows a drag of its left edge", () => {
    expect(widthForDrag(560, 1000, 900, 2000)).toBe(660);
    expect(widthForDrag(560, 1000, 1400, 2000)).toBe(360);
  });

  it("says why it stops", () => {
    expect(dockWidthText(360, 2000)).toBe("360 pixels, the narrowest");
    expect(dockWidthText(960, 2000)).toBe("960 pixels, the widest");
    expect(dockWidthText(560, 1200)).toBe("560 pixels, the widest that leaves the page 640 pixels");
    expect(dockWidthText(500, 2000)).toBe("500 pixels");
  });

  it("is a sheet under 900 px and fills the body when maximized", () => {
    expect(dockMode(899, false)).toBe("sheet");
    expect(dockMode(899, true)).toBe("sheet");
    expect(dockMode(900, false)).toBe("beside");
    expect(dockMode(1400, true)).toBe("maximized");
  });
});

describe("the providers", () => {
  it("are all the rows, each once: the ready ones, the ones that need a sign-in, the rest, by name inside each", () => {
    expect(providerRows(ROWS).map((entry) => entry.name)).toEqual(["claude", "mystery", "codex", "pi", "qwen"]);
    expect(providerRows([row("b"), row("a", { display_name: "Zed" }), row("b"), row("c", { display_name: "Ada" })]).map((entry) => entry.name)).toEqual(["c", "b", "a"]);
  });

  it("whose plugin is not here say so, and which plugin it is", () => {
    const gone = row("demo", { status: "no_plugin", detected: false, state: "not-installed", plugin: "acme/demo", hint: "Run: vth plugins install acme/demo" });
    expect(availabilityOf(gone)).toBe("not-available");
    expect(availabilityText(gone)).toBe("Not available: its plugin is not installed");
    expect(missingAmong([gone], "demo")).toEqual({ name: "demo", plugin: "acme/demo", hint: "Run: vth plugins install acme/demo" });
    expect(missingAmong([gone], "claude")).toBeNull();
    expect(missingAmong([row("claude", { plugin: undefined })], "claude")).toBeNull();
  });

  it("say ready, needs login or not available, with why", () => {
    const by = (name: string) => ROWS.find((entry) => entry.name === name) as HarnessRow;
    expect(availabilityOf(by("claude"))).toBe("ready");
    expect(availabilityOf(by("codex"))).toBe("needs-login");
    expect(availabilityOf(by("qwen"))).toBe("not-available");
    expect(unavailableReason(by("qwen"))).toBe("Not installed on this PC");
    expect(availabilityOf(by("pi"))).toBe("not-available");
    expect(unavailableReason(by("pi"))).toBe("Turned off in Settings");
  });

  it("read the state from the status on an older PC", () => {
    const old = row("grok", { state: undefined, provider_id: undefined, status: "not_detected", detected: false });
    expect(providerInfoOf(old)).toMatchObject({ id: "grok", state: "not-installed", models: [], efforts: [] });
    expect(providerInfoOf(row("mystery", { display_name: "Mystery" }))).toMatchObject({ id: "mystery", name: "Mystery", state: "ready" });
  });
});

describe("the / menu", () => {
  it("opens on a slash at the start of one line only", () => {
    expect(slashParts("/har")).toEqual({ word: "har", arg: null });
    expect(slashParts("/harness co")).toEqual({ word: "harness", arg: "co" });
    expect(slashParts("hello /harness")).toBeNull();
    expect(slashMenu("hello", ctx())).toBeNull();
  });

  it("lists the seven app commands and filters them", () => {
    expect(SLASH_COMMANDS.map((command) => command.name)).toEqual(["skills", "harness", "new", "model", "effort", "clear", "help"]);
    expect(slashMenu("/", ctx())?.items.map((entry) => entry.label)).toEqual(["/skills", "/harness", "/new", "/model", "/effort", "/clear", "/help"]);
    expect(slashMenu("/h", ctx())?.items.map((entry) => entry.label)).toEqual(["/harness", "/help"]);
    expect(slashMenu("/zzz", ctx())).toMatchObject({ kind: "unknown", items: [], empty: SLASH_UNKNOWN });
  });

  it("keeps /skills off outside an agent's chat", () => {
    const skills = slashMenu("/sk", ctx({ hasAgent: false }))?.items[0];
    expect(skills).toMatchObject({ disabled: true, detail: "Needs an agent's chat" });
  });

  it("lists the harnesses with ready, needs login and not available", () => {
    const menu = slashMenu("/harness ", ctx());
    expect(menu?.kind).toBe("args");
    expect(menu?.items.map((entry) => [entry.label, entry.detail, entry.disabled, entry.badge])).toEqual([
      ["claude", "Current", true, "claude"],
      ["mystery", "Ready", false, "mystery"],
      ["codex", "Needs login", true, "codex"],
      ["pi", "Not available: turned off in Settings", true, "pi"],
      ["qwen", "Not available: not installed on this PC", true, "qwen"],
    ]);
    const other = slashMenu("/harness ", ctx({ harness: "codex" }));
    expect(other?.items.find((entry) => entry.label === "claude")).toMatchObject({ detail: "Ready", disabled: false });
    expect(slashMenu("/harness qw", ctx())?.items.map((entry) => entry.label)).toEqual(["qwen"]);
    expect(slashMenu("/harness zz", ctx())?.empty).toBe('Nothing matches "zz"');
  });

  it("lists the models and the efforts of the chat's harness", () => {
    expect(slashMenu("/model ", ctx())?.items.map((entry) => [entry.label, entry.disabled])).toEqual([
      ["Default", true],
      ["Sonnet 5.5", false],
    ]);
    expect(slashMenu("/effort ", ctx({ effort: "high" }))?.items.map((entry) => [entry.label, entry.detail])).toEqual([
      ["Default", "The harness's own"],
      ["low", undefined],
      ["high", "Current"],
    ]);
  });

  it("fills a command that takes an argument and runs the others", () => {
    expect(pickOf("cmd:harness")).toEqual({ type: "draft", draft: "/harness " });
    expect(pickOf("cmd:clear")).toEqual({ type: "run", name: "clear", arg: "" });
    expect(pickOf("arg:harness:codex")).toEqual({ type: "run", name: "harness", arg: "codex" });
    expect(pickOf("arg:effort:default")).toEqual({ type: "run", name: "effort", arg: "" });
    expect(pickOf("arg:nothing:x")).toBeNull();
    expect(completionOf("cmd:model")).toBe("/model ");
    expect(completionOf("cmd:help")).toBe("/help");
    expect(completionOf("arg:model:sonnet")).toBe("/model sonnet");
  });

  it("says what a command did", () => {
    expect(ranText("harness", "codex", "Analyst")).toBe("Harness switched to codex");
    expect(ranText("effort", "", "Analyst")).toBe("Effort set to the harness's own");
    expect(ranText("new", "", "Analyst")).toBe("New session with Analyst");
    expect(ranText("help", "", "Analyst")).toBe(helpText());
    expect(helpText()).toContain("/harness [harness]");
  });
});

const SKILLS: SkillsListData = {
  bot_id: "analyst",
  items: [
    { name: "weekly-report", description: "Write the weekly report.", bytes: 1, sha256: "a", updated_at: null, valid: true, problem: null, source: "own", builtin: false, overridden: null },
    { name: "fees", description: "Check the fees.", bytes: 1, sha256: "b", updated_at: null, valid: true, problem: null, source: "shared", builtin: false, overridden: null },
    { name: "schedules", description: "How to use schedules.", bytes: 1, sha256: "c", updated_at: null, valid: true, problem: null, source: "builtin", builtin: true, overridden: null },
    { name: "broken", description: "", bytes: 1, sha256: "d", updated_at: null, valid: false, problem: "name is missing", builtin: false },
  ],
  hidden: [{ name: "weekly-report", description: "The shared one.", bytes: 1, sha256: "e", updated_at: null, valid: true, problem: null, source: "shared", builtin: false, overridden: "own" }],
};

describe("the Skills tab", () => {
  const rows = skillRows(SKILLS);

  it("marks each row with its source and what hides it", () => {
    expect(rows.map((entry) => [entry.id, entry.source, entry.overridden, entry.problem])).toEqual([
      ["own:weekly-report", "own", null, null],
      ["shared:fees", "shared", null, null],
      ["builtin:schedules", "builtin", null, null],
      ["own:broken", "own", null, "name is missing"],
      ["shared:weekly-report", "shared", "own", null],
    ]);
  });

  it("counts each source chip and the skills on, of the ones not hidden", () => {
    const counts = skillCounts(rows);
    expect(counts).toEqual({ all: 5, own: 2, shared: 2, builtin: 1, used: 3, on: 3, usable: 4 });
    expect(countsLine(counts, 12)).toBe("3 of 4 skills on. Shared 12 of 50.");
    expect(countsLine(counts, null)).toBe("3 of 4 skills on.");
  });

  it("filters by the source chip and the search, own first", () => {
    expect(visibleSkills(rows, { query: "", source: "shared" }).map((entry) => entry.id)).toEqual(["shared:fees", "shared:weekly-report"]);
    expect(visibleSkills(rows, { query: "weekly", source: "all" }).map((entry) => entry.id)).toEqual(["own:weekly-report", "shared:weekly-report"]);
  });

  it("deletes an own or a shared skill in use and shares an own one", () => {
    const by = (id: string) => rows.find((entry) => entry.id === id) ?? rows[0]!;
    expect(rowActions(by("own:weekly-report"))).toEqual({ delete: true, share: true });
    expect(rowActions(by("shared:fees"))).toEqual({ delete: true, share: false });
    expect(rowActions(by("builtin:schedules"))).toEqual({ delete: false, share: false });
    expect(rowActions(by("own:broken"))).toEqual({ delete: true, share: false });
    expect(rowActions(by("shared:weekly-report"))).toEqual({ delete: true, share: false });
  });

  it("writes the Install prompt and checks the name", () => {
    expect(installPrompt("weekly-fee-check").split("\n")[0]).toBe("Install a skill named weekly-fee-check with this SKILL.md:");
    expect(installPrompt("")).toContain("Install a skill named [name] with this SKILL.md:");
    expect(nameProblem("")).toBe("Give the skill a name.");
    expect(nameProblem("Weekly Fees")).toMatch(/lower case/);
    expect(nameProblem("weekly-fees")).toBeNull();
  });

  it("keeps the page, the question and what was done", () => {
    let ui = skillsReducer(initialSkillsUi, { type: "more" });
    expect(ui.shown).toBe(SKILLS_PAGE * 2);
    ui = skillsReducer(ui, { type: "source", value: "own" });
    expect(ui.shown).toBe(SKILLS_PAGE);
    ui = skillsReducer(ui, { type: "ask", question: { kind: "share", id: "own:weekly-report" } });
    ui = skillsReducer(ui, { type: "sending" });
    expect(ui.sending).toBe(true);
    ui = skillsReducer(ui, { type: "refused", message: "BOT_FORBIDDEN" });
    expect(ui).toMatchObject({ sending: false, refusal: "BOT_FORBIDDEN", question: { kind: "share" } });
    ui = skillsReducer(ui, { type: "done", text: "weekly-report is shared with all agents" });
    expect(ui).toMatchObject({ question: null, refusal: null, done: "weekly-report is shared with all agents" });
  });
});

describe("the agent page's addresses", () => {
  it("has Home, Sessions, Schedules, Skills and Settings, and the tabs of the Advanced page", () => {
    expect(botPlaceOf(new URLSearchParams("")).tab).toBe("home");
    for (const tab of ["sessions", "schedules", "skills", "settings", "overview", "profile", "memory", "files"]) {
      expect(botPlaceOf(new URLSearchParams(`tab=${tab}`)).tab).toBe(tab);
    }
    expect(advancedTabOf("memory")).toBe("memory");
    expect(advancedTabOf("skills")).toBeNull();
    expect(botPlaceOf(new URLSearchParams("tab=sessions&session=s1")).session).toBe("s1");
    expect(botPlaceOf(new URLSearchParams("tab=memory&session=s1")).session).toBeNull();
    expect(botAddressOf("ada", { tab: "sessions", session: "s1", memoryFile: null, folder: "" })).toBe("/agents/ada?tab=sessions&session=s1");
    expect(botAddressOf("ada", { tab: "home", session: null, memoryFile: null, folder: "" })).toBe("/agents/ada");
    expect(botAddressOf("ada", { tab: "schedules", session: null, memoryFile: null, folder: "" })).toBe("/agents/ada?tab=schedules");
  });

  it("sends the old tabs to the ones that took their place", () => {
    const of = (query: string) => currentAddress("ada", new URLSearchParams(query));
    expect(of("tab=overview")).toBeNull();
    expect(of("tab=chat")).toBe("/agents/ada?tab=sessions");
    expect(of("tab=activity")).toBe("/agents/ada");
    expect(of("tab=instructions")).toBe("/agents/ada?tab=profile");
    expect(of("tab=settings")).toBeNull();
    expect(of("tab=schedules")).toBeNull();
    expect(of("tab=sessions&session=s1")).toBeNull();
    expect(of("tab=chat&session=s1")).toBe("/agents/ada?tab=sessions&session=s1");
    expect(of("session=s1")).toBe("/agents/ada?session=s1&tab=sessions");
  });

  it("keeps the addresses of the chat in the Sessions tab", () => {
    expect(agentChatAddress("/chat?session=s1&context=%2Fresearch%2Fruns", "ada")).toBe("/agents/ada?tab=sessions&session=s1");
    expect(agentChatAddress("/chat", "ada")).toBe("/agents/ada?tab=sessions");
    expect(agentChatAddress("/agents/ada?tab=skills", "ada")).toBe("/agents/ada?tab=skills");
    expect(agentChatAddress("/schedules", "ada")).toBe("/schedules");
  });
});
