import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useJobs } from "../api/jobs";
import { UpdatingMark } from "../design/primitives";
import { createResearchHomeApi } from "../screens/research-home/client";
import { PeriodControl, periodKey, usePeriod } from "../screens/research-home/PeriodControl";
import { ResearchHome } from "../screens/research-home/ResearchHome";
import { NowProvider } from "../screens/shared/clock";

/** The time "ago" is measured against: it moves on every minute while the page is open. */
function useMinute(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 60_000);
    return () => clearInterval(timer);
  }, []);
  return now;
}

const nowIso = () => new Date().toISOString();

/** Research's Summary (`/research/summary`), where the section opens: the runs, alphas, strategies and data of the period
 * of the address, over `research summary`, `runs list --since --until` and the lists of the other tabs. */
export function ResearchSummary() {
  const navigate = useNavigate();
  const jobs = useJobs();
  const latest = useRef(jobs);
  useEffect(() => {
    latest.current = jobs;
  }, [jobs]);
  const api = useMemo(() => createResearchHomeApi(() => latest.current), []);
  const period = usePeriod();
  const minute = useMinute();
  return (
    <NowProvider now={minute}>
      <UpdatingMark />
      <ResearchHome key={periodKey(period)} api={api} now={nowIso} onOpen={navigate} period={period} jobs={jobs} picker={<PeriodControl />} />
    </NowProvider>
  );
}
