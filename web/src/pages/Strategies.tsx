import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { UpdatingMark } from "../design/primitives";
import { NowProvider } from "../screens/shared/clock";
import { Strategies as StrategiesScreen } from "../screens/strategies/Strategies";
import { createStrategiesApi } from "../screens/strategy-shared/client";
import { periodKey, usePeriod } from "../screens/research-home/PeriodControl";

/** The time "ago" is measured against: it moves on every minute while the list is open. */
function useMinute(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 60_000);
    return () => clearInterval(timer);
  }, []);
  return now;
}

const nowIso = () => new Date().toISOString();

/** Strategies (S-39, `/research/strategies`): the design's dense list over `strategies list --since --until`, read again every
 * 30 s while it is open, with the period of the address (`?period=7d` by default). A strategy with no fit inside the period
 * says "No fit in this period"; when none has one, the page offers a wider period. The search, the sort, the filter, the
 * page and its size are in the address (Spec 16 section 13.2). */
export function Strategies() {
  const period = usePeriod();
  const api = useMemo(() => createStrategiesApi(), []);
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const minute = useMinute();
  const go = useCallback((to: string, options?: { replace?: boolean | undefined }) => navigate(to, { replace: options?.replace ?? false }), [navigate]);

  return (
    <NowProvider now={minute}>
      <UpdatingMark />
      <StrategiesScreen key={periodKey(period)} api={api} now={nowIso} query={params} navigate={go} />
    </NowProvider>
  );
}
