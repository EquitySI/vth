import { onlyReads } from "../../../api/reads";
import type { ChatSession } from "../../../api/types";
import { BOTS, SESSIONS, botInfo, botsPc, session } from "../../shared/__tests__/botsPc";
import { failure } from "../../shared/__tests__/pc";
import { UPDATE_COMPUTER, createChatClient, snippetOf } from "../client";

// What the open chat asks its computer: the commands, the shape of the answers, and what an older vth leaves out.

const wordsOf = (argv: string[]) => argv.filter((word) => /^[a-z]/.test(word)).slice(0, 3).join(" ");
const HOME = session("s_home", { title: "Home", bot_id: "scout", home: true });

describe("one chat", () => {
  it("comes with its messages, its rows and the agents, and reads nothing else", async () => {
    const pc = botsPc();
    const chat = await createChatClient(pc.transport).open("s_scout_new");

    expect(pc.sent().map((argv) => argv.join(" ")).sort()).toEqual(["bots list", "chat sessions show -- s_scout_new"]);
    expect(chat.session).toMatchObject({ id: "s_scout_new", title: "Ideas for Friday", bot_id: "scout", home: false });
    expect(chat.messages.map((entry) => [entry.id, entry.role])).toEqual([["m_1", "user"], ["m_2", "assistant"]]);
    expect(chat.items).toEqual([]);
    expect(chat.bots.find((bot) => bot.id === "trader")).toMatchObject({ name: "Trader", enabled: false });
  });

  it("opens without the names when the agents did not come", async () => {
    const pc = botsPc({ "bots list": failure("SERVER", "locked") });
    expect((await createChatClient(pc.transport).open("s_scout_new")).bots).toEqual([]);
  });

  it("is renamed and deleted with one command each, and an id that looks like a flag stays behind --", async () => {
    const pc = botsPc({ "chat sessions rename": session("s_plain", { title: "Renamed" }), "chat sessions delete": { id: "s_plain", deleted: true } });
    const client = createChatClient(pc.transport);
    expect((await client.rename("s_plain", "Renamed")).title).toBe("Renamed");
    await client.remove("s_plain");
    await client.remove("--all");
    expect(pc.sent()).toEqual([
      ["chat", "sessions", "rename", "--", "s_plain", "Renamed"],
      ["chat", "sessions", "delete", "--", "s_plain"],
      ["chat", "sessions", "delete", "--", "--all"],
    ]);
  });
});

describe("Renew Home", () => {
  it("names the agent and the Home that was open", async () => {
    const pc = botsPc({ "chat sessions renew": { home: { ...HOME, id: "s_home_2" }, previous: HOME } });
    expect((await createChatClient(pc.transport).renewHome("scout", "s_home")).id).toBe("s_home_2");
    expect(pc.sent()).toEqual([["chat", "sessions", "renew", "--bot", "scout", "--if-home", "s_home"]]);
    expect(onlyReads(pc.sent()[0]!)).toBe(false);
  });

  it("asks to update the computer when it does not let the app do this", async () => {
    const pc = botsPc({ "chat sessions renew": failure("FORBIDDEN_COMMAND", "remote may not run: chat sessions renew") });
    await expect(createChatClient(pc.transport).renewHome("scout", "s_home")).rejects.toMatchObject({ view: { code: "FORBIDDEN_COMMAND", message: UPDATE_COMPUTER } });
  });

  it.each([["--all", "s_home"], ["scout", "-x"]])("sends nothing for an id that would be read as a flag (%s, %s)", async (agent, home) => {
    const pc = botsPc();
    await expect(createChatClient(pc.transport).renewHome(agent, home)).rejects.toMatchObject({ view: { code: "USAGE" } });
    expect(pc.sent()).toEqual([]);
  });
});

describe("whether a turn runs", () => {
  const asks = async (sessions: Partial<ChatSession>[], extra: Parameters<typeof botsPc>[0] = {}) => {
    const pc = botsPc({ "chat sessions list": { items: sessions.map((part, at) => session(`s_${at}`, part)) }, ...extra });
    return { pc, answer: createChatClient(pc.transport).working("s_0") };
  };
  const at = "2026-12-27T08:00:00Z";

  it.each([
    ["working", true],
    ["waiting", false],
    ["failed", false],
    ["done", false],
  ] as const)("a chat that is %s: %s", async (state, busy) => {
    const { pc, answer } = await asks([{ bot_id: "scout", work: { state, activity: null, since: at, needs: null } }]);
    expect(await answer).toBe(busy);
    expect(pc.sent().map(wordsOf)).toEqual(["chat sessions list"]);
  });

  it("a chat that never worked does not", async () => {
    expect(await (await asks([{ work: null }])).answer).toBe(false);
  });

  it("an older computer says only that the agent replies: a missing field is no failed read", async () => {
    const replying = { "bots list": { items: [botInfo("scout", { replying: true })], total: 1 } };
    expect(await (await asks([{ bot_id: "scout" }], replying)).answer).toBe(true);
    expect(await (await asks([{ bot_id: "analyst" }], replying)).answer).toBe(false);
    expect(await (await asks([{ bot_id: "scout" }], { "bots list": { items: BOTS, total: BOTS.length } })).answer).toBe(false);
    // A plain chat has no agent to ask about.
    const plain = await asks([{ bot_id: null }], replying);
    expect(await plain.answer).toBe(false);
    expect(plain.pc.sent().map(wordsOf)).toEqual(["chat sessions list"]);
  });

  it("a chat the list does not have is asked for by itself; one that is gone does not work", async () => {
    const pc = botsPc({
      "chat sessions list": { items: [] },
      "chat sessions show": (argv: string[]) =>
        argv.at(-1) === "s_old" ? { session: session("s_old", { work: { state: "working", activity: null, since: at, needs: null } }), messages: [] } : { ok: false, error: { code: "CHAT_NOT_FOUND", message: "gone" } },
    });
    const client = createChatClient(pc.transport);
    expect(await client.working("s_old")).toBe(true);
    expect(await client.working("s_gone")).toBe(false);
  });

  it("rejects when the computer did not answer, so nothing goes out on a guess", async () => {
    const pc = botsPc({ "chat sessions list": failure("SERVER", "locked") });
    await expect(createChatClient(pc.transport).working("s_0")).rejects.toBeTruthy();
    await expect(createChatClient(null).working("s_0")).rejects.toBeTruthy();
  });
});

describe("the search", () => {
  it("gives each chat once, with the line that has the words", async () => {
    const hit = (session_id: string, content: string) => ({ message_id: "m", session_id, session_title: `Title ${session_id}`, harness: "claude", model: "sonnet", role: "user", content, created_at: SESSIONS[0]!.updated_at });
    const pc = botsPc({ "chat search": { items: [hit("s_1", "only the title has it"), hit("s_1", "the sharpe is 1.4"), hit("s_2", "a sharpe"), hit("s_1", "sharpe again")] } });
    expect(await createChatClient(pc.transport).search("sharpe")).toEqual([
      { session_id: "s_1", title: "Title s_1", snippet: "the sharpe is 1.4" },
      { session_id: "s_2", title: "Title s_2", snippet: "a sharpe" },
    ]);
    expect(pc.sent()).toEqual([["chat", "search", "--limit", "50", "--", "sharpe"]]);
  });

  it("cuts a long message around the words", () => {
    const text = `${"before ".repeat(40)}the Sharpe ratio${" after".repeat(60)}`;
    const cut = snippetOf(text, "sharpe");
    expect(cut).toMatch(/^…\S.*Sharpe ratio.*…$/);
    expect(cut.length).toBeLessThan(125);
    expect(snippetOf("short\n\n sharpe", "SHARPE")).toBe("short sharpe");
    expect(snippetOf("nothing", "sharpe")).toBe("");
  });
});
