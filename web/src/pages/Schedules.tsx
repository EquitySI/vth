import { useCallback, useMemo } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { scheduleNodes } from "../api/nodes";
import { useAddressState } from "../components/workspace/useAddressState";
import type { SchedulesFilters } from "../design/contract/schedules";
import { UpdatingMark } from "../design/primitives";
import { NowProvider } from "../screens/shared/clock";
import { createSchedulesApi } from "../screens/schedules/client";
import { SCHEDULES_ADDRESS, filtersOf } from "../screens/schedules/addresses";
import { Schedules as SchedulesScreen } from "../screens/schedules/Schedules";
import { useClock } from "../screens/schedules/useClock";

const browserZone = (): string => {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
};

const nowIso = (): string => new Date().toISOString();

/** The schedules (Spec 16 section 18.23, `/schedules`): the design's screen over the calls of `api/schedules.ts`.
 * The agent and state filters and the open schedule live in the address (section 13.2): `bot`, `state` and
 * `schedule=<agent>:<name>`. An older link's `status` is read, and written back as `state` at the next change. */
export function Schedules() {
  const api = useMemo(() => createSchedulesApi(), []);
  const navigate = useNavigate();
  const location = useLocation();
  const clock = useClock();
  const [address, set] = useAddressState({ bot: "", state: "all", status: "all", schedule: "" });
  const filters = filtersOf(new URLSearchParams(location.search));

  const onFilter = useCallback(
    (change: Partial<SchedulesFilters>) => {
      set({
        ...(change.bot !== undefined ? { bot: change.bot ?? "" } : {}),
        ...(change.status !== undefined ? { state: change.status, status: "all" } : {}),
      });
    },
    [set],
  );

  // Opening a schedule, or going back to the list, keeps the filters the person set.
  const go = useCallback(
    (to: string) => {
      const at = to.indexOf("?");
      const path = at === -1 ? to : to.slice(0, at);
      if (path !== SCHEDULES_ADDRESS) {
        navigate(to);
        return;
      }
      const query = new URLSearchParams(at === -1 ? "" : to.slice(at));
      const current = new URLSearchParams(location.search);
      for (const key of ["bot", "state", "status"]) {
        const value = current.get(key);
        if (value !== null && !query.has(key)) {
          query.set(key, value);
        }
      }
      const text = query.toString().replace(/%3A/gi, ":");
      navigate(text ? `${path}?${text}` : path);
    },
    [navigate, location.search],
  );

  return (
    <NowProvider now={clock}>
      <UpdatingMark />
      <SchedulesScreen
        api={api}
        nodes={scheduleNodes}
        now={nowIso}
        navigate={go}
        selected={address.schedule || undefined}
        filters={filters}
        onFilter={onFilter}
        timezone={browserZone()}
      />
    </NowProvider>
  );
}
