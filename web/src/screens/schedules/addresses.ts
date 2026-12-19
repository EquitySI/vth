import type { RunRange, SchedulesFilters } from "../../design/contract/schedules";
import { NO_SCHEDULE_FILTERS } from "../../design/contract/schedules";
import { RUN_STATES, type RunStateFilter } from "./timeline";
import type { RunsFilters } from "./RunsView";

// The addresses of Schedules (Spec 16 section 13.2, UX11-16): the list (`bot`, `state`, and `schedule=<agent>:<name>`
// for the open one) and the runs board (`range`, `bot`, `state`). A value at its default is left out. A link written
// before UX11-16 still opens: `status` is read where `state` is missing, and the key `<bot>/<id>` is read too.

export const SCHEDULES_ADDRESS = "/schedules";

const STATUSES: SchedulesFilters["status"][] = ["all", "active", "paused", "done", "bot-disabled", "scheduler-paused"];

/** The list, with one schedule open. The key reads `<agent>:<name>`. */
export function scheduleAddress(bot: string, id: string): string {
  return `${SCHEDULES_ADDRESS}?schedule=${encodeURIComponent(`${bot}:${id}`)}`;
}

/** The open schedule of the `schedule` key: `<agent>:<name>`, or `<bot>/<id>` of an older link; ids hold neither mark. */
export function splitSchedule(key: string | null | undefined): { bot: string; id: string } | null {
  const at = key ? key.search(/[/:]/) : -1;
  return key && at > 0 && at < key.length - 1 ? { bot: key.slice(0, at), id: key.slice(at + 1) } : null;
}

/** The state filter of an address: `state`, or `status` of an older link. */
const stateOf = (query: URLSearchParams): string | null => query.get("state") ?? query.get("status");

export function filtersOf(query: URLSearchParams): SchedulesFilters {
  const status = STATUSES.find((one) => one === stateOf(query)) ?? NO_SCHEDULE_FILTERS.status;
  return { bot: query.get("bot") || null, status };
}

export function runsAddress({ range, bot, state }: RunsFilters): string {
  const query = new URLSearchParams();
  if (range !== "24h") {
    query.set("range", range);
  }
  if (bot) {
    query.set("bot", bot);
  }
  if (state !== "all") {
    query.set("state", state);
  }
  const text = query.toString();
  return text ? `${SCHEDULES_ADDRESS}/runs?${text}` : `${SCHEDULES_ADDRESS}/runs`;
}

export function runsFiltersOf(query: URLSearchParams): RunsFilters {
  const range: RunRange = query.get("range") === "7d" ? "7d" : "24h";
  const state: RunStateFilter = RUN_STATES.find((one) => one === stateOf(query)) ?? "all";
  return { range, bot: query.get("bot"), state };
}
