import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { ALERT_COUNTS_KEY } from "../api/alerts";
import { createHomeApi, countJobs } from "../api/home";
import { announceHalted } from "../api/trading";
import { useJobs } from "../api/jobs";
import { readAlertCounts } from "../api/shell";
import { viewed } from "../api/settings";
import { UpdatingMark } from "../design/primitives";
import { hasScreen, useRouteTable } from "../components/workspace/routeTable";
import { NowProvider } from "../screens/shared/clock";
import { createHomeMore } from "../screens/overview/more";
import { Overview as HomeScreen } from "../screens/overview/Overview";
import { useFirstRun } from "../screens/generate-examples/firstRun";
import { showJobs } from "../screens/overview/showJobs";

/** The time "ago" is measured against: it moves on every minute while Home is open. */
function useMinute(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 60_000);
    return () => clearInterval(timer);
  }, []);
  return now;
}

/** Home (S-03): the simple dashboard of D-128 over the PC's own commands. `ask`: Generate examples' question is asked
 * over it (`/examples/generate`). */
export function Overview({ ask = false }: { ask?: boolean }) {
  const navigate = useNavigate();
  useFirstRun(!ask);
  const table = useRouteTable();
  const jobs = useJobs();
  const counted = useMemo(() => countJobs(jobs), [jobs]);
  const latest = useRef(jobs);
  useEffect(() => {
    latest.current = jobs;
  }, [jobs]);
  const qc = useQueryClient();
  // The figure's counts are the shell's own read (`alerts list --limit 0`, every 15 s): a fresh answer of the shell is used, not asked again.
  const api = useMemo(
    () => ({
      ...createHomeApi(() => latest.current),
      alerts: () => viewed(() => qc.fetchQuery({ queryKey: ALERT_COUNTS_KEY, queryFn: readAlertCounts, staleTime: 5_000 }), "alerts list"),
    }),
    [qc],
  );
  // The agents, the jobs of this window with Cancel, the week's research and the critical alerts of Needs attention.
  const more = useMemo(() => createHomeMore(() => latest.current), []);
  const minute = useMinute();
  return (
    <NowProvider now={minute}>
      {/* The shell does not carry the "Updating" mark yet: Home's second reads say it from here. */}
      <UpdatingMark />
      <HomeScreen
        api={api}
        now={() => new Date().toISOString()}
        onOpen={navigate}
        onShowJobs={showJobs}
        ask={ask}
        onHalted={announceHalted}
        jobs={counted}
        liveAddress={hasScreen(table, "/live") ? "/live" : "/live/accounts"}
        exists={(address) => hasScreen(table, address)}
        more={more}
      />
    </NowProvider>
  );
}
