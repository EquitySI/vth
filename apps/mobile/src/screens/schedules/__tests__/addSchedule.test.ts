import { RemoteError } from "../../../api/errors";
import type { SchedulePreviewInfo } from "../../../api/types";
import { CASES, numbers } from "../../agents/__tests__/world";
import { schedule } from "../../shared/__tests__/botsPc";
import { createTap } from "../../shared/tap";
import { MOST_RUNS_A_DAY, addSchedule, emptyForm, nextStep, oftenText, problemsOf, whenKey, whenOf, type ScheduleForm } from "../addSchedule";
import type { NewSchedule, ScheduleRow } from "../client";

// New schedule: what the form sends and what it asks first.

const about = (form: ScheduleForm, runs: number): ScheduleForm => {
  const info: SchedulePreviewInfo = { trigger: { kind: "interval", minutes: 5, anchor: "" }, trigger_text: "Every 5 minutes", fires_per_day: runs, next_runs: [] };
  return { ...form, preview: { is: "known", of: whenKey(whenOf(form)), info } };
};
const filled = (over: Partial<ScheduleForm> = {}): ScheduleForm => ({ ...emptyForm("scout", "UTC"), name: "Look", task: "Look at the market.", ...over });

describe("nextStep", () => {
  it("PHA-R3 every hour, 24 runs a day, is added without a question", () => {
    expect(nextStep(about(filled({ kind: "interval", every: "1", unit: "h" }), 24), false).is).toBe("send");
  });

  it("PHA-R3 every 5 minutes, 288 runs a day, asks first and is sent after the Yes alone", () => {
    const form = about(filled({ kind: "interval", every: "5" }), 288);
    expect(nextStep(form, false)).toEqual({ is: "ask", runs: 288 });
    expect(oftenText(288)).toBe("This runs 288 times a day. Add it?");
    expect(nextStep(form, true)).toMatchObject({ is: "send", schedule: { agent: "scout", when: { every: "5m" } } });
  });

  it("PHA-R3 no count of runs over 24 a day is sent without a Yes, and none up to 24 asks", () => {
    const next = numbers(41);
    for (let round = 0; round < CASES; round += 1) {
      const runs = next(3) === 0 ? MOST_RUNS_A_DAY + next(2) : next(1_500);
      const said = next(2) === 0;
      const step = nextStep(about(filled({ kind: "interval", every: String(5 + next(600)) }), runs), said);
      expect([runs, said, step.is]).toEqual([runs, said, runs > 24 && !said ? "ask" : "send"]);
    }
  });

  it("PHA-R3 waits while the count of another time is there, for the time was changed after it was worked out", () => {
    const hourly = about(filled({ kind: "interval", every: "1", unit: "h" }), 24);
    for (const said of [false, true]) {
      expect(nextStep({ ...hourly, every: "5", unit: "m" }, said)).toEqual({ is: "wait" });
      expect(nextStep({ ...hourly, preview: { is: "loading" } }, said)).toEqual({ is: "wait" });
    }
  });

  it("sends nothing while something is missing", () => {
    expect(nextStep(about(emptyForm("", "UTC"), 1), true)).toEqual({ is: "fix" });
  });
});

describe("whenOf", () => {
  it("says each kind of time as the computer takes it", () => {
    expect(whenOf(filled({ kind: "once", at: "2026-12-10 09:00" }))).toEqual({ at: "2026-12-10 09:00", tz: "UTC" });
    expect(whenOf(filled({ kind: "interval", every: "2", unit: "h" }))).toEqual({ every: "2h" });
    expect(whenOf(filled())).toEqual({ repeat: "weekdays", time: "08:00", tz: "UTC" });
    expect(whenOf(filled({ repeat: "weekly", days: ["wed", "mon"] }))).toEqual({ repeat: "weekly", time: "08:00", days: "mon,wed", tz: "UTC" });
    expect(whenOf(filled({ repeat: "monthly", monthDay: "31" }))).toEqual({ repeat: "monthly", time: "08:00", "month-day": "31", tz: "UTC" });
  });

  it.each<Partial<ScheduleForm>>([
    { kind: "once", at: "tomorrow" },
    { kind: "interval", every: "4" },
    { kind: "interval", every: "-5" },
    { kind: "interval", every: "1.5", unit: "h" },
    { time: "24:00" },
    { repeat: "weekly", days: [] },
    { repeat: "monthly", monthDay: "32" },
    { zone: "" },
    { zone: "--paused" },
  ])("does not say a time from %j", (over) => {
    expect(whenOf(filled(over))).toBeNull();
    expect(problemsOf(filled(over)).when).toBeTruthy();
  });
});

it("says what is wrong with a name and a task before it is sent", () => {
  expect(problemsOf(filled({ name: "-v" })).name).toBe("Start with a letter or a digit, not with a hyphen.");
  expect(problemsOf(filled({ name: "x".repeat(65) })).name).toBe("Use at most 64 characters.");
  expect(problemsOf(filled({ task: "x".repeat(8_001) })).task).toBe("Use at most 8,000 characters.");
  // A task may start with a hyphen: it is not a word of the command.
  expect(problemsOf(filled({ task: "- look at the market" }))).toEqual({});
});

describe("addSchedule after a lost answer", () => {
  const NEW: NewSchedule = { agent: "scout", name: "Look", task: "Look at the market.", when: { every: "1h" }, paused: false };
  const step = { is: "send", schedule: NEW, text: "Every hour" } as const;
  const rowOf = (made: NewSchedule, id: string): ScheduleRow => ({ ...schedule(id, { bot_id: made.agent, name: made.name, prompt: made.task, trigger_text: "Every hour" }), bot_name: "Scout" });

  function computer(answer: "said" | "lost-after" | "lost-before") {
    const items: ScheduleRow[] = [];
    const sent: string[] = [];
    return {
      items,
      sent,
      client: {
        list: async () => ({ scheduler: { enabled: true, running: true }, items: [...items], agents: [] }),
        add: async (made: NewSchedule, tap: string) => {
          sent.push(tap);
          const row = rowOf(made, `look-${items.length}`);
          if (answer !== "lost-before") {
            items.push(row);
          }
          if (answer !== "said") {
            throw new RemoteError("NETWORK", "The connection was lost.");
          }
          return row;
        },
      },
    };
  }

  it("finds the one that was made, and sends one call", async () => {
    const pc = computer("lost-after");
    expect(await addSchedule(createTap(() => undefined), pc.client, step, false)).toMatchObject({ is: "done", value: { id: "look-0" } });
    expect(pc.sent).toHaveLength(1);
  });

  it("does not send a second one when the first came through late", async () => {
    const pc = computer("lost-before");
    const tap = createTap(() => undefined);
    expect(await addSchedule(tap, pc.client, step, false)).toMatchObject({ is: "open" });
    pc.items.push(rowOf(NEW, "late"));
    expect(await addSchedule(tap, pc.client, step, true)).toMatchObject({ is: "done", value: { id: "late" } });
    expect(pc.sent).toHaveLength(1);
  });

  it("does not take one of another time for it", async () => {
    const pc = computer("said");
    pc.items.push({ ...rowOf(NEW, "other"), trigger_text: "Every 2 hours" });
    expect(await addSchedule(createTap(() => undefined), pc.client, step, true)).toMatchObject({ is: "done", value: { id: "look-1" } });
  });
});
