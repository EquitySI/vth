import { agentToStart, engineToStart, isNewChat, newChatAddress, startOptions } from "../newChat";
import { levelIn, levelLine, levelName, modelIn } from "../modelSheet";
import { AGENTS, CHIEF, CLAUDE, CODEX, HARNESSES, RESEARCHER, agent } from "./newChatParts";

// What a new chat starts with: who answers, on which model, and what the first message names.

const NONE = { harness: null, model: null };
const CHIEF_OWN = { harness: "claude", model: "sonnet", level: "medium" };

describe("the address of a new chat", () => {
  it("carries words for the message box", () => {
    expect(newChatAddress()).toBe("/chat?new=1");
    expect(newChatAddress("a & b")).toBe("/chat?new=1&draft=a%20%26%20b");
  });

  it("is a new chat with a draft or an agent too, and never when a chat is named", () => {
    expect([{ new: "1" }, { draft: "hi" }, { agent: "father" }].map(isNewChat)).toEqual([true, true, true]);
    expect([{}, { session: "s_1" }, { session: "s_1", draft: "hi" }, { show: "waiting" }].map(isNewChat)).toEqual([false, false, false, false]);
  });
});

describe("who answers", () => {
  it("is the agent of the address, then the device's default, then the chief; never one that is off", () => {
    expect(agentToStart(AGENTS, "researcher", "father")?.id).toBe("researcher");
    expect(agentToStart(AGENTS, null, "researcher")?.id).toBe("researcher");
    expect(agentToStart(AGENTS, null, null)?.id).toBe("father");
    expect(agentToStart(AGENTS, "risk", null)?.id).toBe("father");
    expect(agentToStart(AGENTS, "gone", "gone too")?.id).toBe("father");
    expect(agentToStart([], null, null)).toBeNull();
  });
});

describe("the model", () => {
  it("is the device's default before the agent's own", () => {
    expect(engineToStart(HARNESSES, CHIEF, NONE)).toEqual(CHIEF_OWN);
    expect(engineToStart(HARNESSES, RESEARCHER, NONE)).toEqual({ harness: "claude", model: "opus", level: "high" });
    expect(engineToStart(HARNESSES, CHIEF, { harness: "codex", model: "gpt-codex-mini" })).toEqual({ harness: "codex", model: "gpt-codex-mini", level: "medium" });
  });

  it("is the agent's own when the default is not signed in or gone: the default counts as a whole", () => {
    expect(engineToStart(HARNESSES, CHIEF, { harness: "antigravity", model: null })).toEqual(CHIEF_OWN);
    expect(engineToStart(HARNESSES, CHIEF, { harness: "codex", model: "gone" })).toEqual(CHIEF_OWN);
    expect(engineToStart(HARNESSES, CHIEF, { harness: "not there", model: null })).toEqual(CHIEF_OWN);
  });

  it("is that of the first ready harness for a plain chat, and still names one when none is ready", () => {
    expect(engineToStart(HARNESSES, null, NONE).harness).toBe("claude");
    expect(engineToStart([{ ...CLAUDE, state: "off" }, CODEX], null, NONE).harness).toBe("codex");
    expect(engineToStart([{ ...CLAUDE, state: "off" }], null, NONE).harness).toBe("claude");
    expect(engineToStart([], null, NONE)).toEqual({ harness: "", model: null, level: null });
  });

  it("takes a default at its word until the models are listed", () => {
    expect(engineToStart([{ ...CODEX, models: [] }], CHIEF, { harness: "codex", model: "gpt-codex-mini" })).toEqual({ harness: "codex", model: "gpt-codex-mini", level: null });
  });

  it("falls back to the harness's own model and the model's own level", () => {
    expect(modelIn(CLAUDE, "gone")?.id).toBe("sonnet");
    expect(levelIn(modelIn(CLAUDE, null), "turbo")).toBe("medium");
    expect(levelIn(modelIn(CLAUDE, null), "high")).toBe("high");
    expect(modelIn(null, null)).toBeNull();
    expect([levelName("turbo"), levelLine("turbo")]).toEqual(["turbo", undefined]);
  });
});

describe("what the first message names", () => {
  it("is the agent alone while it answers with its own", () => {
    expect(startOptions(CHIEF, CHIEF_OWN, CHIEF_OWN)).toEqual({ bot: "father" });
  });

  it("is the whole choice when anything differs, so the computer fills in nothing the screen did not show", () => {
    expect(startOptions(CHIEF, { ...CHIEF_OWN, level: "high" }, CHIEF_OWN)).toEqual({ bot: "father", harness: "claude", model: "sonnet", reasoning: "high" });
    expect(startOptions(null, CHIEF_OWN, CHIEF_OWN)).toEqual({ harness: "claude", model: "sonnet", reasoning: "medium" });
    expect(startOptions(null, { harness: "pi", model: null, level: null }, CHIEF_OWN)).toEqual({ harness: "pi" });
  });

  it("names the harness that is shown for an agent that has none of its own", () => {
    const bare = agent("bare", "Bare", { harness: { name: null, model: null } });
    const own = engineToStart(HARNESSES, bare, NONE);
    expect(startOptions(bare, own, own)).toMatchObject({ bot: "bare", harness: "claude" });
  });
});
