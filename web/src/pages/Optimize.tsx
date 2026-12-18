import { useEffect, useMemo, useState } from "react";
import { Navigate, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { UpdatingMark } from "../design/primitives";
import { withPeriod } from "../design/primitives/period";
import { sharedOptimizeApi } from "../screens/optimize/client";
import { listQueryOf, newOptimizeAddress } from "../screens/optimize/address";
import { createOptimizeListApi } from "../screens/optimize/listClient";
import { Optimize as OptimizeForm } from "../screens/optimize/Optimize";
import { OptimizeList } from "../screens/optimize/OptimizeList";
import { OptimizeRun } from "../screens/optimize/OptimizeRun";
import { PeriodControl, periodKey, usePeriod } from "../screens/research-home/PeriodControl";
import { periodFilterOf } from "../screens/research-home/periodLists";
import { NowProvider } from "../screens/shared/clock";
import { placementWiring } from "../screens/workers/placement/wiring";

function useClock(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 1_000);
    return () => clearInterval(timer);
  }, []);
  return now;
}

const nowIso = () => new Date().toISOString();

/** The keys of the Research period in the address: they stay on every address the list writes. */
const PERIOD_KEYS = ["period", "from", "to"];

/** Optimize (S-11, PC): every optimization of the Research period at `/research/optimize`, the form that starts one at
 * `/research/optimize/new` (`?alpha=<name>` opens it with that alpha, `?from=<id>` with the settings of an earlier
 * optimization) and one optimization with its trials at `/research/optimize/:id`. */
export function Optimize() {
  const { id } = useParams();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const api = sharedOptimizeApi();
  const clock = useClock();
  const from = params.get("from");
  let page;
  if (id === "new") {
    page = <OptimizeForm key={`${from ?? ""}:${params.get("alpha") ?? ""}`} api={api} now={nowIso} from={from} alpha={params.get("alpha")} onNavigate={navigate} placement={placementWiring(navigate)} />;
  } else if (id) {
    page = <OptimizeRun key={id} api={api} id={id} now={nowIso} onNavigate={navigate} />;
  } else if (from !== null && params.get("period") !== "custom") {
    // The form was at /research/optimize?from= before the list took its place.
    page = <Navigate to={newOptimizeAddress(params.get("alpha"), from)} replace />;
  } else {
    page = <OptimizeListPage />;
  }
  return (
    <NowProvider now={clock}>
      <UpdatingMark />
      {page}
    </NowProvider>
  );
}

function OptimizeListPage() {
  const period = usePeriod();
  const key = periodKey(period);
  const navigate = useNavigate();
  const location = useLocation();
  const [params] = useSearchParams();
  const minute = Math.floor(Date.now() / 60_000);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const api = useMemo(() => createOptimizeListApi(period), [key]);
  const periodSearch = new URLSearchParams([...params].filter(([name]) => PERIOD_KEYS.includes(name))).toString();
  return (
    <OptimizeList
      key={key}
      api={api}
      now={nowIso}
      query={listQueryOf(params)}
      periodSearch={periodSearch}
      periodFilter={periodFilterOf(
        period,
        minute * 60_000,
        <PeriodControl />,
        (wider) => navigate(withPeriod(`${location.pathname}${location.search}`, wider, ["page"])),
        "optimizations",
      )}
      onNavigate={(address, options) => navigate(address, { replace: options?.replace ?? false })}
    />
  );
}
