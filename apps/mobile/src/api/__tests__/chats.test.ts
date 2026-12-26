import { ago, botInfo, session } from "../../screens/shared/__tests__/botsPc";
import { agentOf, chatListOf } from "../chats";
import type { ChatWork } from "../types";

const here = { id: "d_1", name: "workstation" };
const work = (state: ChatWork["state"], activity: string | null = null): ChatWork => ({ state, activity, since: ago(1), needs: null }) as ChatWork;

describe("the chats of a computer", () => {
  it("say what each one does in words of the app, and nothing for a word it does not know", () => {
    const one = (value: ChatWork | null | undefined) => {
      const { work: _none, ...plain } = session("s_1");
      return chatListOf([value === undefined ? plain : { ...plain, work: value }], null, here).items[0];
    };
    expect(one(work("working", "editing"))).toMatchObject({ state: "working", line: "Editing a file" });
    expect(one(work("working", "a_new_word"))).toMatchObject({ state: "working", line: null });
    expect(one(work("waiting"))).toMatchObject({ state: "waiting", line: "Asks for your approval" });
    expect(one(work("failed"))).toMatchObject({ state: "failed", line: null });
    expect(one(null)).toMatchObject({ state: null, line: null });
    expect(one(undefined)).toMatchObject({ state: null, line: null });
  });

  it("never carry the command that waits for a yes", () => {
    const needs = { kind: "confirm", command: "vth jobs clear --all", at: ago(1) } as const;
    expect(JSON.stringify(chatListOf([session("s_1", { work: { ...work("waiting"), needs } })], null, here))).not.toContain("clear");
  });

  it("know whether the computer says what they do", () => {
    const { work: _none, ...plain } = session("s_1");
    expect(chatListOf([plain], null, here).states).toBe(false);
    expect(chatListOf([{ ...plain, work: null }], null, here).states).toBe(true);
    expect(chatListOf([], null, here).states).toBe(true);
  });
});

describe("an agent", () => {
  it("is off, at work, paused or idle, and has a mark only when the computer sends one", () => {
    expect(agentOf(botInfo("a", { enabled: false, replying: true })).status).toBe("off");
    expect(agentOf(botInfo("a", { replying: true, paused: true })).status).toBe("replying");
    expect(agentOf(botInfo("a", { paused: true })).status).toBe("paused");
    expect(agentOf(botInfo("a"))).toMatchObject({ status: "idle", avatar: null });
    expect(agentOf(botInfo("a", { name: "Scout", avatar: { style: 4, tint: null, picture: null } })).avatar).toEqual({ style: 4, tint: null, seed: "Scout" });
  });
});
