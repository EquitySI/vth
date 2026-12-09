import { RANGE_HOURS, type RunRange, type RunsBoard, type RunStatus, type ScheduleDetail, type SchedulesRuns } from "../../design/contract/schedules";
import type { TimelineRow, TimelineTick } from "../../design/primitives";
import { RUN_LABEL, utcText } from "./format";

// A board of runs as a timeline: the axis from `from` to `to`, its ticks in UTC, and one row a schedule with a
// mark for every run and every fire time to come.

export type RunStateFilter = RunStatus | "all";

export const RUN_STATES: readonly RunStatus[] = ["running", "ok", "failed", "timeout", "skipped"];

export const RANGES: { value: RunRange; label: string }[] = [
  { value: "24h", label: "24 hours" },
  { value: "7d", label: "7 days" },
];

const HOUR = 3_600_000;
const iso = (ms: number): string => new Date(ms).toISOString().replace(/\.\d{3}Z$/, "Z");

const placeOf = (time: string, board: Pick<RunsBoard, "from" | "to">): number => (Date.parse(time) - Date.parse(board.from)) / (Date.parse(board.to) - Date.parse(board.from));

export const nowPlace = (board: RunsBoard): number => placeOf(board.now, board);

/** Every 3 hours over 24 hours, every midnight over 7 days. */
export function ticksOf(board: RunsBoard): TimelineTick[] {
  const step = board.range === "24h" ? 3 * HOUR : 24 * HOUR;
  const ticks: TimelineTick[] = [];
  for (let at = Math.ceil(Date.parse(board.from) / step) * step; at <= Date.parse(board.to); at += step) {
    const time = iso(at);
    ticks.push({ at: placeOf(time, board), label: board.range === "24h" ? time.slice(11, 16) : time.slice(5, 10) });
  }
  return ticks;
}

export interface TimelineHandlers {
  onOpenSession: (sessionId: string) => void;
  onOpenSchedule?: ((bot: string, id: string) => void) | undefined;
}

export function timelineRows(board: RunsBoard, state: RunStateFilter, handlers: TimelineHandlers): TimelineRow[] {
  const { onOpenSchedule } = handlers;
  return board.schedules.map((schedule) => {
    const own = (entry: { bot_id: string; schedule_id: string }) => entry.bot_id === schedule.bot_id && entry.schedule_id === schedule.id;
    const past = board.runs
      .filter((run) => own(run) && (state === "all" || run.status === state))
      .map((run) => {
        const session = run.session_id;
        return {
          id: run.run_id,
          at: placeOf(run.started_at, board),
          state: run.status,
          label: `${RUN_LABEL[run.status]}, ${utcText(run.started_at)}`,
          onPress: session ? () => handlers.onOpenSession(session) : undefined,
        };
      });
    const ahead = state === "all" ? board.upcoming.filter(own).map((entry) => ({ id: entry.due_at, at: placeOf(entry.due_at, board), state: "upcoming" as const, label: `Upcoming, ${utcText(entry.due_at)}` })) : [];
    return {
      id: `${schedule.bot_id}:${schedule.id}`,
      name: schedule.name,
      detail: schedule.bot_name,
      marks: [...past, ...ahead],
      onOpen: onOpenSchedule ? () => onOpenSchedule(schedule.bot_id, schedule.id) : undefined,
    };
  });
}

/** One schedule's board from what its page already has. */
export function boardOfOne(detail: ScheduleDetail, runs: SchedulesRuns, range: RunRange, now: Date): RunsBoard {
  const span = RANGE_HOURS[range] * HOUR;
  const from = now.getTime() - span;
  const to = now.getTime() + span / 4;
  return {
    range,
    from: iso(from),
    to: iso(to),
    now: iso(now.getTime()),
    schedules: [{ bot_id: detail.bot_id, bot_name: detail.bot_name, id: detail.id, name: detail.name }],
    runs: runs.items.filter((run) => Date.parse(run.started_at) >= from).map((run) => ({ ...run, schedule_name: detail.name, bot_name: detail.bot_name })),
    upcoming:
      detail.status === "active" ? detail.next_runs.filter((due) => Date.parse(due) <= to).map((due) => ({ bot_id: detail.bot_id, schedule_id: detail.id, due_at: due })) : [],
    more: false,
    bots: [],
  };
}
