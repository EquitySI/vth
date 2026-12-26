// The rules of the follow-ups, QUEUE-R1 to R6 (issue 1163), on the real code: thousands of random stories in which
// connections break, another device writes in the same chat and the app is closed. The TLA+ model beside them
// (src/logic/tla) walks through every order; the recorded runs tie it to this code.
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { RULES, RUNS, recorded, told, type Rule, type RunEvent } from "./followUpsWorld";

const CASES = Number(process.env.LOGIC_CASES ?? 1_000);
const SAVED = join(__dirname, "..", "..", "..", "logic", "saved", "followUps");
const broken = new Map<Rule, string>();

beforeAll(async () => {
  for (let seed = 1; seed <= CASES && broken.size < RULES.length; seed += 1) {
    // Short stories first: the first one that breaks a rule is easy to read.
    const world = await told(seed, 3 + Math.floor((25 * seed) / CASES));
    world.broken.forEach((message, rule) => {
      if (!broken.has(rule)) {
        broken.set(rule, message);
      }
    });
  }
}, 1_500_000);

it.each([
  ["QUEUE-R1", "a turn has one sender"],
  ["QUEUE-R2", "texts go in the order of the list"],
  ["QUEUE-R3", "a text that may have reached the PC is never sent again"],
  ["QUEUE-R4", "Stop and a failure pause the list"],
  ["QUEUE-R5", "no text is lost"],
  ["QUEUE-R6", "a list that is not on hold gets on"],
] as [Rule, string][])("%s: %s", (rule) => {
  expect(broken.get(rule)).toBeUndefined();
});

it.each(Object.keys(RUNS))("the saved run %s is still what the code does", async (name) => {
  const folder = process.env.FOLLOW_UP_RUNS;
  const events = await recorded(name, folder !== undefined);
  if (folder !== undefined) {
    writeFileSync(join(folder, `${name}.ndjson`), events.map((event) => `${JSON.stringify(event)}\n`).join(""));
    return;
  }
  const file = join(SAVED, `${name}.json`);
  const saved = existsSync(file) ? (JSON.parse(readFileSync(file, "utf8")) as RunEvent[]) : null;
  expect(events).toEqual(saved);
});
