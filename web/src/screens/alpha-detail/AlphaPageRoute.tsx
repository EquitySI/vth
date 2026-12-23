import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { UpdatingMark } from "../../design/primitives";
import { createStudioApi } from "../alpha-studio/client";
import { panelOf } from "../alpha-studio/studioModel";
import { sharedOptimizeApi } from "../optimize/client";
import { createOptimizeListApi } from "../optimize/listClient";
import { appAddress } from "../runs/links";
import { usePeriod, useEarliest } from "../research-home/PeriodControl";
import { NowProvider } from "../shared/clock";
import { placementWiring } from "../workers/placement/wiring";
import { AlphaPage } from "./AlphaPage";
import { createAlphaPageApi } from "./client";
import { OptimizeTab } from "./optimize/OptimizeTab";
import { pageAddress, pageTabOf } from "./pageModel";
import { createSetupApi } from "./setup/setupClient";
import { SetupTab } from "./setup/SetupTab";

const nowIso = () => new Date().toISOString();

/** The time "ago" is measured against: it moves on every minute while the page is open. */
function useMinute(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 60_000);
    return () => clearInterval(timer);
  }, []);
  return now;
}

function copyText(text: string): void {
  try {
    navigator.clipboard.writeText(text).catch(() => undefined);
  } catch {
    // The clipboard is blocked: the name stays on the screen to be selected by hand.
  }
}

/** The alpha page (`/research/alphas/:name?tab=results|setup|optimize|code`): the screens of its tabs with the APIs over the
 * commands. The tab is in the address; an address the old Studio wrote (`?panel=`) opens the code on that check. */
export function AlphaPageRoute() {
  const { name = "" } = useParams();
  const [query] = useSearchParams();
  const navigate = useNavigate();
  const minute = useMinute();
  const page = useMemo(() => createAlphaPageApi(), []);
  const setup = useMemo(() => createSetupApi(page), [page]);
  const studio = useMemo(() => createStudioApi(), []);
  const optimizeList = useMemo(() => createOptimizeListApi({ kind: "quick", id: "all" }), []);
  const tab = pageTabOf(query);
  const onNavigate = useCallback((to: string) => navigate(appAddress(to)), [navigate]);
  const placement = useMemo(() => placementWiring(onNavigate), [onNavigate]);
  const from = query.get("from");
  const period = usePeriod();
  const earliest = useEarliest();

  return (
    <NowProvider now={minute}>
      <UpdatingMark />
      <AlphaPage
        key={name}
        api={page}
        name={name}
        tab={tab}
        from={from}
        now={nowIso}
        setup={tab === "setup" ? (onStored) => <SetupTab api={setup} name={name} now={nowIso} onNavigate={onNavigate} onStored={onStored} placement={placement} /> : null}
        optimize={tab === "optimize" ? <OptimizeTab key={from ?? ""} api={sharedOptimizeApi()} list={optimizeList} name={name} now={nowIso} onNavigate={onNavigate} from={from} placement={placement} /> : null}
        studio={studio}
        panel={panelOf(query)}
        onNavigate={onNavigate}
        onTab={(address) => navigate(address, { replace: true })}
        onCopy={copyText}
        runsPeriod={{ period, earliest, onPeriod: (next) => navigate(pageAddress(name, tab, next)) }}
      />
    </NowProvider>
  );
}
