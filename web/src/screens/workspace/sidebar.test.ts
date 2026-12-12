import { describe, expect, it } from "vitest";
import type { SidebarBot } from "../../design/contract/workspace";
import { ageOf, botMeta, momentOf, scheduleMeta } from "./sidebar";

const now = new Date("2026-12-12T10:00:00Z");
const EPOCH = new Date(0).toISOString();

const bot = (chats: { id: string; updated_at: string }[], extra: Partial<SidebarBot> = {}): SidebarBot => ({
  id: "b",
  name: "Bot",
  enabled: true,
  busy: false,
  schedules: [],
  chats: chats.map((chat) => ({ title: "t", home: false, ...chat })),
  ...extra,
});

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
  const epoch = new Date(0);
  it("for a chat, a bot and a schedule", () => {
    expect(ageOf("2026-12-12T09:15:00Z", epoch)).toBe("");
    expect(botMeta(bot([{ id: "a", updated_at: "2026-12-12T09:15:00Z" }]), epoch)).toBe("");
    const item = { id: "s", name: "n", status: "active" as const, next_run_at: "2026-12-12T11:00:00Z" };
    expect(scheduleMeta(item, epoch)).toBe("");
    expect(scheduleMeta(item, now)).toBe("in 1h");
  });
});

describe("what stands beside a bot's name", () => {
  it("is nothing for a bot with no chat", () => {
    expect(botMeta(bot([]), now)).toBe("");
  });

  it("is nothing for a bot whose only chats are at the epoch or have no time", () => {
    expect(botMeta(bot([{ id: "home", updated_at: EPOCH }]), now)).toBe("");
    expect(botMeta(bot([{ id: "a", updated_at: EPOCH }, { id: "b", updated_at: "" }]), now)).toBe("");
  });

  it("is the time of the newest chat that has one", () => {
    const chats = [
      { id: "home", updated_at: EPOCH },
      { id: "old", updated_at: "2026-12-10T10:00:00Z" },
      { id: "new", updated_at: "2026-12-12T08:00:00Z" },
    ];
    expect(botMeta(bot(chats), now)).toBe("2h");
  });

  it("still says Replying and Off first", () => {
    expect(botMeta(bot([{ id: "a", updated_at: EPOCH }], { busy: true }), now)).toBe("Replying");
    expect(botMeta(bot([{ id: "a", updated_at: EPOCH }], { enabled: false }), now)).toBe("Off");
  });
});
