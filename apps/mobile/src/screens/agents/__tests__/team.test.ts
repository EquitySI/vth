import { createAgentsClient } from "../client";
import { NOT_FOUND_YET, UNREACHED, hireTeam, planOf, rolesOf } from "../team";
import { CASES, TEMPLATES, numbers, template, world, type Break } from "./world";

const ROLES = [template("quant-researcher"), template("risk-manager"), template("backtester")];
const computerOf = (pc: ReturnType<typeof world>) => createAgentsClient(pc.transport);
const states = (plan: readonly { state: string }[]) => plan.map((hire) => hire.state);

describe("PHA-R6 building a team", () => {
  it("PHA-R6 never makes a second agent of a role, whatever is lost and however often it is tried again", async () => {
    const next = numbers(1164);
    const ways: Break[] = [null, null, "lost-before", "lost-after", "refused"];
    for (let at = 0; at < CASES; at += 1) {
      const pc = world({ templates: ROLES });
      const before = pc.bots.length;
      pc.breaks = () => ways[next(ways.length)] ?? null;
      let plan: Awaited<ReturnType<typeof hireTeam>> = planOf(ROLES);
      const tries = 1 + next(4);
      for (let turn = 0; turn < tries; turn += 1) {
        pc.down = next(6) === 0;
        plan = await hireTeam(plan, computerOf(pc));
        const count = (id: string) => pc.bots.filter((bot) => bot.template === id).length;
        for (const role of ROLES) {
          expect(count(role.id)).toBeLessThanOrEqual(1);
          // What it says is hired is there.
          expect(plan.find((hire) => hire.template === role.id)?.state === "hired" ? count(role.id) : 1).toBe(1);
        }
      }
      // With a computer that answers, one more try ends with the whole team, each once.
      pc.down = false;
      pc.breaks = () => null;
      plan = await hireTeam(plan, computerOf(pc));
      expect(states(plan)).toEqual(["hired", "hired", "hired"]);
      expect(pc.bots).toHaveLength(before + ROLES.length);
    }
  });

  it("PHA-R6 finds the agent whose answer was lost, and asks for it no second time", async () => {
    const pc = world({ templates: ROLES });
    pc.breaks = (argv) => (argv.includes("risk-manager") ? "lost-after" : null);
    const plan = await hireTeam(planOf(ROLES), computerOf(pc));
    expect(states(plan)).toEqual(["hired", "hired", "hired"]);
    expect(pc.commands()).toEqual(["bots create --template quant-researcher", "bots create --template risk-manager", "bots create --template backtester"]);
  });

  it("PHA-R6 looks first when it is tried again: a late agent is found, a missing one is asked for with the same id", async () => {
    const pc = world({ templates: ROLES });
    pc.breaks = (argv) => (argv.includes("risk-manager") ? "lost-before" : null);
    const first = await hireTeam(planOf(ROLES), computerOf(pc));
    expect(states(first)).toEqual(["hired", "open", "hired"]);
    expect(first[1]?.text).toBe(NOT_FOUND_YET);

    // The computer was only slow: the agent is there by now.
    const late = world({ templates: ROLES });
    late.bots = [...pc.bots, { ...(pc.bots[0] as (typeof pc.bots)[0]), id: "risk-manager", name: "Risk manager", kind: "bot", template: "risk-manager" }];
    const found = await hireTeam(first, computerOf(late));
    expect(states(found)).toEqual(["hired", "hired", "hired"]);
    expect(late.changes()).toEqual([]);

    // It never arrived.
    pc.breaks = () => null;
    const again = await hireTeam(first, computerOf(pc));
    expect(states(again)).toEqual(["hired", "hired", "hired"]);
    const asked = pc.changes().filter(({ argv }) => argv.includes("risk-manager"));
    expect(asked).toHaveLength(2);
    expect(asked[1]?.requestId).toBe(asked[0]?.requestId);
  });

  it("PHA-R6 does not take an agent that was there before for the lost one", async () => {
    const pc = world({ templates: ROLES });
    pc.bots = [...pc.bots, { ...(pc.bots[1] as (typeof pc.bots)[0]), id: "old-backtester", name: "Backtester", template: "backtester" }];
    pc.breaks = () => "lost-before";
    const plan = await hireTeam(planOf([ROLES[2] as (typeof ROLES)[0]]), computerOf(pc));
    expect(states(plan)).toEqual(["open"]);
  });
});

it("names the one of three that fails, goes on, and tries only that one again", async () => {
  const pc = world({ templates: ROLES });
  pc.breaks = (argv) => (argv.includes("risk-manager") ? "refused" : null);
  const steps: string[] = [];
  const plan = await hireTeam(planOf(ROLES), computerOf(pc), (now) => steps.push(states(now).join(" ")));
  expect(states(plan)).toEqual(["hired", "refused", "hired"]);
  expect(plan[1]).toMatchObject({ name: "Risk manager", text: "The computer said no." });
  expect(steps[0]).toBe("hiring waiting waiting");
  // One after the other: never two at once.
  expect(steps.every((step) => step.split("hiring").length <= 2)).toBe(true);

  pc.breaks = () => null;
  const again = await hireTeam(plan, computerOf(pc));
  expect(states(again)).toEqual(["hired", "hired", "hired"]);
  expect(pc.commands().filter((command) => command.includes("risk-manager"))).toHaveLength(2);
  expect(pc.commands()).toHaveLength(4);
});

it("sends nothing to a computer that does not answer, and leaves the rest for later", async () => {
  const pc = world({ templates: ROLES });
  pc.down = true;
  const plan = await hireTeam(planOf(ROLES), computerOf(pc));
  expect(states(plan)).toEqual(["refused", "waiting", "waiting"]);
  expect(plan[0]?.text).toBe(UNREACHED);
  expect(pc.changes()).toEqual([]);
});

it("stops when the page is gone", async () => {
  const pc = world({ templates: ROLES });
  let made = 0;
  await hireTeam(planOf(ROLES), computerOf(pc), () => (made = pc.changes().length), () => made > 0);
  expect(pc.changes()).toHaveLength(1);
});

it("offers the roles nobody has yet, and names the ones that cannot be hired", () => {
  const { open, closed } = rolesOf(TEMPLATES, [{ id: "b", name: "Backtester", template: "backtester" }]);
  expect(open.map((role) => role.id)).toEqual(["quant-researcher", "risk-manager"]);
  expect(closed.map((role) => role.id)).toEqual(["execution-trader"]);
});
