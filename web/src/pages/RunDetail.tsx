import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { UpdatingMark } from "../design/primitives";
import { withBook } from "../screens/book-form/bookRun";
import { createRunsApi } from "../screens/runs/client";
import { appAddress } from "../screens/runs/links";
import { RunDetail as RunDetailScreen } from "../screens/run-detail/RunDetail";
import { NowProvider } from "../screens/shared/clock";
import { CompareRedirect } from "./Runs";

/** The time "ago" and "elapsed" are measured against: it moves on every second while a run is going, every minute otherwise. */
function useClock(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 1_000);
    return () => clearInterval(timer);
  }, []);
  return now;
}

const nowIso = () => new Date().toISOString();

/** Run detail (S-09, `/research/runs/:id`): the design's screen over `runs show`, `runs series`, `runs steps` and the trades; a book run's legs are read with `runs series --leg`. */
export function RunDetail() {
  const { id = "" } = useParams();
  const api = useMemo(() => withBook(createRunsApi()), []);
  const navigate = useNavigate();
  const now = useClock();
  // `/research/runs/compare?ids=a,b` is the address Compare had as a page: it opens the dialog of Runs.
  if (id === "compare") {
    return <CompareRedirect />;
  }
  return (
    <NowProvider now={now}>
      <UpdatingMark />
      <RunDetailScreen key={id} api={api} id={id} now={nowIso} onNavigate={(to) => navigate(appAddress(to))} />
    </NowProvider>
  );
}
