import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { createHomeApi, countJobs } from "../api/home";
import { useJobs } from "../api/jobs";
import { UpdatingMark } from "../design/primitives";
import { hasScreen, useRouteTable } from "../components/workspace/routeTable";
import { NowProvider } from "../screens/shared/clock";
import { Overview as HomeScreen } from "../screens/overview/Overview";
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

/** Home (S-03): the simple dashboard of D-128 over the PC's own commands. */
export function Overview() {
  const navigate = useNavigate();
  const table = useRouteTable();
  const jobs = useJobs();
  const counted = useMemo(() => countJobs(jobs), [jobs]);
  const latest = useRef(jobs);
  useEffect(() => {
    latest.current = jobs;
  }, [jobs]);
  const api = useMemo(() => createHomeApi(() => latest.current), []);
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
        onGenerate={() => navigate("/examples")}
        jobs={counted}
        liveAddress={hasScreen(table, "/trading") ? "/trading" : "/connectors"}
        exists={(address) => hasScreen(table, address)}
      />
    </NowProvider>
  );
}
