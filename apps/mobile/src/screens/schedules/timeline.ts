import type { RunInfo, ScheduleDetail } from "../../api/types";
import { own } from "../../design/i18n/own";
import type { TimelineRow, TimelineTick } from "../../design/primitives";
import { RUN_LABEL, utcText } from "./format";

// The runs of one schedule on a time axis: the span behind now, a quarter of it ahead, its ticks in UTC, and a mark for
// each run and each fire time to come.

export type RunRange = "24h" | "7d";

export const RANGES: { value: RunRange; label: string }[] = [
  { value: "24h", label: "24 hours" },
  { value: "7d", label: "7 days" },
];

const HOUR = 3_600_000;
const HOURS: Record<RunRange, number> = { "24h": 24, "7d": 168 };

export interface Timeline {
  row: TimelineRow;
  ticks: TimelineTick[];
  /** Where now is on the axis, 0 to 1. */
  now: number;
}

export function timelineOf(detail: Pick<ScheduleDetail, "id" | "name" | "next_runs" | "status">, runs: readonly RunInfo[], range: RunRange, now: Date): Timeline {
  const span = HOURS[range] * HOUR;
  const from = now.getTime() - span;
  const to = now.getTime() + span / 4;
  const place = (at: number): number => (at - from) / (to - from);
  // Every 3 hours over a day, every midnight over a week.
  const step = range === "24h" ? 3 * HOUR : 24 * HOUR;
  const ticks: TimelineTick[] = [];
  for (let at = Math.ceil(from / step) * step; at <= to; at += step) {
    const time = new Date(at).toISOString();
    ticks.push({ at: place(at), label: range === "24h" ? time.slice(11, 16) : time.slice(5, 10) });
  }
  const past = runs
    .filter((run) => Date.parse(run.started_at) >= from)
    .map((run) => ({ id: run.run_id, at: place(Date.parse(run.started_at)), state: run.status, label: `${RUN_LABEL[run.status]}, ${utcText(run.started_at)}` }));
  const ahead = (detail.status === "active" ? detail.next_runs : [])
    .filter((due) => Date.parse(due) <= to)
    .map((due) => ({ id: due, at: place(Date.parse(due)), state: "upcoming" as const, label: `Upcoming, ${utcText(due)}` }));
  return { row: { id: detail.id, name: own(detail.name), marks: [...past, ...ahead] }, ticks, now: place(now.getTime()) };
}
