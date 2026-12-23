import { useCallback, useEffect, useMemo, useState } from "react";
import { Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { useAddressState } from "../components/workspace/useAddressState";
import { UpdatingMark } from "../design/primitives";
import { compareAddressOf } from "../screens/compare/model";
import { createRunsApi } from "../screens/runs/client";
import { appAddress, pathOf, queryOf } from "../screens/runs/links";
import { runsPlaceOf } from "../screens/runs/address";
import { Runs as RunsScreen } from "../screens/runs/Runs";
import { periodKey, usePeriod } from "../screens/research-home/PeriodControl";
import { periodFilterOf, withRunsPeriod } from "../screens/research-home/periodLists";
import { withPeriod } from "../design/primitives/period";
import { NowProvider } from "../screens/shared/clock";

/** The keys of the list in the address (Spec 16 section 13.2); a key at its default is left out. */
const LIST_KEYS = ["query", "alpha", "dataset", "profile", "state", "kind", "sort", "dir", "size"] as const;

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

/** Runs (S-08, `/research/runs`): the design's list over `runs list --since --until` for the period of the address
 * (`?period=7d` by default). The filters, the sort and the page live in the address, so reload, Back and a copied link
 * bring the same view. Compare is a page of its own: a link to the list that names runs (`?compare=a,b`) goes there. */
export function Runs() {
  const period = usePeriod();
  const key = periodKey(period);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const api = useMemo(() => withRunsPeriod(createRunsApi(), period), [key]);
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [, set] = useAddressState({ query: "", alpha: "", dataset: "", profile: "", state: "", kind: "", sort: "", dir: "", size: "", page: 1 });
  const minute = useMinute();
  const place = runsPlaceOf(params);

  const onNavigate = useCallback(
    (to: string) => {
      const path = pathOf(to);
      const query = queryOf(to);
      if (path === "/research/runs") {
        set({
          ...Object.fromEntries(LIST_KEYS.map((key) => [key, query.get(key) ?? ""])),
          page: Number(query.get("page") ?? 1) || 1,
        });
        return;
      }
      navigate(appAddress(to));
    },
    [navigate, set],
  );

  const named = (params.get("compare") ?? "").split(",").filter((id) => id !== "");
  if (named.length > 0) {
    return <Navigate to={compareAddressOf(named)} replace />;
  }
  return (
    <NowProvider now={minute}>
      <UpdatingMark />
      <RunsScreen
        key={key}
        api={api}
        now={nowIso}
        onNavigate={onNavigate}
        place={place}
        periodFilter={periodFilterOf(period, minute.getTime(), null, (wider) => navigate(withPeriod(`/research/runs?${params.toString()}`, wider, ["page"])), "runs")}
      />
    </NowProvider>
  );
}
