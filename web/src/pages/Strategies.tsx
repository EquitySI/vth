import { useCallback, useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useAddressState } from "../components/workspace/useAddressState";
import { UpdatingMark } from "../design/primitives";
import { NowProvider } from "../screens/shared/clock";
import { Strategies as StrategiesScreen } from "../screens/strategies/Strategies";
import { createStrategiesApi } from "../screens/strategy-shared/client";
import { PeriodControl, periodKey, usePeriod } from "../screens/research-home/PeriodControl";
import { periodFilterOf } from "../screens/research-home/periodLists";
import { periodSentence, withPeriod } from "../design/primitives/period";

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

/** Strategies (S-39, `/research/strategies`): the design's list over `strategies list`, read again every 30 s while it is open,
 * with the period of the address (`?period=7d` by default): when no strategy has a version saved inside it, the page says
 * so and offers a wider one. The search and the sort are in the address (Spec 16 section 13.2). */
export function Strategies() {
  const period = usePeriod();
  const key = periodKey(period);
  const api = useMemo(() => createStrategiesApi(), []);
  const navigate = useNavigate();
  const location = useLocation();
  const [address, set] = useAddressState({ q: "", sort: "newest" });
  const minute = useMinute();
  const query = useMemo(() => new URLSearchParams({ q: address.q, sort: address.sort }), [address.q, address.sort]);

  const go = useCallback(
    (to: string, options?: { replace?: boolean | undefined }) => {
      const at = to.indexOf("?");
      const path = at === -1 ? to : to.slice(0, at);
      if (path === "/research/strategies") {
        const next = new URLSearchParams(at === -1 ? "" : to.slice(at + 1));
        set({ q: next.get("q") ?? "", sort: next.get("sort") ?? "newest" }, { replace: options?.replace ?? false });
        return;
      }
      navigate(to, { replace: options?.replace ?? false });
    },
    [navigate, set],
  );

  return (
    <NowProvider now={minute}>
      <UpdatingMark />
      <StrategiesScreen
        key={key}
        api={api}
        now={nowIso}
        query={query}
        navigate={go}
        periodFilter={periodFilterOf(
          period,
          minute.getTime(),
          <PeriodControl note="Filters strategies by when a version was saved. The metrics are those of the newest version." />,
          (wider) => navigate(withPeriod(`${location.pathname}${location.search}`, wider)),
          "strategies",
          `No fits in the ${periodSentence(period)}`,
        )}
      />
    </NowProvider>
  );
}
