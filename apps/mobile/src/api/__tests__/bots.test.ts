import { ApiError } from "../../design/contract/common";
import { botsPc, withStreams } from "../../screens/bots/__tests__/pc";
import { failure } from "../../screens/runs/__tests__/pc";
import { createBotsApi, createChatReads, engineOf, runScheduleNow } from "../bots";

// The reads and the few writes of the Bots tab and Chat: each is a call of the phone's allow-list (Spec 30 section
// 4.1), and each answer takes the shape of the design's contract.

/** The commands the Bots tab may send, by their first words (Spec 30 section 4.1). */
const ALLOWED = [
  "bots list",
  "bots show",
  "departments list",
  "bots memory list",
  "bots schedules list",
  "bots schedules show",
  "bots schedules runs",
  "bots schedules pause",
  "bots schedules resume",
  "chat sessions list",
  "chat sessions show",
  "chat sessions new",
  "chat sessions rename",
  "chat sessions delete",
  "chat search",
  "chat harnesses list",
];
const wordsOf = (argv: string[]) => argv.slice(0, 3).join(" ");

describe("the bots list", () => {
  it("reads the bots, their departments and the time of each bot's last chat", async () => {
    const pc = botsPc();

    const view = await createBotsApi(pc.transport).list();

    expect(pc.sent().map(wordsOf).sort()).toEqual(["bots list", "chat sessions list", "departments list"]);
    expect(view.departments.map((department) => department.id)).toEqual(["research", "desk"]);
    expect(view.items.find((bot) => bot.id === "scout")?.latest_session).toMatchObject({ id: "s_scout_new", title: "Ideas for Friday" });
    expect(view.items.find((bot) => bot.id === "loner")?.latest_session).toBeNull();
    expect(view.items.find((bot) => bot.id === "trader")?.enabled).toBe(false);
  });

  it("still lists the bots when the chats cannot be read", async () => {
    const pc = botsPc({ "chat sessions list": failure("SERVER", "no chats") });

    const view = await createBotsApi(pc.transport).list();

    expect(view.items).toHaveLength(5);
    expect(view.items.every((bot) => bot.latest_session === null)).toBe(true);
  });

  it("rejects with the PC's own words when the bots cannot be read", async () => {
    const pc = botsPc({ "bots list": failure("FORBIDDEN", "This device may not read bots.") });

    await expect(createBotsApi(pc.transport).list()).rejects.toMatchObject({ view: { code: "FORBIDDEN", message: "This device may not read bots." } });
    await expect(createBotsApi(pc.transport).list()).rejects.toBeInstanceOf(ApiError);
  });
});

describe("one bot", () => {
  it("reads the bot, its chats, its memory files, its schedules and its latest runs; never the board", async () => {
    const pc = botsPc();

    const page = await createBotsApi(pc.transport).show("analyst");

    const sent = pc.sent();
    expect(sent).toEqual(
      expect.arrayContaining([
        ["bots", "show", "--", "analyst"],
        ["bots", "schedules", "list", "--", "analyst"],
        ["bots", "schedules", "runs", "--limit", "10", "--", "analyst"],
      ]),
    );
    // Every call names the bot: the schedules of all bots are never asked for.
    expect(sent.filter((argv) => argv[1] === "schedules").every((argv) => argv[argv.length - 1] === "analyst")).toBe(true);
    expect(page.view.bot).toMatchObject({ id: "analyst", department_name: "Research", is_head: false });
    expect(page.view.memory.map((file) => file.name)).toEqual(["notes.md", "ideas.md"]);
    expect(page.view.sessions.map((entry) => entry.id)).toEqual(["s_analyst"]);
    expect(page.view.sessions[0]?.schedule_id).toBe("morning");
    expect(page.schedules.map((entry) => entry.id)).toEqual(["morning", "evening"]);
    expect(page.runs.map((run) => run.run_id)).toEqual(["run_3", "run_2", "run_1"]);
  });

  it("sends only commands of the allow-list", async () => {
    const pc = botsPc();
    const api = createBotsApi(pc.transport);

    await api.show("analyst");
    await api.schedules("analyst");
    await api.schedule("analyst", "morning");
    await api.setEnabled("analyst", "morning", false);
    await createChatReads(pc.transport).view("s_analyst");

    expect(pc.sent().filter((argv) => !ALLOWED.includes(wordsOf(argv)) && !ALLOWED.includes(argv.slice(0, 2).join(" ")))).toEqual([]);
  });

  it("keeps the page when the memory files cannot be read", async () => {
    const pc = botsPc({ "bots memory": failure("SERVER", "no memory") });

    const page = await createBotsApi(pc.transport).show("analyst");

    expect(page.view.memory).toEqual([]);
  });

  it("gives a bot's Chat button its latest chat, or a new chat with the bot", async () => {
    const pc = botsPc();
    const api = createBotsApi(pc.transport);

    expect(await api.chatOf("scout")).toBe("s_scout_new");
    expect(pc.sent().some((argv) => argv[2] === "new")).toBe(false);

    expect(await api.chatOf("loner")).toBe("s_new");
    expect(pc.sent().at(-1)).toEqual(["chat", "sessions", "new", "--bot", "loner"]);
  });
});

describe("schedules", () => {
  it("lists one bot's schedules with the bot's name and whether the scheduler runs", async () => {
    const pc = botsPc();

    const view = await createBotsApi(pc.transport).schedules("analyst");

    expect(view.bot).toEqual({ id: "analyst", name: "Analyst" });
    expect(view.items).toHaveLength(2);
    expect(view.scheduler).toEqual({ enabled: true, running: true });
    expect(pc.sent().find((argv) => argv[1] === "schedules")).toEqual(["bots", "schedules", "list", "--", "analyst"]);
  });

  it("reads one schedule with its next runs and its runs", async () => {
    const pc = botsPc();

    const view = await createBotsApi(pc.transport).schedule("analyst", "morning");

    expect(view.detail.next_runs).toHaveLength(2);
    expect(view.runs).toHaveLength(3);
    expect(view.bot.name).toBe("Analyst");
  });

  it("pauses and resumes with one call each and gives back the schedule as it is now", async () => {
    const pc = botsPc();
    const api = createBotsApi(pc.transport);

    const paused = await api.setEnabled("analyst", "morning", false);
    const resumed = await api.setEnabled("analyst", "morning", true);

    expect(pc.sent().filter((argv) => argv[2] === "pause" || argv[2] === "resume")).toEqual([
      ["bots", "schedules", "pause", "--", "analyst", "morning"],
      ["bots", "schedules", "resume", "--", "analyst", "morning"],
    ]);
    expect(paused).toMatchObject({ enabled: false, status: "paused" });
    expect(resumed).toMatchObject({ enabled: true, status: "active" });
  });

  it("rejects with the PC's words when it refuses", async () => {
    const pc = botsPc({ "bots schedules pause": failure("SCHEDULE_BUSY", "A run is in progress.") });

    await expect(createBotsApi(pc.transport).setEnabled("analyst", "morning", false)).rejects.toMatchObject({ view: { code: "SCHEDULE_BUSY", message: "A run is in progress." } });
  });

  it("runs now through the stream and resolves when the turn has ended", async () => {
    const streams = withStreams(botsPc());

    const done = runScheduleNow(streams.transport, "analyst", "morning");
    streams.finish({ ok: true, schema: "vt.test.v1", data: {} } as never);

    await expect(done).resolves.toBeUndefined();
    expect(streams.streamed()).toEqual([["bots", "schedules", "run", "--ndjson", "--", "analyst", "morning"]]);
  });

  it("rejects when the run did not start", async () => {
    const streams = withStreams(botsPc());

    const done = runScheduleNow(streams.transport, "analyst", "morning");
    streams.finish({ ok: false, schema: "vt.error.v1", error: { code: "SCHEDULE_BUSY", message: "Already running." } } as never);

    await expect(done).rejects.toMatchObject({ view: { code: "SCHEDULE_BUSY", message: "Already running." } });
  });
});

describe("chat", () => {
  it("reads the list, the bots and the harnesses; it opens no chat the person did not ask for", async () => {
    const pc = botsPc();

    const view = await createChatReads(pc.transport).view(null);

    expect(pc.sent().map(wordsOf).sort()).toEqual(["bots list", "chat harnesses list", "chat sessions list"]);
    expect(view.active).toBeNull();
    expect(view.sessions).toHaveLength(4);
    expect(view.bots.map((bot) => [bot.id, (bot as { engine?: string | null }).engine])).toContainEqual(["scout", "claude · sonnet"]);
    expect(view.harnesses.map((entry) => [entry.name, entry.ready])).toEqual([["codex", false], ["claude", true], ["gemini", true]]);
    expect(view.harnesses[0]?.reason).toBe("Not detected on the PC");
  });

  it("opens the chat that was asked for with its messages", async () => {
    const pc = botsPc();

    const view = await createChatReads(pc.transport).view("s_scout_new");

    expect(pc.sent()).toContainEqual(["chat", "sessions", "show", "--", "s_scout_new"]);
    expect(view.active?.session.id).toBe("s_scout_new");
    expect(view.active?.messages.map((entry) => [entry.id, entry.role])).toEqual([["m_1", "user"], ["m_2", "assistant"]]);
    expect(view.harness_ready).toBe(true);
    expect(view.page_contexts).toEqual([]);
  });

  it("searches the messages and gives each hit its chat's bot and time", async () => {
    const pc = botsPc();
    const reads = createChatReads(pc.transport);
    await reads.view(null);

    const hits = await reads.search("sharpe");

    expect(pc.sent().at(-1)).toEqual(["chat", "search", "--limit", "50", "--", "sharpe"]);
    expect(hits).toHaveLength(1);
    expect(hits[0]).toMatchObject({ session_id: "s_analyst", title: "Sharpe check", bot_id: "analyst" });
    expect(hits[0]?.snippet).toContain("sharpe ratio is 1.4");
  });

  it("starts a chat with a bot, or a plain chat with a harness: one call, no other flag", async () => {
    const pc = botsPc();
    const reads = createChatReads(pc.transport);

    const withBot = await reads.newSession({ bot_id: "scout", harness: null });
    const plain = await reads.newSession({ bot_id: null, harness: "claude" });

    expect(pc.sent().filter((argv) => argv[2] === "new")).toEqual([
      ["chat", "sessions", "new", "--bot", "scout"],
      ["chat", "sessions", "new", "--harness", "claude"],
    ]);
    expect(withBot.bot_id).toBe("scout");
    expect(plain.bot_id).toBeNull();
  });

  it("renames and deletes with the commands of today", async () => {
    const pc = botsPc({ "chat sessions rename": { id: "s_plain", title: "Renamed", harness: "claude", model: "sonnet", updated_at: new Date().toISOString(), message_count: 2, bot_id: null }, "chat sessions delete": { id: "s_plain", deleted: true } });
    const reads = createChatReads(pc.transport);

    const renamed = await reads.rename("s_plain", "Renamed");
    const removed = await reads.remove("s_plain");

    expect(renamed.title).toBe("Renamed");
    expect(removed).toEqual({ id: "s_plain", deleted: true });
  });
});

describe("an id that would be read as a flag", () => {
  it("is refused before anything is sent", async () => {
    const pc = botsPc();

    await expect(createBotsApi(pc.transport).chatOf("--harness")).rejects.toMatchObject({ view: { code: "USAGE" } });
    await expect(createChatReads(pc.transport).newSession({ bot_id: "-x", harness: null })).rejects.toMatchObject({ view: { code: "USAGE" } });
    expect(pc.run).not.toHaveBeenCalled();
  });
});

describe("how a bot's engine reads", () => {
  it("names the harness and its model, or nothing for the chat default", () => {
    expect(engineOf({ name: "claude", model: "sonnet" })).toBe("claude · sonnet");
    expect(engineOf({ name: "codex", model: null })).toBe("codex");
    expect(engineOf({ name: null, model: null })).toBeNull();
  });
});
