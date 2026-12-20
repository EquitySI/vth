import { useCallback, useEffect, useMemo, useState } from "react";
import { Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { useAddressState } from "../components/workspace/useAddressState";
import { Button, Dialog, PaneProvider, UpdatingMark } from "../design/primitives";
import { createCompareApi } from "../screens/compare/client";
import { Compare } from "../screens/compare/Compare";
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
 * (`?period=7d` by default). The filters, the sort and the page, and the runs of the Compare dialog (`?compare=a,b`), live
 * in the address, so reload, Back and a copied link bring the same view. */
export function Runs() {
  const period = usePeriod();
  const key = periodKey(period);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const api = useMemo(() => withRunsPeriod(createRunsApi(), period), [key]);
  const compareApi = useMemo(() => createCompareApi(), []);
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [address, set] = useAddressState({ query: "", alpha: "", dataset: "", profile: "", state: "", kind: "", sort: "", dir: "", size: "", page: 1, compare: "" });
  const minute = useMinute();
  const place = runsPlaceOf(params);

  const onNavigate = useCallback(
    (to: string) => {
      const path = pathOf(to);
      const query = queryOf(to);
      if (path === "/research/runs") {
        const compare = query.get("compare");
        if (compare !== null) {
          set({ compare }, { replace: false });
          return;
        }
        set({
          ...Object.fromEntries(LIST_KEYS.map((key) => [key, query.get(key) ?? ""])),
          page: Number(query.get("page") ?? 1) || 1,
        });
        return;
      }
      if (path === "/research/runs/compare") {
        set({ compare: query.get("ids") ?? "" }, { replace: true });
        return;
      }
      navigate(appAddress(to));
    },
    [navigate, set],
  );

  const ids = address.compare === "" ? [] : address.compare.split(",");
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
      {ids.length > 0 ? (
        <Dialog
          title="Compare runs"
          size="wide"
          onClose={() => set({ compare: "" })}
          actions={<Button label="Close" variant="secondary" onPress={() => set({ compare: "" })} />}
        >
          <PaneProvider focused={false}>
            <Compare api={compareApi} ids={ids} now={nowIso} onNavigate={onNavigate} embedded />
          </PaneProvider>
        </Dialog>
      ) : null}
    </NowProvider>
  );
}

/** The address Compare had before it became the dialog of Runs: `/research/runs/compare?ids=a,b` goes to `/research/runs?compare=a,b`. */
export function CompareRedirect() {
  const [params] = useSearchParams();
  const ids = params.get("ids") ?? "";
  return <Navigate to={ids === "" ? "/research/runs" : `/research/runs?${new URLSearchParams({ compare: ids }).toString()}`} replace />;
}
