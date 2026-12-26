import { argv } from "../argv";

describe("Argv Builders (Spec 30 Section 6.4)", () => {
  it("builds runs commands with positionals after --", () => {
    expect(argv.runsList({ page: 2, pageSize: 20, alpha: "mom", state: "running", kind: "backtest" }))
      .toEqual(["runs", "list", "--page", "2", "--page-size", "20", "--alpha", "mom", "--state", "running", "--kind", "backtest"]);
  });

  it("builds a bot's latest schedule runs with the limit and the bot after the --", () => {
    expect(argv.botScheduleRuns("analyst", 10)).toEqual(["bots", "schedules", "runs", "--limit", "10", "--", "analyst"]);
    expect(argv.botScheduleRuns("analyst")).toEqual(["bots", "schedules", "runs", "--limit", "10", "--", "analyst"]);
  });

  it("builds chat commands with --ndjson for streaming", () => {
    expect(argv.chatHarnessesList()).toEqual(["chat", "harnesses", "list"]);
    expect(argv.chatModels("claude", false)).toEqual(["chat", "models", "--", "claude"]);
    expect(argv.chatModels("claude", true)).toEqual(["chat", "models", "--refresh", "--", "claude"]);
    expect(argv.chatReasoning("claude", "opus")).toEqual(["chat", "reasoning", "--model", "opus", "--", "claude"]);
    expect(argv.chatSessionsList(100)).toEqual(["chat", "sessions", "list", "--limit", "100"]);
    expect(argv.chatSessionsNew({ bot: "analyst" })).toEqual(["chat", "sessions", "new", "--bot", "analyst"]);
    expect(argv.chatSessionsNew({ harness: "claude" })).toEqual(["chat", "sessions", "new", "--harness", "claude"]);
    expect(argv.chatSessionsNew({ bot: "analyst", harness: "claude" })).toEqual(["chat", "sessions", "new", "--bot", "analyst"]);
    expect(argv.chatSessionsList(50, "analyst")).toEqual(["chat", "sessions", "list", "--limit", "50", "--bot", "analyst"]);
    expect(argv.chatSearch("query", 50)).toEqual(["chat", "search", "--limit", "50", "--", "query"]);
    expect(argv.chatSessionsShow("s_1")).toEqual(["chat", "sessions", "show", "--", "s_1"]);
    expect(argv.chatSessionsRename("s_1", "new title")).toEqual(["chat", "sessions", "rename", "--", "s_1", "new title"]);
    expect(argv.chatSessionsDelete("s_1")).toEqual(["chat", "sessions", "delete", "--", "s_1"]);

    // Chat send new
    expect(argv.chatSendNew("hello", { harness: "claude", model: "haiku" })).toEqual([
      "chat",
      "send",
      "--ndjson",
      "--new",
      "--harness",
      "claude",
      "--model",
      "haiku",
      "--",
      "new",
      "hello",
    ]);

    expect(argv.chatSendNew("hello", { bot: "analyst" })).toEqual([
      "chat",
      "send",
      "--ndjson",
      "--new",
      "--bot",
      "analyst",
      "--",
      "new",
      "hello",
    ]);

    expect(argv.chatSendBotNew("analyst", "hello")).toEqual([
      "chat",
      "send",
      "--ndjson",
      "--new",
      "--bot",
      "analyst",
      "--",
      "new",
      "hello",
    ]);

    // Chat send existing
    expect(argv.chatSendExisting("s_1", "hello", { harness: "claude" })).toEqual([
      "chat",
      "send",
      "--ndjson",
      "--harness",
      "claude",
      "--",
      "s_1",
      "hello",
    ]);
  });

  it("builds bots and departments commands (Spec 31 Section 9.1 - 9.2)", () => {
    expect(argv.botsList()).toEqual(["bots", "list"]);
    expect(argv.botsList({ department: "research" })).toEqual(["bots", "list", "--department", "research"]);
    expect(argv.botsList({ unassigned: true })).toEqual(["bots", "list", "--unassigned"]);

    expect(argv.botsShow("analyst")).toEqual(["bots", "show", "--", "analyst"]);
    expect(argv.departmentsList()).toEqual(["departments", "list"]);

    expect(argv.botsMemoryList("analyst")).toEqual(["bots", "memory", "list", "--", "analyst"]);
    expect(argv.botsMemoryShow("analyst")).toEqual(["bots", "memory", "show", "--", "analyst"]);
    expect(argv.botsMemoryShow("analyst", "weekly.md")).toEqual(["bots", "memory", "show", "--", "analyst", "weekly.md"]);
  });

  it("builds the commands that set up an agent (Spec 30 Section 4.1, D-150)", () => {
    expect(argv.botsTemplatesList()).toEqual(["bots", "templates", "list"]);
    expect(argv.botsCreate({ name: "Scout", description: "Looks around", harness: "claude", model: "opus" })).toEqual([
      "bots",
      "create",
      "--name",
      "Scout",
      "--description",
      "Looks around",
      "--harness",
      "claude",
      "--model",
      "opus",
    ]);
    expect(argv.botsCreate({ template: "risk-manager" })).toEqual(["bots", "create", "--template", "risk-manager"]);
    expect(argv.botsEdit("scout", { name: "Scout 2", description: "" })).toEqual(["bots", "edit", "--name", "Scout 2", "--description", "", "--", "scout"]);
    expect(argv.botsEdit("scout", { harness: "codex", model: "gpt", reasoning: "high" })).toEqual(["bots", "edit", "--harness", "codex", "--model", "gpt", "--reasoning", "high", "--", "scout"]);
    expect(argv.botsEdit("scout", { model: null, reasoning: null })).toEqual(["bots", "edit", "--clear-model", "--clear-reasoning", "--", "scout"]);
    expect(argv.botsTurn("scout", true)).toEqual(["bots", "enable", "--", "scout"]);
    expect(argv.botsTurn("scout", false)).toEqual(["bots", "disable", "--", "scout"]);
    expect(argv.botsDelete("scout")).toEqual(["bots", "delete", "--", "scout"]);
  });

  it("builds the commands of an agent's skills and soul", () => {
    expect(argv.botsSkillsList("scout")).toEqual(["bots", "skills", "list", "--", "scout"]);
    expect(argv.botsSkillsShow("scout", "weekly")).toEqual(["bots", "skills", "show", "--", "scout", "weekly"]);
    expect(argv.botsSkillsTurn("scout", "weekly", true)).toEqual(["bots", "skills", "enable", "--", "scout", "weekly"]);
    expect(argv.botsSkillsTurn("scout", "weekly", false)).toEqual(["bots", "skills", "disable", "--", "scout", "weekly"]);
    expect(argv.botsSoulShow("scout")).toEqual(["bots", "soul", "show", "--", "scout"]);
    expect(argv.botsSoulSet("scout", "ab12")).toEqual(["bots", "soul", "set", "--if-match", "ab12", "--", "scout", "-"]);
  });

  it("builds the commands of the schedules, the task on the standard input", () => {
    expect(argv.schedulesList()).toEqual(["bots", "schedules", "list"]);
    expect(argv.schedulesList("scout")).toEqual(["bots", "schedules", "list", "--", "scout"]);
    expect(argv.schedulesPreview({ at: "2026-12-30 08:00", tz: "UTC" }, 5)).toEqual(["bots", "schedules", "preview", "--at", "2026-12-30 08:00", "--tz", "UTC", "--count", "5"]);
    expect(argv.schedulesAdd("scout", "Morning", { repeat: "weekly", time: "08:00", days: "mon,wed", tz: "UTC" }, true)).toEqual([
      "bots",
      "schedules",
      "add",
      "--name",
      "Morning",
      "--repeat",
      "weekly",
      "--time",
      "08:00",
      "--days",
      "mon,wed",
      "--tz",
      "UTC",
      "--paused",
      "--",
      "scout",
      "-",
    ]);
    expect(argv.schedulesAdd("scout", "Often", { every: "1h" }, false)).toEqual(["bots", "schedules", "add", "--name", "Often", "--every", "1h", "--", "scout", "-"]);
    expect(argv.schedulesResumeAll()).toEqual(["bots", "schedules", "resume", "--all"]);
  });

  it("never lets a value become an option of its own", () => {
    expect(() => argv.botsCreate({ name: "--purge" })).toThrow(RangeError);
    expect(() => argv.botsEdit("scout", { description: "- a list" })).toThrow(RangeError);
    expect(() => argv.botsEdit("scout", { model: "-m" })).toThrow(RangeError);
    expect(() => argv.schedulesAdd("scout", "-1", { every: "1h" }, false)).toThrow(RangeError);
    expect(() => argv.activityList({ limit: 50, agent: "--unread" })).toThrow(RangeError);
  });

  it("has no builder for what the phone may not do", () => {
    const words = JSON.stringify([argv.botsDelete("b"), argv.botsCreate({ name: "n" }), argv.schedulesResumeAll()]);
    expect(words).not.toContain("--purge");
    expect(Object.keys(argv).filter((name) => /Purge|PauseAll|Move|Files|MemorySet|SkillsDelete|SchedulesEdit|SchedulesDelete|Commands/i.test(name))).toEqual([]);
  });

  it("builds the activity commands (Spec 30 Section 14.10)", () => {
    expect(argv.activityList({ limit: 200 })).toEqual(["activity", "list", "--limit", "200"]);
    expect(argv.activityList({ unread: true, limit: 50, agent: "scout" })).toEqual(["activity", "list", "--unread", "--limit", "50", "--agent", "scout"]);
    expect(argv.activityRead(["ev_31"], false)).toEqual(["activity", "read", "--", "ev_31"]);
    expect(argv.activityRead(["ev_31", "al_7"], true)).toEqual(["activity", "read", "--through", "--", "ev_31", "al_7"]);
  });

  it("builds the one connectors write the phone has: halt (Spec 30 section 13.2, D-111)", () => {
    expect(argv.connectorsHalt("binance:main", "Work phone")).toEqual([
      "connectors",
      "halt",
      "--reason",
      "halted from Work phone",
      "--",
      "binance:main",
    ]);
    // The reason is one clean line: a control character in a name becomes a space.
    expect(argv.connectorsHalt("fake:main", "  My\nphone\t ")).toEqual([
      "connectors",
      "halt",
      "--reason",
      "halted from My phone",
      "--",
      "fake:main",
    ]);
    // A name that looks like an option stays the value of --reason, after a word.
    expect(argv.connectorsHalt("fake:main", "--db")[3]).toBe("halted from --db");
  });

  it("has no builder for resume, enable, disable, add, auth, remove, submit or cancel", () => {
    const writes = Object.keys(argv).filter((name) =>
      /^connectors(Resume|Enable|Disable|Add|Auth|Remove|Submit|Cancel)/.test(name)
    );
    expect(writes).toEqual([]);
    expect(Object.keys(argv).filter((name) => /^connectors/.test(name) && /Halt/.test(name))).toEqual([
      "connectorsHalt",
    ]);
  });

  it("builds the alerts commands (Spec 30 sections 14.7 and 14.8)", () => {
    expect(argv.alertsList({ unread: false, limit: 50 })).toEqual(["alerts", "list", "--limit", "50"]);
    expect(argv.alertsList({ unread: true, limit: 50 })).toEqual(["alerts", "list", "--unread", "--limit", "50"]);
    // The count the badge polls: no items.
    expect(argv.alertsList({ unread: false, limit: 0 })).toEqual(["alerts", "list", "--limit", "0"]);
    expect(argv.alertsList({ unread: true, limit: 50, before: "al_1046" })).toEqual([
      "alerts",
      "list",
      "--unread",
      "--limit",
      "50",
      "--before",
      "al_1046",
    ]);
    // No --before pair when it is not set, null, or empty.
    expect(argv.alertsList({ unread: false, limit: 50, before: null })).toEqual(["alerts", "list", "--limit", "50"]);
    expect(argv.alertsList({ unread: false, limit: 50, before: "" })).toEqual(["alerts", "list", "--limit", "50"]);

    // The id is a positional, so it comes after `--`; `--through` is left out when it is false.
    expect(argv.alertsRead("al_1047", true)).toEqual(["alerts", "read", "--through", "--", "al_1047"]);
    expect(argv.alertsRead("al_1047", false)).toEqual(["alerts", "read", "--", "al_1047"]);
  });

  it("builds version command", () => {
    expect(argv.version()).toEqual(["version"]);
  });
});
