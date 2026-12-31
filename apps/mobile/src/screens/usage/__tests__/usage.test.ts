import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import ts from "typescript";
import { ANSWERS, answer, row, unpriced } from "./answers";
import { figuresOf, isUnused, shortCount, totalsOf, usageOf, type UsageTotals } from "../usage";

const figures = (totals: UsageTotals) => figuresOf(totals).map(({ value, note }) => [value, note]);

describe("the start of a period", () => {
  // The zone of a process is set as it starts, so each zone has one of its own.
  const code = ts.transpileModule(readFileSync(join(__dirname, "../usage.ts"), "utf8"), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  function startsIn(zone: string, now: string): Record<string, string> {
    const script = `const exports = {}; const require = () => ({});\n${code}\nconst now = new Date(${JSON.stringify(now)});
      process.stdout.write(JSON.stringify(Object.fromEntries(exports.USAGE_PERIODS.map((period) => [period, exports.startOf(period, now)]))));`;
    const { stdout, stderr } = spawnSync(process.execPath, ["-e", script], { env: { ...process.env, TZ: zone }, encoding: "utf8" });
    expect(stderr).toBe("");
    return JSON.parse(stdout) as Record<string, string>;
  }

  it.each([
    // East of UTC the day of the phone has begun before that of UTC.
    ["Asia/Ho_Chi_Minh", "2026-12-06T20:00:00Z", { today: "2026-12-06T17:00:00.000Z", week: "2026-11-30T17:00:00.000Z", month: "2026-11-07T17:00:00.000Z" }],
    // West of it the day of UTC has begun and the one of the phone goes on.
    ["America/Los_Angeles", "2026-12-06T03:00:00Z", { today: "2026-12-05T08:00:00.000Z", week: "2026-11-29T08:00:00.000Z", month: "2026-11-06T08:00:00.000Z" }],
    ["UTC", "2026-12-06T09:00:00Z", { today: "2026-12-06T00:00:00.000Z", week: "2026-11-30T00:00:00.000Z", month: "2026-11-07T00:00:00.000Z" }],
    // The clocks went back on 1 November and forward on 8 March: a day of 25 and one of 23 hours, and each start is midnight.
    ["America/New_York", "2026-11-03T15:00:00Z", { today: "2026-11-03T05:00:00.000Z", week: "2026-10-28T04:00:00.000Z", month: "2026-10-05T04:00:00.000Z" }],
    ["America/New_York", "2026-03-10T15:00:00Z", { today: "2026-03-10T04:00:00.000Z", week: "2026-03-04T05:00:00.000Z", month: "2026-02-09T05:00:00.000Z" }],
    // Here the clocks go forward at midnight itself, so the day of 6 September begins at one o'clock.
    ["America/Santiago", "2026-09-06T15:00:00Z", { today: "2026-09-06T04:00:00.000Z", week: "2026-08-31T04:00:00.000Z", month: "2026-08-08T04:00:00.000Z" }],
  ])("is midnight of the phone in %s at %s, with today as the last day", (zone, now, starts) => {
    expect(startsIn(zone, now)).toEqual(starts);
  });
});

describe("the sums of a period", () => {
  it("are those of the rows", () => {
    expect(totalsOf(answer([row("claude", 38), row("pi", 2)]))).toEqual({ turns: 40, tokens: 40 * 41_200, tokensOpen: false, cost: 4, unpriced: 0, silent: 0 });
    expect(figures(totalsOf(ANSWERS.today))).toEqual([["3.80 USD", "At list price"], ["1.57M", "All kinds"], ["38", "All agents"]]);
  });

  it("say how many turns have no price when the computer tells it", () => {
    expect(figures(totalsOf(answer([row("claude", 10), unpriced("codex", 3)])))[0]).toEqual(["1.00 USD", "3 turns without a price"]);
    expect(figures(totalsOf(answer([row("claude", 10), unpriced("codex", 1)])))[0]).toEqual(["1.00 USD", "1 turn without a price"]);
  });

  it("give no number when only some turns of a harness have a price", () => {
    const mixed = answer([row("claude", 10, { cost_known: false }), unpriced("codex", 3)]);
    expect(totalsOf(mixed).unpriced).toBeNull();
    expect(figures(totalsOf(mixed))[0]).toEqual(["1.00 USD", "Some turns have no price"]);
  });

  it("are not known, and not 0, when no turn said it", () => {
    const nothing = { input_tokens: null, output_tokens: null, cache_tokens: null, cost_usd: null, cost_known: false };
    expect(figures(totalsOf(answer([row("grok", 5, nothing)])))).toEqual([["Not known", "No price"], ["Not known", "No turn said how many"], ["5", "All agents"]]);
  });

  it("say that some turns gave no tokens, but not for a harness without a cache", () => {
    const silent = row("grok", 5, { input_tokens: null, output_tokens: null, cache_tokens: null });
    expect(figures(totalsOf(answer([row("claude", 1), silent])))[1]).toEqual(["41.2K", "Some turns did not say"]);
    expect(figures(totalsOf(answer([row("claude", 1, { output_tokens: null })])))[1]).toEqual(["41K", "Some turns did not say"]);
    expect(figures(totalsOf(answer([row("claude", 1, { cache_tokens: null })])))[1]).toEqual(["1,200", "All kinds"]);
  });

  it("leave the answers without figures out of every sum, and say how many they are", () => {
    const totals = totalsOf(answer([row("claude", 10)], 3));
    expect(totals).toEqual({ ...totalsOf(answer([row("claude", 10)])), silent: 3 });
    expect(figures(totals)).toEqual([["1.00 USD", "At list price"], ["412K", "All kinds"], ["10", "3 more gave no figures"]]);
    expect(figures(totalsOf(answer([], 2)))).toEqual([["Not known", "No price"], ["Not known", "No turn said how many"], ["0", "2 more gave no figures"]]);
  });

  it("are 0 when nothing was used", () => {
    expect(figures(totalsOf(answer([])))).toEqual([["0.00 USD", "At list price"], ["0", "All kinds"], ["0", "All agents"]]);
  });

  it("never write a small cost as 0", () => {
    const cost = (cost_usd: number) => figures(totalsOf(answer([row("claude", 1, { cost_usd })])))[0]![0];
    expect([0, 0.0012, 0.01, 1_234.5].map(cost)).toEqual(["0.00 USD", "Under 0.01 USD", "0.01 USD", "1,234.50 USD"]);
  });
});

describe("the harnesses", () => {
  it("are those with a turn in the 30 days, with their turns of today", () => {
    expect(usageOf(ANSWERS).harnesses).toEqual([{ harness: "claude", turnsToday: 38 }, { harness: "codex", turnsToday: 0 }, { harness: "pi", turnsToday: 0 }]);
  });

  it("have no name when the computer does not know which one it was", () => {
    const some = answer([row("unknown", 4)]);
    expect(usageOf({ today: some, week: some, month: some }).harnesses).toEqual([{ harness: null, turnsToday: 4 }]);
  });
});

it("nothing is used yet only without any stored answer in the 30 days", () => {
  const [none, silent] = [answer([]), answer([], 1)];
  expect(isUnused(usageOf({ today: none, week: none, month: none }))).toBe(true);
  expect(isUnused(usageOf({ today: none, week: none, month: silent }))).toBe(false);
  expect(isUnused(usageOf({ ...ANSWERS, today: none }))).toBe(false);
});

it.each([[0, "0"], [9_999, "9,999"], [10_000, "10K"], [999_400, "999K"], [999_600, "2M"], [999_600_000, "1B"], [2_840_000, "2.84M"], [38_210_700_000, "38.2B"]])("%i is written as %s", (value, text) => {
  expect(shortCount(value)).toBe(text);
});
