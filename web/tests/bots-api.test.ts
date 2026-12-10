import { afterEach, describe, expect, it } from "vitest";
import {
  agentReset,
  agentSet,
  agentShow,
  botCreate,
  botDelete,
  botEdit,
  botMove,
  botSetEnabled,
  botShow,
  botsAudit,
  botsList,
  defaultName,
  departmentCreate,
  departmentDelete,
  departmentEdit,
  departmentShow,
  departmentsList,
  fileDelete,
  fileRead,
  filesList,
  fileWrite,
  memoryAppend,
  memoryDelete,
  memoryList,
  memorySet,
  memoryShow,
  skillDelete,
  skillsList,
  skillSet,
  skillShow,
  validateBotId,
} from "../src/api/bots";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";

const seen: { argv: string[]; stdin?: string }[] = [];

function call(i: number): { argv: string[]; stdin?: string } {
  const entry = seen[i];
  if (!entry) throw new Error(`Missing call at index ${i}`);
  return entry;
}

function fakeTransport(reply: (argv: string[], stdin?: string) => Envelope): Transport {
  return {
    async run(argv, stdin) {
      seen.push({ argv, stdin });
      return reply(argv, stdin);
    },
    stream() {
      throw new Error("stream not implemented for fake");
    },
  };
}

afterEach(() => {
  seen.length = 0;
  setTransport(null);
});

describe("bots and departments API wrapper", () => {
  it("validates bot and department ids and derives default names", () => {
    // Valid
    expect(validateBotId("ab")).toBeNull();
    expect(validateBotId("a1")).toBeNull();
    expect(validateBotId("risk-desk")).toBeNull();
    expect(validateBotId("a".repeat(32))).toBeNull();

    // Invalid
    expect(validateBotId("")).not.toBeNull();
    expect(validateBotId("a")).not.toBeNull(); // 1 char
    expect(validateBotId("A")).not.toBeNull();
    expect(validateBotId("1a")).not.toBeNull();
    expect(validateBotId("a-")).not.toBeNull();
    expect(validateBotId("a--b")).not.toBeNull();
    expect(validateBotId("a_b")).not.toBeNull();
    expect(validateBotId("a b")).not.toBeNull();
    expect(validateBotId("a".repeat(33))).not.toBeNull();

    // Reserved
    expect(validateBotId("father")).toContain("reserved");
    expect(validateBotId("admin")).toContain("reserved");
    expect(validateBotId("con")).toContain("reserved");
    expect(validateBotId("trash")).toContain("reserved");

    // defaultName
    expect(defaultName("risk-desk")).toBe("Risk desk");
    expect(defaultName("analyst")).toBe("Analyst");
    expect(defaultName("")).toBe("");
  });

  describe("bots commands", () => {
    it("botsList", async () => {
      setTransport(fakeTransport(() => ({ ok: true, schema: "vt.bots.list.v1", data: { items: [], total: 0 } })));

      await botsList();
      expect(call(0).argv).toEqual(["bots", "list"]);

      await botsList({ department: "research" });
      expect(call(1).argv).toEqual(["bots", "list", "--department", "research"]);

      await botsList({ unassigned: true });
      expect(call(2).argv).toEqual(["bots", "list", "--unassigned"]);
    });

    it("botShow", async () => {
      setTransport(fakeTransport(() => ({ ok: true, schema: "vt.bots.show.v1", data: {} })));
      await botShow("analyst");
      expect(call(0).argv).toEqual(["bots", "show", "--", "analyst"]);
    });

    it("botCreate", async () => {
      setTransport(fakeTransport(() => ({ ok: true, schema: "vt.bots.create.v1", data: {} })));
      await botCreate({
        id: "analyst",
        name: "Analyst",
        description: "Reads runs",
        department: "research",
        harness: "claude",
        model: "sonnet",
        reasoning: "high",
        platformAccess: "read",
        args: ["--flag1", "--flag2"],
      });
      expect(call(0).argv).toEqual([
        "bots",
        "create",
        "--name",
        "Analyst",
        "--description",
        "Reads runs",
        "--department",
        "research",
        "--harness",
        "claude",
        "--model",
        "sonnet",
        "--reasoning",
        "high",
        "--platform-access",
        "read",
        "--arg",
        "--flag1",
        "--arg",
        "--flag2",
        "--",
        "analyst",
      ]);
    });

    it("botEdit", async () => {
      setTransport(fakeTransport(() => ({ ok: true, schema: "vt.bots.edit.v1", data: {} })));
      await botEdit("analyst", {
        name: "New Name",
        description: "New Desc",
        harness: "agy",
        model: "flash",
        clearReasoning: true,
        platformAccess: "none",
        args: ["--arg1"],
      });
      expect(call(0).argv).toEqual([
        "bots",
        "edit",
        "--name",
        "New Name",
        "--description",
        "New Desc",
        "--harness",
        "agy",
        "--model",
        "flash",
        "--clear-reasoning",
        "--platform-access",
        "none",
        "--arg",
        "--arg1",
        "--",
        "analyst",
      ]);

      await botEdit("analyst", {
        clearModel: true,
        clearArgs: true,
      });
      expect(call(1).argv).toEqual(["bots", "edit", "--clear-model", "--clear-args", "--", "analyst"]);
    });

    it("botSetEnabled", async () => {
      setTransport(fakeTransport(() => ({ ok: true, schema: "vt.bots.state.v1", data: {} })));
      await botSetEnabled("analyst", true);
      expect(call(0).argv).toEqual(["bots", "enable", "--", "analyst"]);

      await botSetEnabled("analyst", false);
      expect(call(1).argv).toEqual(["bots", "disable", "--", "analyst"]);
    });

    it("botDelete", async () => {
      setTransport(fakeTransport(() => ({ ok: true, schema: "vt.bots.delete.v1", data: {} })));
      await botDelete("analyst");
      expect(call(0).argv).toEqual(["bots", "delete", "--", "analyst"]);

      await botDelete("analyst", true);
      expect(call(1).argv).toEqual(["bots", "delete", "--purge", "--", "analyst"]);
    });

    it("botMove", async () => {
      setTransport(fakeTransport(() => ({ ok: true, schema: "vt.bots.move.v1", data: {} })));
      await botMove("analyst", { department: "ops", position: 2 });
      expect(call(0).argv).toEqual(["bots", "move", "--department", "ops", "--position", "2", "--", "analyst"]);

      await botMove("analyst", { unassigned: true });
      expect(call(1).argv).toEqual(["bots", "move", "--unassigned", "--", "analyst"]);
    });

    it("agentShow, agentSet, agentReset", async () => {
      setTransport(fakeTransport(() => ({ ok: true, schema: "vt.bots.agent.show.v1", data: {} })));
      await agentShow("analyst");
      expect(call(0).argv).toEqual(["bots", "agent", "show", "--", "analyst"]);

      await agentSet("analyst", "instruction content", "sha123");
      expect(call(1).argv).toEqual(["bots", "agent", "set", "--if-match", "sha123", "--", "analyst", "-"]);
      expect(call(1).stdin).toBe("instruction content");

      await agentReset("analyst");
      expect(call(2).argv).toEqual(["bots", "agent", "reset", "--", "analyst"]);
    });

    it("skills commands", async () => {
      setTransport(fakeTransport(() => ({ ok: true, schema: "vt.bots.skills.list.v1", data: {} })));
      await skillsList("analyst");
      expect(call(0).argv).toEqual(["bots", "skills", "list", "--", "analyst"]);

      await skillShow("analyst", "weekly");
      expect(call(1).argv).toEqual(["bots", "skills", "show", "--", "analyst", "weekly"]);

      await skillSet("analyst", "weekly", "skill content", "sha456");
      expect(call(2).argv).toEqual([
        "bots",
        "skills",
        "set",
        "--if-match",
        "sha456",
        "--",
        "analyst",
        "weekly",
        "-",
      ]);
      expect(call(2).stdin).toBe("skill content");

      await skillDelete("analyst", "weekly");
      expect(call(3).argv).toEqual(["bots", "skills", "delete", "--", "analyst", "weekly"]);
    });

    it("memory commands", async () => {
      setTransport(fakeTransport(() => ({ ok: true, schema: "vt.bots.memory.list.v1", data: {} })));
      await memoryList("analyst");
      expect(call(0).argv).toEqual(["bots", "memory", "list", "--", "analyst"]);

      await memoryShow("analyst");
      expect(call(1).argv).toEqual(["bots", "memory", "show", "--", "analyst"]);

      await memoryShow("analyst", "notes.md");
      expect(call(2).argv).toEqual(["bots", "memory", "show", "--", "analyst", "notes.md"]);

      await memorySet("analyst", "notes.md", "memory content", "sha789");
      expect(call(3).argv).toEqual([
        "bots",
        "memory",
        "set",
        "--if-match",
        "sha789",
        "--",
        "analyst",
        "notes.md",
        "-",
      ]);
      expect(call(3).stdin).toBe("memory content");

      await memoryAppend("analyst", "a note line", "notes.md");
      expect(call(4).argv).toEqual([
        "bots",
        "memory",
        "append",
        "--file",
        "notes.md",
        "--",
        "analyst",
        "a note line",
      ]);

      await memoryDelete("analyst", "notes.md");
      expect(call(5).argv).toEqual(["bots", "memory", "delete", "--", "analyst", "notes.md"]);
    });

    it("files commands", async () => {
      setTransport(fakeTransport(() => ({ ok: true, schema: "vt.bots.files.list.v1", data: {} })));
      await filesList("analyst", "sub/dir");
      expect(call(0).argv).toEqual(["bots", "files", "list", "--path", "sub/dir", "--", "analyst"]);

      await fileRead("analyst", "data.bin", true);
      expect(call(1).argv).toEqual(["bots", "files", "read", "--base64", "--", "analyst", "data.bin"]);

      await fileWrite("analyst", "data.bin", "b64data", { base64: true, ifMatch: "shaxyz" });
      expect(call(2).argv).toEqual([
        "bots",
        "files",
        "write",
        "--base64",
        "--if-match",
        "shaxyz",
        "--",
        "analyst",
        "data.bin",
        "-",
      ]);
      expect(call(2).stdin).toBe("b64data");

      await fileDelete("analyst", "sub/dir", true);
      expect(call(3).argv).toEqual(["bots", "files", "delete", "--recursive", "--", "analyst", "sub/dir"]);
    });

    it("botsAudit", async () => {
      setTransport(fakeTransport(() => ({ ok: true, schema: "vt.bots.audit.v1", data: {} })));
      await botsAudit({ limit: 50, actor: "user", target: "analyst" });
      expect(call(0).argv).toEqual(["bots", "audit", "--limit", "50", "--actor", "user", "--target", "analyst"]);
    });
  });

  describe("departments commands", () => {
    it("departmentsList", async () => {
      setTransport(fakeTransport(() => ({ ok: true, schema: "vt.departments.list.v1", data: { items: [], unassigned: [] } })));
      await departmentsList();
      expect(call(0).argv).toEqual(["departments", "list"]);
    });

    it("departmentShow", async () => {
      setTransport(fakeTransport(() => ({ ok: true, schema: "vt.departments.show.v1", data: {} })));
      await departmentShow("research");
      expect(call(0).argv).toEqual(["departments", "show", "--", "research"]);
    });

    it("departmentCreate", async () => {
      setTransport(fakeTransport(() => ({ ok: true, schema: "vt.departments.create.v1", data: {} })));
      await departmentCreate({
        id: "ops",
        name: "Operations",
        description: "Ops team",
        position: 1,
      });
      expect(call(0).argv).toEqual([
        "departments",
        "create",
        "--name",
        "Operations",
        "--description",
        "Ops team",
        "--position",
        "1",
        "--",
        "ops",
      ]);
    });

    it("departmentEdit", async () => {
      setTransport(fakeTransport(() => ({ ok: true, schema: "vt.departments.edit.v1", data: {} })));
      await departmentEdit("research", {
        name: "Research Team",
        description: "New desc",
        head: "analyst",
        position: 0,
      });
      expect(call(0).argv).toEqual([
        "departments",
        "edit",
        "--name",
        "Research Team",
        "--description",
        "New desc",
        "--head",
        "analyst",
        "--position",
        "0",
        "--",
        "research",
      ]);

      await departmentEdit("research", {
        clearHead: true,
      });
      expect(call(1).argv).toEqual(["departments", "edit", "--clear-head", "--", "research"]);
    });

    it("departmentDelete", async () => {
      setTransport(fakeTransport(() => ({ ok: true, schema: "vt.departments.delete.v1", data: {} })));
      await departmentDelete("research", { moveTo: "ops" });
      expect(call(0).argv).toEqual(["departments", "delete", "--move-to", "ops", "--", "research"]);

      await departmentDelete("research", { force: true });
      expect(call(1).argv).toEqual(["departments", "delete", "--force", "--", "research"]);
    });
  });
});

// The design's `BotsApi` over these calls (Spec 31 section 7, Spec 39 section 8): what the screens ask and how a
// refusal reaches them.
describe("the bots screens' client", () => {
  const info = (id: string, over: Record<string, unknown> = {}) => ({
    id,
    name: id,
    description: "",
    kind: "bot",
    enabled: true,
    department: null,
    is_head: false,
    harness: { name: null, model: null, reasoning: null, extra_args: [] },
    platform_access: "read",
    dir: `bots/${id}`,
    created_at: "2026-11-22T05:00:00Z",
    updated_at: "2026-11-22T05:00:00Z",
    stats: { skills: 0, memory_files: 1, memory_bytes: 9, files: 0, files_bytes: 0, over_limit: false },
    ...over,
  });
  const dept = (id: string, members: string[], position: number, head: string | null = null) => ({
    id,
    name: id,
    description: "",
    head,
    members,
    position,
    created_at: "2026-11-22T05:00:00Z",
    updated_at: "2026-11-22T05:00:00Z",
  });
  const session = (id: string, bot: string | null, at: string) =>
    ({ id, title: id, bot_id: bot, updated_at: at, created_at: at, message_count: 1, schedule_id: null, home: false, home_until: null, harness: "claude", model: "", reasoning: null, conversation_id: null }) as never;

  it("orders the bots as the page shows them: the chief, each department's members in order, then the rest", async () => {
    const { viewOf } = await import("../src/screens/bots/client");
    const bots = [info("loose"), info("b", { department: "two" }), info("father", { kind: "father" }), info("a", { department: "one", is_head: true }), info("c", { department: "one" })] as never[];
    const view = viewOf(bots, [dept("two", ["b"], 1), dept("one", ["c", "a"], 0, "a")] as never[], []);
    expect(view.items.map((bot) => bot.id)).toEqual(["father", "c", "a", "b", "loose"]);
    expect(view.departments).toEqual([
      { id: "one", name: "one", head: "a" },
      { id: "two", name: "two", head: null },
    ]);
  });

  it("gives each bot its newest conversation and none when it has none", async () => {
    const { viewOf } = await import("../src/screens/bots/client");
    const view = viewOf([info("a"), info("b")] as never[], [], [session("s2", "a", "2026-11-23T02:00:00Z"), session("s1", "a", "2026-11-22T02:00:00Z"), session("plain", null, "2026-11-23T03:00:00Z")]);
    expect(view.items.find((bot) => bot.id === "a")?.latest_session).toEqual({ id: "s2", title: "s2", updated_at: "2026-11-23T02:00:00Z" });
    expect(view.items.find((bot) => bot.id === "b")?.latest_session).toBeNull();
  });

  it("adds the own skills that do not parse to the skills the profile lists", async () => {
    const { skillRowsOf } = await import("../src/screens/bots/client");
    const rows = skillRowsOf(
      { skills: [{ name: "weekly", description: "d", source: "own", path: ".agents/skills/weekly/SKILL.md" }] },
      [
        { name: "weekly", description: "d", source: "own", valid: true, problem: null },
        { name: "broken", description: "", source: "own", valid: false, problem: "name is missing" },
      ],
    );
    expect(rows.map((row) => [row.name, row.valid, row.problem])).toEqual([
      ["weekly", true, null],
      ["broken", false, "name is missing"],
    ]);
    expect(rows[1]?.path).toBe(".agents/skills/broken/SKILL.md");
  });

  it("refuses to clear a harness before it writes anything, and sends no id from a new bot", async () => {
    const { createBotsApi } = await import("../src/screens/bots/client");
    setTransport(fakeTransport(() => ({ ok: true, schema: "vt.ok.v1", data: info("x") })));
    const api = createBotsApi();
    await expect(api.saveProfile("x", { general: { harness: null }, files: { "SOUL.md": { text: "t", sha256: "s" } } })).rejects.toMatchObject({ view: { code: "USAGE" } });
    expect(seen).toHaveLength(0);

    await api.create({ template: "quant-researcher", id: "ignored", name: "", department: null, harness: null });
    expect(seen[0]?.argv).toEqual(["bots", "create", "--template", "quant-researcher"]);
  });

  it("keeps the code of a refusal, so a screen can tell a missing bot from a busy one", async () => {
    const { createBotsApi } = await import("../src/screens/bots/client");
    setTransport(fakeTransport(() => ({ ok: false, schema: "vt.error.v1", error: { code: "BOT_NOT_FOUND", message: "bot 'ghost' does not exist" } })));
    await expect(createBotsApi().show("ghost")).rejects.toMatchObject({ view: { code: "BOT_NOT_FOUND", message: "bot 'ghost' does not exist", command: "bots" } });
  });
});
