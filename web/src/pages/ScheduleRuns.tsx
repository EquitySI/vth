import { useMemo } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { scheduleNodes } from "../api/nodes";
import { UpdatingMark } from "../design/primitives";
import { NowProvider } from "../screens/shared/clock";
import { createSchedulesApi } from "../screens/schedules/client";
import { runsFiltersOf } from "../screens/schedules/addresses";
import { Runs } from "../screens/schedules/Schedules";
import { useClock } from "../screens/schedules/useClock";

const nowIso = (): string => new Date().toISOString();

/** The runs board (Spec 16 section 18.23, `/schedules/runs`): the range, the agent and the run state are the
 * address's (`range`, `bot`, `state`; section 13.2; an older link's `status` is read too). */
export function ScheduleRuns() {
  const api = useMemo(() => createSchedulesApi(), []);
  const navigate = useNavigate();
  const location = useLocation();
  const clock = useClock();
  return (
    <NowProvider now={clock}>
      <UpdatingMark />
      <Runs api={api} nodes={scheduleNodes} now={nowIso} navigate={(to) => navigate(to)} filters={runsFiltersOf(new URLSearchParams(location.search))} />
    </NowProvider>
  );
}
