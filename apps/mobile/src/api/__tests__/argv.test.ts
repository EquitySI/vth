import { argv } from "../argv";

describe("Argv Builders (Spec 30 Section 6.4)", () => {
  it("builds runs commands with positionals after --", () => {
    expect(argv.runsList({ page: 2, pageSize: 20, alpha: "mom", state: "running", kind: "backtest" }))
      .toEqual(["runs", "list", "--page", "2", "--page-size", "20", "--alpha", "mom", "--state", "running", "--kind", "backtest"]);

    expect(argv.runsShow("r_123")).toEqual(["runs", "show", "--", "r_123"]);
    expect(argv.runsSeriesEquity("r_123", 400)).toEqual(["runs", "series", "--what", "equity", "--max-points", "400", "--", "r_123"]);
    expect(argv.runsSeriesTrades("r_123", 1, 50)).toEqual(["runs", "series", "--what", "trades", "--page", "1", "--page-size", "50", "--", "r_123"]);
    expect(argv.runsSteps("r_123", 2, 25)).toEqual(["runs", "steps", "--page", "2", "--page-size", "25", "--", "r_123"]);
    expect(argv.runsCompare("r_1", "r_2", 400)).toEqual(["runs", "compare", "--max-points", "400", "--", "r_1", "r_2"]);
  });

  it("builds alphas commands", () => {
    expect(argv.alphasList()).toEqual(["alphas", "list"]);
    expect(argv.alphasLibrary()).toEqual(["alphas", "library"]);
    expect(argv.alphasShow("mom_demo")).toEqual(["alphas", "show", "--", "mom_demo"]);
    expect(argv.alphasSource("mom_demo")).toEqual(["alphas", "source", "--", "mom_demo"]);
  });

  it("builds data commands", () => {
    expect(argv.dataList()).toEqual(["data", "list"]);
    expect(argv.dataShow("sample_panel")).toEqual(["data", "show", "--", "sample_panel"]);
    expect(argv.dataPreview("sample_panel", 50, "BTCUSDT")).toEqual(["data", "preview", "--limit", "50", "--symbol", "BTCUSDT", "--", "sample_panel"]);
    expect(argv.dataStats("sample_panel")).toEqual(["data", "stats", "--", "sample_panel"]);
  });

  it("builds paper commands", () => {
    expect(argv.paperStatus()).toEqual(["paper", "status"]);
    expect(argv.paperTable("fills", 50)).toEqual(["paper", "table", "--limit", "50", "--", "fills"]);
    expect(argv.paperEquityTable(300)).toEqual(["paper", "table", "--limit", "300", "--", "equity"]);
    expect(argv.paperPause()).toEqual(["paper", "pause"]);
    expect(argv.paperResume()).toEqual(["paper", "resume"]);
    expect(argv.paperStop(false)).toEqual(["paper", "stop"]);
    expect(argv.paperStop(true)).toEqual(["paper", "stop", "--flatten"]);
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
