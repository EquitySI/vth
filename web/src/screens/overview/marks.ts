import type { AlertsCounts } from "../../design/contract/alerts";
import type { RecentRun } from "../../design/contract/overview";
import type { HomeAgents, JobLine } from "./more";

// The Updated and New marks of Home. A card whose data changed while the screen was open says Updated, the line above
// the figures names each one, and a run that came into Latest runs says New, until Mark as seen. A change the person
// made here (a halt, a cancel) is no news to them: it moves what was seen without a mark. Pure, so the rules are tested.

/** The cards that can say Updated, in the order the line names them. The counts are never drawn and the jobs figure
 * follows the shell, so neither is marked. */
export const MARKED = ["live", "paper", "alerts", "agents", "jobList", "recent", "pulse"] as const;
export type MarkKey = (typeof MARKED)[number];

export interface Marks {
  /** What each card showed when it was last read: the first read is the start, not a change. */
  shown: Partial<Record<MarkKey, string>>;
  updated: readonly MarkKey[];
  /** The runs Latest runs listed so far; null before its first read. */
  runs: readonly string[] | null;
  /** The runs that came in since the first read: marked New. */
  fresh: readonly string[];
}

export const NO_MARKS: Marks = { shown: {}, updated: [], runs: null, fresh: [] };

export type MarkAction = { type: "read"; key: MarkKey; data: unknown; own?: boolean | undefined } | { type: "seen" };

/** What of a card's data counts as a change: a job's percent moves all the time and is not news, its state is. */
export function fingerprint(key: MarkKey, data: unknown): string {
  switch (key) {
    case "alerts": {
      const counts = data as AlertsCounts;
      return `${counts.unread}|${counts.newest ?? ""}`;
    }
    case "jobList":
      return (data as JobLine[]).map((job) => `${job.id}:${job.state}`).join(",");
    case "recent":
      return (data as RecentRun[]).map((run) => `${run.id}:${run.state}`).join(",");
    case "agents": {
      const agents = data as HomeAgents;
      return `${agents.total}|${agents.rows.map((row) => `${row.id}:${row.replying}:${row.enabled}:${row.last_turn ?? ""}`).join(",")}`;
    }
    default:
      return JSON.stringify(data);
  }
}

function withRuns(marks: Marks, ids: readonly string[], own: boolean): Pick<Marks, "runs" | "fresh"> {
  if (marks.runs === null) {
    return { runs: ids, fresh: marks.fresh };
  }
  const known = new Set(marks.runs);
  const added = own ? [] : ids.filter((id) => !known.has(id));
  return { runs: [...marks.runs, ...ids.filter((id) => !known.has(id))], fresh: [...marks.fresh, ...added.filter((id) => !marks.fresh.includes(id))] };
}

export function marksReducer(marks: Marks, action: MarkAction): Marks {
  if (action.type === "seen") {
    return { ...marks, updated: [], fresh: [] };
  }
  const { key, data } = action;
  const own = action.own === true;
  const print = fingerprint(key, data);
  const before = marks.shown[key];
  const changed = before !== undefined && before !== print && !own;
  const next: Marks = {
    ...marks,
    shown: { ...marks.shown, [key]: print },
    updated: changed && !marks.updated.includes(key) ? MARKED.filter((entry) => entry === key || marks.updated.includes(entry)) : marks.updated,
  };
  return key === "recent" ? { ...next, ...withRuns(marks, (data as RecentRun[]).map((run) => run.id), own) } : next;
}
