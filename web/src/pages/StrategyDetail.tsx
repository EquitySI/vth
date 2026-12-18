import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { UpdatingMark } from "../design/primitives";
import { NowProvider } from "../screens/shared/clock";
import { createStrategiesApi } from "../screens/strategy-shared/client";
import { StrategyDetail as DetailScreen } from "../screens/strategy-detail/StrategyDetail";

/** The time "ago" is measured against: it moves on every minute. */
function useMinute(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 60_000);
    return () => clearInterval(timer);
  }, []);
  return now;
}

const nowIso = () => new Date().toISOString();

/** Strategy detail (S-41, `/research/strategies/:name`): one version in four views, with Compare, Reproduce and Refit. The version,
 * the view and Compare are in the address (Spec 16 section 13.2). */
export function StrategyDetail() {
  const { name = "" } = useParams();
  const api = useMemo(() => createStrategiesApi(), []);
  const navigate = useNavigate();
  const [query] = useSearchParams();
  const minute = useMinute();
  return (
    <NowProvider now={minute}>
      <UpdatingMark />
      <DetailScreen key={name} api={api} now={nowIso} name={name} query={query} navigate={(to, options) => navigate(to, { replace: options?.replace ?? false })} />
    </NowProvider>
  );
}
