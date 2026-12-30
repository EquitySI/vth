import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  chatHarnessSet,
  chatHarnessesList,
  chatModels,
  chatReasoning,
  chatSearch,
  chatSendArgv,
  chatSessionDelete,
  chatSessionNew,
  chatSessionRename,
  chatSessionShow,
  chatSessionsList,
  startChatSend,
} from "../src/api/commands";
import { dismissJob } from "../src/api/jobs";
import type { ChatEvent } from "../src/design/contract/chat";
import { botChoices, createChatApi, hitsOf, messageOf as chatMessageOf, sendMessage, sessionOf, usageOf } from "../src/screens/chat/client";
import { type DockLoad, HIDDEN, inPickerOrder } from "../src/screens/dock/client";
import { composeDock } from "../src/screens/dock/useDock";
import { type CliEvent, type Envelope, setTransport, type Transport } from "../src/api/transport";

const seen: string[][] = [];

function fake(reply: (argv: string[]) => Envelope, events: CliEvent[] = []): Transport {
  return {
    async run(argv) {
      seen.push(argv);
      return reply(argv);
    },
    stream(argv, onEvent) {
      seen.push(argv);
      const done = (async () => {
        for (const e of events) {
          await Promise.resolve();
          onEvent(e);
        }
        return reply(argv);
      })();
      return { done, cancel: () => {} };
    },
  };
}

afterEach(() => {
  seen.length = 0;
  setTransport(null);
});

describe("chat command wrappers", () => {
  it("chatHarnessesList calls ['chat', 'harnesses']", async () => {
    setTransport(
      fake(() => ({
        ok: true,
        schema: "vt.chat.harnesses.v1",
        data: {
          items: [
            {
              name: "agy",
              display_name: "Antigravity",
              status: "ready",
              detected: true,
              path: "/bin/agy",
              version: "1.0",
              enabled: true,
              default_model: "gemini-3.8-flash-low",
              extra_args: [],
              login_hint: null,
              last_turn: null,
            },
          ],
        },
      })),
    );

    const items = await chatHarnessesList();
    expect(items).toHaveLength(1);
    expect(items[0]?.name).toBe("agy");
    expect(seen[0]).toEqual(["chat", "harnesses"]);
  });

  it("chatHarnessSet passes path, model, enabled and extra args", async () => {
    setTransport(
      fake((argv) => ({
        ok: true,
        schema: "vt.chat.harness_set.v1",
        data: {
          name: argv[3],
          display_name: "Antigravity",
          status: "ready",
          detected: true,
          path: "/custom/agy",
          version: "1.0",
          enabled: true,
          default_model: "gemini-3.8-flash-high",
          extra_args: ["--flag1", "--flag2"],
          login_hint: null,
          last_turn: null,
        },
      })),
    );

    const res = await chatHarnessSet("agy", {
      path: "/custom/agy",
      model: "gemini-3.8-flash-high",
      enabled: true,
      extra_args: ["--flag1", "--flag2"],
    });

    expect(res.name).toBe("agy");
    expect(seen[0]).toEqual([
      "chat",
      "harnesses",
      "set",
      "agy",
      "--path",
      "/custom/agy",
      "--model",
      "gemini-3.8-flash-high",
      "--enable",
      "--arg",
      "--flag1",
      "--arg",
      "--flag2",
    ]);
  });

  it("chatModels queries harness models with source and refresh", async () => {
    setTransport(
      fake(() => ({
        ok: true,
        schema: "vt.chat.models.v1",
        data: {
          harness: "agy",
          items: [{ id: "m1", name: "Model 1", is_default: true, reasoning_levels: ["low", "high"] }],
          source: "live",
          note: null,
        },
      })),
    );

    const modelsRes = await chatModels("agy", true);
    expect(modelsRes.items).toHaveLength(1);
    expect(modelsRes.items[0]?.id).toBe("m1");
    expect(modelsRes.source).toBe("live");
    expect(seen[0]).toEqual(["chat", "models", "agy", "--refresh"]);
  });

  it("chatReasoning queries harness reasoning levels", async () => {
    setTransport(
      fake(() => ({
        ok: true,
        schema: "vt.chat.reasoning.v1",
        data: {
          harness: "codex",
          model: "gpt-6-astra",
          items: ["low", "medium", "high", "max"],
          source: "live",
          note: null,
        },
      })),
    );

    const reasoningRes = await chatReasoning("codex", "gpt-6-astra", true);
    expect(reasoningRes.items).toHaveLength(4);
    expect(reasoningRes.source).toBe("live");
    expect(seen[0]).toEqual(["chat", "reasoning", "codex", "--model", "gpt-6-astra", "--refresh"]);
  });

  it("chatSessions CRUD wrappers build correct arguments", async () => {
    setTransport(
      fake((argv) => {
        const sub = argv[2];
        if (sub === "new") {
          return {
            ok: true,
            schema: "vt.chat.sessions.new.v1",
            data: { id: "s_100", title: "New Chat", harness: "agy", model: "m1" },
          };
        }
        if (sub === "list") {
          return {
            ok: true,
            schema: "vt.chat.sessions.list.v1",
            data: { items: [{ id: "s_100", title: "New Chat" }] },
          };
        }
        if (sub === "show") {
          return {
            ok: true,
            schema: "vt.chat.sessions.show.v1",
            data: { session: { id: argv[3] }, messages: [] },
          };
        }
        if (sub === "rename") {
          return {
            ok: true,
            schema: "vt.chat.sessions.rename.v1",
            data: { id: argv[3], title: argv[4] },
          };
        }
        if (sub === "delete") {
          return {
            ok: true,
            schema: "vt.chat.sessions.delete.v1",
            data: { id: argv[3], deleted: true },
          };
        }
        return { ok: true, schema: "vt.unknown.v1", data: {} };
      }),
    );

    // New
    const newSess = await chatSessionNew({
      harness: "agy",
      model: "m1",
      reasoning: "high",
      title: "New Chat",
      bot: "analyst",
    });
    expect(newSess.id).toBe("s_100");
    expect(seen[seen.length - 1]).toEqual([
      "chat",
      "sessions",
      "new",
      "--bot",
      "analyst",
      "--harness",
      "agy",
      "--model",
      "m1",
      "--reasoning",
      "high",
      "--title",
      "New Chat",
    ]);

    // List with bot
    const listWithBot = await chatSessionsList(20, "analyst");
    expect(listWithBot).toHaveLength(1);
    expect(seen[seen.length - 1]).toEqual(["chat", "sessions", "list", "--limit", "20", "--bot", "analyst"]);

    // List without bot
    const list = await chatSessionsList(20);
    expect(list).toHaveLength(1);
    expect(seen[seen.length - 1]).toEqual(["chat", "sessions", "list", "--limit", "20"]);

    // Show
    const show = await chatSessionShow("s_100");
    expect(show.session.id).toBe("s_100");
    expect(seen[seen.length - 1]).toEqual(["chat", "sessions", "show", "s_100"]);

    // Rename
    const renamed = await chatSessionRename("s_100", "Renamed Title");
    expect(renamed.title).toBe("Renamed Title");
    expect(seen[seen.length - 1]).toEqual(["chat", "sessions", "rename", "s_100", "Renamed Title"]);

    // Delete
    const deleted = await chatSessionDelete("s_100");
    expect(deleted.deleted).toBe(true);
    expect(seen[seen.length - 1]).toEqual(["chat", "sessions", "delete", "s_100"]);
  });

  it("chatSearch queries across messages", async () => {
    setTransport(
      fake(() => ({
        ok: true,
        schema: "vt.chat.search.v1",
        data: { query: "momentum", items: [{ session_id: "s_1", content: "momentum factor" }] },
      })),
    );

    const hits = await chatSearch("momentum", 10);
    expect(hits).toHaveLength(1);
    expect(hits[0]?.content).toBe("momentum factor");
    expect(seen[0]).toEqual(["chat", "search", "momentum", "--limit", "10"]);
  });

  it("chatSendArgv uses the Spec 30 forms with no output flag and `--` before the positionals", () => {
    const outputFlags = ["--ndjson", "--json", "--home"];
    const cases: [Parameters<typeof chatSendArgv>[0], string[]][] = [
      [
        { prompt: "hello", isNew: true, harness: "agy", model: "m1", reasoning: "high" },
        ["chat", "send", "--new", "--harness", "agy", "--model", "m1", "--reasoning", "high", "--", "new", "hello"],
      ],
      [{ prompt: "hello", isNew: true, bot: "analyst" }, ["chat", "send", "--new", "--bot", "analyst", "--", "new", "hello"]],
      [
        { prompt: "hello", isNew: true, bot: "analyst", harness: "claude", model: "sonnet", reasoning: "high" },
        ["chat", "send", "--new", "--bot", "analyst", "--harness", "claude", "--model", "sonnet", "--reasoning", "high", "--", "new", "hello"],
      ],
      [{ sessionId: "s_123", prompt: "continue conversation" }, ["chat", "send", "--", "s_123", "continue conversation"]],
      // An existing session never adds --bot.
      [{ sessionId: "s_123", prompt: "continue conversation", bot: "analyst" }, ["chat", "send", "--", "s_123", "continue conversation"]],
      // A text that looks like an option stays a positional.
      [{ sessionId: "s_123", prompt: "--json" }, ["chat", "send", "--", "s_123", "--json"]],
      [{ prompt: "-", isNew: true }, ["chat", "send", "--new", "--", "new", "-"]],
      // No session id means a new session.
      [{ sessionId: null, prompt: "new" }, ["chat", "send", "--new", "--", "new", "new"]],
    ];
    for (const [body, argv] of cases) {
      const got = chatSendArgv(body);
      expect(got).toEqual(argv);
      const dash = got.indexOf("--");
      expect(got.slice(0, dash).some((a) => outputFlags.includes(a))).toBe(false);
      expect(got.slice(dash + 1)).toHaveLength(2);
    }
  });

  it("startChatSend starts a job with stream events", async () => {
    const events: CliEvent[] = [
      { event: "start" },
      { event: "delta", text: "hi " },
      { event: "delta", text: "there" },
    ];
    setTransport(
      fake(
        () => ({
          ok: true,
          schema: "vt.chat.send.v1",
          data: {
            session: { id: "s_1" },
            message: { content: "hi there" },
            conversation_id: "c-1",
          },
        }),
        events,
      ),
    );

    const donePromise = new Promise<string>((resolve) => {
      const jobId = startChatSend(
        { prompt: "hello", isNew: true, harness: "agy", model: "m1", reasoning: "high" },
        (job) => {
          expect(job.state).toBe("succeeded");
          dismissJob(job.id);
          resolve(job.id);
        },
      );
      expect(jobId).toBeDefined();
    });

    await donePromise;
    expect(seen[0]).toEqual([
      "chat",
      "send",
      "--new",
      "--harness",
      "agy",
      "--model",
      "m1",
      "--reasoning",
      "high",
      "--",
      "new",
      "hello",
    ]);
  });
});

describe("the Chat and Bot Dock clients", () => {
  const raw = { id: "s_1", harness: "claude", model: "m1", reasoning: null, conversation_id: null, title: "T", created_at: "2026-11-30T09:00:00Z", updated_at: "2026-11-30T09:30:00Z", message_count: 2, bot_id: "analyst", schedule_id: "morning-report", home: false, home_until: null };

  it("sessionOf adds the schedule run only for a scheduled session", () => {
    expect(sessionOf(raw, { name: "Morning report", trigger: "schedule" }).schedule_run).toEqual({ schedule_name: "Morning report", started_at: "2026-11-30T09:00:00Z", trigger: "schedule" });
    expect(sessionOf(raw).schedule_run).toBeUndefined();
    expect(sessionOf({ ...raw, schedule_id: null }, { name: "x", trigger: "manual" }).schedule_run).toBeUndefined();
    expect(sessionOf({ ...raw, home: true }).home).toBe(true);
  });

  it("messageOf keeps the facts of the page that went with a message and never its text", () => {
    const context = { url: "/paper", kind: "page", summary: ["page /paper"], bytes: 4, truncated: false, redacted: 1, sent_to: "claude", text: "secret page text" };
    const row = chatMessageOf({ id: "m", session_id: "s_1", role: "user", content: "hi", created_at: "2026-11-30T09:00:00Z", context } as never);
    expect(row.context).toEqual({ url: "/paper", kind: "page", summary: ["page /paper"], bytes: 4, truncated: false, redacted: 1, sent_to: "claude" });
    expect(JSON.stringify(row)).not.toContain("secret page text");
    expect(chatMessageOf({ id: "m", session_id: "s_1", role: "assistant", content: "x", created_at: "2026-11-30T09:00:00Z" } as never).context).toBeNull();
  });

  it("usageOf keeps the three figures and nothing else", () => {
    expect(usageOf({ input_tokens: 10, output_tokens: 5, total_cost_usd: 0.01, other: 1 })).toEqual({ input_tokens: 10, output_tokens: 5, total_cost_usd: 0.01 });
    expect(usageOf({ input_tokens: "10" })).toBeNull();
    expect(usageOf(null)).toBeNull();
    expect(usageOf({ output_tokens: Number.NaN })).toBeNull();
  });

  it("botChoices gives each agent its mark, with a colour of one's own", async () => {
    setTransport(fake((argv) => ({ ok: true, schema: "vt.ok.v1", data: argv[1] === "list" ? { items: [{ id: "analyst", name: "Analyst", enabled: true }] } : { bot_id: "analyst", style: 3, tint: null, custom: "#2f6f9f", picture: null } })));
    expect((await botChoices(new Map()))[0]?.avatar).toMatchObject({ style: 3, tint: null, custom: "#2f6f9f" });
  });

  it("hitsOf lists a chat once, with its newest matching line and its bot", () => {
    const found = [
      { session_id: "s_1", session_title: "A", content: "old   line", created_at: "2026-11-01T00:00:00Z" },
      { session_id: "s_1", session_title: "A", content: "new\nline", created_at: "2026-11-02T00:00:00Z" },
      { session_id: "s_2", session_title: "B", content: "x", created_at: "2026-11-03T00:00:00Z" },
    ];
    const hits = hitsOf(found, new Map([["s_1", "analyst"]]));
    expect(hits).toEqual([
      { session_id: "s_1", title: "A", bot_id: "analyst", updated_at: "2026-11-02T00:00:00Z", snippet: "new line" },
      { session_id: "s_2", title: "B", bot_id: null, updated_at: "2026-11-03T00:00:00Z", snippet: "x" },
    ]);
  });

  it("sendMessage sends the harness, the model and the page before the text, and streams the text so far", async () => {
    const message = { id: "m_2", session_id: "s_1", role: "assistant", content: "echo: hi", created_at: "2026-11-30T09:00:01Z" };
    setTransport(
      fake(() => ({ ok: true, schema: "vt.chat.send.v1", data: { session: raw, message, usage: { input_tokens: 3 } } }), [
        { event: "delta", text: "echo" },
        { event: "delta", text: ": hi" },
      ]),
    );
    const parts: string[] = [];
    const result = await sendMessage("s_1", "hi", (text) => parts.push(text), undefined, { harness: "claude", model: "m1", context_url: "/paper" });
    expect(seen[0]).toEqual(["chat", "send", "--harness", "claude", "--model", "m1", "--context-url", "/paper", "--", "s_1", "hi"]);
    expect(parts).toEqual(["echo", "echo: hi"]);
    expect(result.message.content).toBe("echo: hi");
    expect(result.usage).toEqual({ input_tokens: 3, output_tokens: undefined, total_cost_usd: undefined });
  });

  it("sendMessage leaves the model to the harness for 'default' and rejects a reply without a message", async () => {
    setTransport(fake(() => ({ ok: true, schema: "vt.chat.send.v1", data: {} })));
    await expect(sendMessage("s_1", "hi", () => {}, undefined, { model: "default" })).rejects.toBeDefined();
    expect(seen[0]).toEqual(["chat", "send", "--", "s_1", "hi"]);
  });

  it("inPickerOrder puts Home first, the other sessions newest first and History last", () => {
    const at = (id: string, updated: string, home_until: string | null = null) => ({ ...raw, id, updated_at: updated, home_until });
    const home = at("h", "2026-11-01T00:00:00Z");
    const order = inPickerOrder(home, [at("old", "2026-11-02T00:00:00Z"), home, at("hist", "2026-11-09T00:00:00Z", "2026-11-09T00:00:00Z"), at("new", "2026-11-05T00:00:00Z")]);
    expect(order.map((session) => session.id)).toEqual(["h", "new", "old", "hist"]);
  });
});

describe("a turn another window runs", () => {
  const at = "2026-11-30T09:00:00Z";
  const session = { id: "s_1", harness: "claude", model: "m1", reasoning: null, conversation_id: null, title: "T", created_at: at, updated_at: at, message_count: 1, bot_id: null, schedule_id: null, home: false };
  const question = { id: "m_1", session_id: "s_1", role: "user", content: "Rank the alphas", created_at: at };
  const answer = { id: "m_2", session_id: "s_1", role: "assistant", content: "mom_demo is first.", created_at: at };
  const call = (state: string, over: object = {}) => ({ id: "1", kind: "tool", at, name: "Bash", input: "vth runs list", state, message_id: "m_1", ...over });
  const thought = { id: "2", kind: "reasoning", at, text: "Sharpe first", message_id: "m_1" };
  /** What `chat sessions show` answers now; null is a PC that cannot be reached. */
  let shown: { session: object; messages: object[]; items?: object[] } | null;
  let events: ChatEvent[];
  let leave: () => void;

  const chat = (state: string | null, messages: object[], items: object[]) => ({
    session: { ...session, message_count: messages.length, ...(state === null ? {} : { work: { state, activity: null, since: at, needs: null } }) },
    messages,
    items,
  });
  const reads = () => seen.filter((argv) => argv.join(" ") === "chat sessions show s_1").length;
  const pass = (ms: number) => vi.advanceTimersByTimeAsync(ms);
  const rows = () => events.flatMap((event) => (event.type === "item" ? [`${event.item.message_id}:${event.item.id} ${event.item.state ?? event.item.kind}`] : []));

  function open() {
    setTransport({
      // A turn of this window runs until the test is over.
      stream: () => ({ done: new Promise(() => undefined), cancel: () => undefined }),
      async run(argv) {
        seen.push(argv);
        if (argv.join(" ").startsWith("chat sessions list")) return { ok: true, schema: "vt.chat.sessions.list.v1", data: { items: [session] } };
        if (argv.join(" ").startsWith("chat sessions show")) {
          if (shown === null) throw new Error("connection lost");
          return { ok: true, schema: "vt.chat.sessions.show.v1", data: structuredClone(shown) };
        }
        return { ok: true, schema: "vt.ok.v1", data: { items: [] } };
      },
    });
    const api = createChatApi();
    leave = api.subscribe((event) => events.push(event));
    return api;
  }

  beforeEach(() => {
    vi.useFakeTimers();
    events = [];
    leave = () => undefined;
  });

  afterEach(() => {
    leave();
    vi.useRealTimers();
  });

  it("is read every 2 s: each new or changed row is one event, then the answer, then it is over", async () => {
    shown = chat("working", [question], [call("running")]);
    const view = await open().view("s_1");
    expect(view.turn.state).toBe("streaming");
    expect(reads()).toBe(1);
    await pass(1_900);
    expect(reads()).toBe(1);
    await pass(100);
    expect(reads()).toBe(2);
    // The page has the call from its own read, so it is not sent again.
    expect(events).toEqual([]);

    shown = chat("working", [question], [call("done", { output: "3 runs", ms: 4200 }), thought]);
    await pass(2_000);
    expect(rows()).toEqual(["m_1:1 done", "m_1:2 reasoning"]);
    expect(events[0]).toMatchObject({ type: "item", session_id: "s_1", item: { ms: 4200 } });
    await pass(4_000);
    expect(events).toHaveLength(2);

    shown = chat("done", [question, answer], [call("done", { output: "3 runs", ms: 4200 }), thought]);
    await pass(2_000);
    expect(events.slice(2)).toEqual([
      { type: "message", session_id: "s_1", message: expect.objectContaining({ id: "m_2", content: "mom_demo is first." }) },
      { type: "turn", session_id: "s_1", turn: { state: "idle", text: "", error: null } },
    ]);
    const before = reads();
    await pass(20_000);
    expect(reads()).toBe(before);
  });

  it("a read that fails sends nothing and is done again after 2 s", async () => {
    shown = chat("working", [question], [call("running")]);
    await open().view("s_1");
    shown = null;
    await pass(4_000);
    expect(reads()).toBe(3);
    expect(events).toEqual([]);
    shown = chat("working", [question], [call("done"), thought]);
    await pass(2_000);
    expect(rows()).toEqual(["m_1:1 done", "m_1:2 reasoning"]);
  });

  it("a row that a later read of the page did not have yet is sent again", async () => {
    shown = chat("working", [question], [call("running")]);
    const api = open();
    await api.view("s_1");
    shown = chat("working", [question], [call("running"), thought]);
    await pass(2_000);
    expect(rows()).toEqual(["m_1:2 reasoning"]);
    shown = chat("working", [question], [call("running")]);
    await api.view("s_1");
    shown = chat("working", [question], [call("running"), thought]);
    await pass(2_000);
    expect(rows()).toEqual(["m_1:2 reasoning", "m_1:2 reasoning"]);
  });

  it("is not read for a turn this window sent, a chat that is not working, or an older server", async () => {
    shown = chat("working", [question], []);
    const api = open();
    void api.send("s_1", "Rank the alphas", () => undefined, undefined).catch(() => undefined);
    expect((await api.view("s_1")).turn.state).toBe("idle");
    for (const state of ["done", "waiting", "failed", null]) {
      shown = chat(state, [question], []);
      expect((await api.view("s_1")).turn.state).toBe("idle");
    }
    const before = reads();
    await pass(10_000);
    expect(reads()).toBe(before);
    expect(events).toEqual([]);
  });

  it("ends with the page that asked", async () => {
    shown = chat("working", [question], []);
    await open().view("s_1");
    leave();
    await pass(10_000);
    expect(reads()).toBe(1);
  });
});

describe("the pictures of a session", () => {
  const ready = (id: string) => ({ id, ref: `img:${id}`, state: "ready", mime: "image/png", bytes: 4, width: 640, height: 360 });

  it("are listed once, and only the ready ones are asked for, at most 20 in a call", async () => {
    const ids = Array.from({ length: 45 }, (_, at) => `p${at}`);
    const listed = [...ids.map(ready), { id: "big", ref: "img:big", state: "too_large" }, { id: "text", ref: "img:text", state: "not_picture" }, ready("unnamed")];
    setTransport(
      fake((argv) => {
        const asked = argv.slice(4);
        return { ok: true, schema: "vt.chat.pictures.v1", data: { session_id: "s_1", pictures: asked.length === 0 ? listed : asked.map((id) => ({ ...ready(id), base64: "iVBORw==" })) } };
      }),
    );
    const found = await createChatApi().pictures!("s_1", [...ids, "big", "text", "gone"]);
    expect(seen[0]).toEqual(["chat", "pictures", "--", "s_1"]);
    expect(seen.slice(1).map((argv) => argv.length - 4)).toEqual([20, 20, 5]);
    expect(seen.slice(1).flatMap((argv) => argv.slice(4))).toEqual(ids);
    expect(found).toHaveLength(48);
    expect(found[0]).toEqual({ id: "p0", src: "data:image/png;base64,iVBORw==", width: 640, height: 360 });
    expect(found.slice(45).map((picture) => [picture.id, picture.src, picture.preview])).toEqual([["big", "", "failed"], ["text", "", "failed"], ["gone", "", "failed"]]);
  });

  it("have failed when the PC refuses or sends something else than a picture; a lost connection is told apart", async () => {
    setTransport(fake(() => ({ ok: false, schema: "vt.error.v1", error: { code: "SCOPE_FORBIDDEN", message: "no" } })));
    expect(await createChatApi().pictures!("s_1", ["p"])).toEqual([expect.objectContaining({ id: "p", src: "", preview: "failed" })]);
    setTransport(fake(() => ({ ok: true, schema: "vt.chat.pictures.v1", data: { session_id: "s_1", pictures: [{ ...ready("p"), mime: "image/svg+xml", base64: "PHN2Zz4=" }] } })));
    expect(await createChatApi().pictures!("s_1", ["p"])).toEqual([expect.objectContaining({ id: "p", src: "", preview: "failed" })]);
    setTransport({ ...fake(() => ({ ok: true, schema: "vt.ok.v1", data: {} })), run: () => Promise.reject(new Error("connection lost")) });
    await expect(createChatApi().pictures!("s_1", ["p"])).rejects.toBeDefined();
  });
});

describe("composeDock", () => {
  const bot = { id: "father", name: "Father", enabled: true, harness: "claude" };
  const stored = { bot, sessions: [], active_session: "s_1", messages: [{ id: "m_1", role: "user" as const, content: "earlier", created_at: "2026-11-30T09:00:00Z", harness: "claude", context: null }], harness_ready: true };
  const load: DockLoad = { view: stored, bots: [], harnesses: [{ name: "claude", display_name: "Claude", ready: true, models: ["default"] }] as never, server_name: null };
  const turn = (change: Partial<Record<string, unknown>> = {}) => ({ id: 1, bot: "father", session: "s_1", text: "hi", base: 1, page: "/paper", at: "2026-11-30T09:01:00Z", state: "streaming", streamed: "ec", error: null, seconds: 0, reply: null, ...change }) as never;

  it("shows nothing while the dock is hidden", () => {
    expect(composeDock(HIDDEN, null, { sendContext: true, page: "/paper" }, null)).toBeNull();
  });

  it("lays the running turn over the stored messages and keeps the page it was sent with", () => {
    const view = composeDock(load, turn(), { sendContext: false, page: "/data" }, null);
    expect(view?.messages.map((message) => message.content)).toEqual(["earlier", "hi"]);
    expect(view?.turn).toEqual({ state: "streaming", text: "ec", error: null });
    expect(view?.context_line).toEqual({ on: true, url: "/paper", sent_to: "claude" });
  });

  it("does not show the message twice once the PC stored it", () => {
    const two: DockLoad = { ...load, view: { ...stored, messages: [...stored.messages, { ...stored.messages[0]!, id: "m_2", content: "hi" }] } };
    expect(composeDock(two, turn(), { sendContext: true, page: "/paper" }, null)?.messages).toHaveLength(2);
  });

  it("follows the switch and the page when no turn runs", () => {
    const view = composeDock(load, null, { sendContext: false, page: "/data" }, null);
    expect(view?.turn).toBeNull();
    expect(view?.context_line).toEqual({ on: false, url: "/data", sent_to: "claude" });
  });
});
