import { describe, expect, it } from "vitest";
import type { SidebarBot } from "../../design/contract/workspace";
import {
  INITIAL_SIDEBAR,
  agentsOf,
  ageOf,
  botLine,
  botMeta,
  botState,
  isPaused,
  keptOf,
  markedAgent,
  momentOf,
  restored,
  sidebarReducer,
  type SidebarAction,
} from "./sidebar";

const now = new Date("2026-12-12T10:00:00Z");
const EPOCH = new Date(0).toISOString();

const bot = (chats: { id: string; updated_at: string }[], extra: Partial<SidebarBot> = {}): SidebarBot => ({
  id: "b",
  name: "Bot",
  description: "Writes the morning note",
  enabled: true,
  busy: false,
  schedules: [],
  chats: chats.map((chat) => ({ title: "t", home: false, ...chat })),
  ...extra,
});

const after = (...actions: SidebarAction[]) => actions.reduce(sidebarReducer, INITIAL_SIDEBAR);

describe("a time that names no moment shows no age", () => {
  it.each([
    ["the epoch as text", EPOCH],
    ["the epoch as a number", 0],
    ["null", null],
    ["undefined", undefined],
    ["an empty string", ""],
    ["an invalid date", "not a date"],
    ["NaN", Number.NaN],
    ["a time before the epoch", "1969-12-31T23:00:00Z"],
  ])("%s", (_name, time) => {
    expect(momentOf(time)).toBeNull();
    expect(ageOf(time, now)).toBe("");
  });

  it("still shows the age of a real time", () => {
    expect(ageOf("2026-12-12T09:15:00Z", now)).toBe("45m");
    expect(ageOf("2026-12-12T07:00:00Z", now)).toBe("3h");
    expect(ageOf("2026-12-09T10:00:00Z", now)).toBe("3d");
    expect(ageOf("2026-12-12T09:59:59Z", now)).toBe("now");
    expect(ageOf(Date.parse("2026-12-12T09:00:00Z"), now)).toBe("1h");
  });
});

describe("a clock that reads the epoch gives no age, never the days since 1970", () => {
  it("for a chat and an agent", () => {
    const epoch = new Date(0);
    expect(ageOf("2026-12-12T09:15:00Z", epoch)).toBe("");
    expect(botMeta(bot([{ id: "a", updated_at: "2026-12-12T09:15:00Z" }]), epoch)).toBe("");
    expect(botMeta(bot([], { last_spoke_at: "2026-12-12T09:15:00Z" }), epoch)).toBe("");
  });
});

describe("what stands beside an agent's name", () => {
  it("is nothing for an agent that never spoke", () => {
    expect(botMeta(bot([]), now)).toBe("");
    expect(botMeta(bot([{ id: "home", updated_at: EPOCH }]), now)).toBe("");
    expect(botMeta(bot([{ id: "a", updated_at: EPOCH }, { id: "b", updated_at: "" }], { last_spoke_at: null }), now)).toBe("");
  });

  it("is when it last spoke: the PC's `last_spoke_at`, else the newest chat", () => {
    const chats = [
      { id: "home", updated_at: EPOCH },
      { id: "old", updated_at: "2026-12-10T10:00:00Z" },
      { id: "new", updated_at: "2026-12-12T08:00:00Z" },
    ];
    expect(botMeta(bot(chats), now)).toBe("2h");
    expect(botMeta(bot(chats, { last_spoke_at: "2026-12-12T09:56:00Z" }), now)).toBe("4m");
  });

  it("is Off for an agent that is off", () => {
    expect(botMeta(bot([{ id: "a", updated_at: "2026-12-12T08:00:00Z" }], { enabled: false }), now)).toBe("Off");
  });
});

describe("the line and the dot of an agent's row", () => {
  it("say Replying while a turn runs, in this window or on the PC, and what it is for otherwise", () => {
    expect(botLine(bot([]))).toBe("Writes the morning note");
    expect(botLine(bot([], { busy: true }))).toBe("Replying");
    expect(botLine(bot([], { replying: true }))).toBe("Replying");
    expect(botState(bot([], { replying: true, enabled: false }))).toBe("replying");
    expect(botState(bot([], { enabled: false }))).toBe("off");
    expect(botState(bot([]))).toBeNull();
  });
});

describe("the agent list", () => {
  const list = [
    bot([], { id: "c", name: "Chief", last_spoke_at: "2026-12-12T07:00:00Z" }),
    bot([], { id: "r", name: "Researcher", last_spoke_at: "2026-12-12T09:00:00Z" }),
    bot([], { id: "o", name: "Old", enabled: false }),
    bot([], { id: "p", name: "Paused", paused: true }),
  ];
  const ids = (...actions: SidebarAction[]) => agentsOf(list, after(...actions)).rows.map((row) => row.id);

  it("keeps the PC's order, or the newest spoke first, or by name", () => {
    expect(ids()).toEqual(["c", "r", "o", "p"]);
    expect(ids({ type: "sort", sort: "recent" }).slice(0, 2)).toEqual(["r", "c"]);
    expect(ids({ type: "sort", sort: "name" })).toEqual(["c", "o", "p", "r"]);
  });

  it("hides the agents that are off and those that are paused, and searches the names", () => {
    expect(ids({ type: "hide", which: "off", on: true })).toEqual(["c", "r", "p"]);
    expect(ids({ type: "hide", which: "paused", on: true })).toEqual(["c", "r", "o"]);
    expect(ids({ type: "search", text: "RES" })).toEqual(["r"]);
    expect(agentsOf(list, after({ type: "search", text: "zzz" })).found).toBe(0);
  });

  it("reads paused from the schedules when the PC does not say", () => {
    const paused = bot([], { schedules: [{ id: "s", name: "s", status: "paused", next_run_at: null }] });
    expect(isPaused(paused)).toBe(true);
    expect(isPaused(bot([]))).toBe(false);
    expect(isPaused({ ...paused, paused: false })).toBe(false);
  });

  it("keeps the sort and the hide switches for the viewer, and the defaults for anything unreadable", () => {
    const model = after({ type: "sort", sort: "name" }, { type: "hide", which: "paused", on: true }, { type: "section", id: "agents", open: false });
    expect(keptOf(model)).toMatchObject({ sort: "name", hideOff: false, hidePaused: true, sections: { agents: false } });
    expect(restored(JSON.parse(JSON.stringify(keptOf(model))))).toMatchObject({ sort: "name", hidePaused: true, sections: { agents: false } });
    expect(restored({ sort: "newest", hideOff: 1, sections: { bots: true } })).toMatchObject({ sort: "manual", hideOff: false, sections: {} });
  });

  it("marks the agent whose page or chat the address shows", () => {
    const withChat = [bot([{ id: "s1", updated_at: "2026-12-12T08:00:00Z" }], { id: "analyst" })];
    expect(markedAgent("/agents/analyst", withChat)).toBe("analyst");
    expect(markedAgent("/agents/demo%20researcher", withChat)).toBe("demo researcher");
    expect(markedAgent("/chat?session=s1", withChat)).toBe("analyst");
    expect(markedAgent("/chat?session=nobody", withChat)).toBeNull();
    expect(markedAgent("/schedules?schedule=analyst:x", withChat)).toBeNull();
  });
});
