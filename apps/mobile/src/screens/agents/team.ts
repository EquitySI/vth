import type { BotTemplateInfo } from "../../api/types";
import { requestId } from "../../api/requestId";
import { failureOf } from "../shared/tap";
import type { Hired } from "./client";

// Build your team: one agent for each picked role, made one after the other. A role the computer refuses is named and can be
// tried again. When an answer is lost, nobody knows whether the agent was made: the app looks for it, and only when it is
// not there is the role asked for again, so a second try never makes a second agent.

export type HireState =
  /** Its turn has not come. */
  | "waiting"
  | "hiring"
  | "hired"
  /** The computer said no: it can be asked again. */
  | "refused"
  /** The answer was lost and the agent was not found yet. */
  | "open";

export interface Hire {
  template: string;
  name: string;
  state: HireState;
  /** What the computer said. */
  text: string | null;
  /** The id of the request that is out: the same one goes out again until the computer has answered it. */
  tap: string | null;
  /** The agents that were there before it was asked for. */
  before: readonly string[];
  /** The agent that was made. */
  agent: string | null;
}

export interface Hiring {
  roster: () => Promise<Hired[]>;
  hire: (template: string, tap: string) => Promise<Hired>;
}

export const UNREACHED = "The computer did not answer, so it was not asked.";
export const NOT_FOUND_YET = "The computer did not confirm this one. Try again looks for it first.";

export const planOf = (templates: readonly Pick<BotTemplateInfo, "id" | "name">[]): Hire[] =>
  templates.map(({ id, name }) => ({ template: id, name, state: "waiting", text: null, tap: null, before: [], agent: null }));

/** The agent a lost answer was about: it was not there before, and no other role of this team has it. */
function madeFor(hire: Hire, roster: readonly Hired[], claimed: ReadonlySet<string>): Hired | undefined {
  return roster.find((bot) => !hire.before.includes(bot.id) && !claimed.has(bot.id) && (bot.template === null ? bot.name === hire.name : bot.template === hire.template));
}

/** Asks for every role that is not hired yet, in order, and tells each step. It stops when the computer does not answer at
 * all, and when `left` says that the page is gone. */
export async function hireTeam(plan: readonly Hire[], computer: Hiring, onStep: (plan: readonly Hire[]) => void = () => undefined, left: () => boolean = () => false): Promise<readonly Hire[]> {
  let now = [...plan];
  const put = (at: number, part: Partial<Hire>) => {
    now = now.map((hire, index) => (index === at ? { ...hire, ...part } : hire));
    onStep(now);
  };
  const claimed = () => new Set(now.flatMap((hire) => (hire.agent === null ? [] : [hire.agent])));

  for (const [at, hire] of plan.entries()) {
    if (hire.state === "hired") {
      continue;
    }
    if (left()) {
      break;
    }
    put(at, { state: "hiring", text: null });
    let roster: Hired[];
    try {
      roster = await computer.roster();
    } catch {
      put(at, hire.tap === null ? { state: "refused", text: UNREACHED } : { state: "open", text: NOT_FOUND_YET });
      break;
    }
    const lost = hire.tap === null ? undefined : madeFor(hire, roster, claimed());
    if (lost) {
      put(at, { state: "hired", agent: lost.id, tap: null });
      continue;
    }
    const asked: Hire = hire.tap === null ? { ...hire, tap: requestId(), before: roster.map((bot) => bot.id) } : hire;
    put(at, { tap: asked.tap, before: asked.before });
    try {
      const made = await computer.hire(hire.template, asked.tap as string);
      put(at, { state: "hired", agent: made.id, tap: null });
    } catch (error) {
      const failure = failureOf(error);
      if (failure.is === "refused") {
        put(at, { state: "refused", text: failure.text, tap: null });
        continue;
      }
      const found = await computer.roster().then(
        (bots) => madeFor(asked, bots, claimed()),
        () => undefined,
      );
      put(at, found ? { state: "hired", agent: found.id, tap: null } : { state: "open", text: NOT_FOUND_YET });
    }
  }
  return now;
}

export const hiredCount = (plan: readonly Hire[]): number => plan.filter((hire) => hire.state === "hired").length;

/** The roles that can be hired and that nobody on the team has yet, and the ones that cannot be hired. */
export function rolesOf(templates: readonly BotTemplateInfo[], roster: readonly Hired[]): { open: BotTemplateInfo[]; closed: BotTemplateInfo[] } {
  const taken = new Set(roster.map((bot) => bot.template));
  return { open: templates.filter((entry) => entry.available && !taken.has(entry.id)), closed: templates.filter((entry) => !entry.available) };
}
