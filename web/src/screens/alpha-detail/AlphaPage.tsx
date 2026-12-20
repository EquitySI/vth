import { useEffect, useRef, useState, type ReactNode } from "react";
import { useResource } from "../shared/resource";
import { useRunReturns } from "../run-detail/useRunReturns";
import { COMPARE_LIMIT } from "../runs/runsModel";
import { AlphaPageView, type RunRefusal } from "./AlphaPageView";
import { runIdsOf, type AlphaPageApi, type AlphaPageData, type SetupRunHandle } from "./client";
import { ResultsTab } from "./ResultsTab";
import type { RunsPeriod } from "./RunsTable";
import { againAsk, againOf, failedOf, latestOf, pageAddress, type PageTab } from "./pageModel";

// The alpha page as a container: reads the alpha and its runs, the curves of its latest backtest, and follows the
// backtest Run starts. Run is `alphas setup NAME --run` with the values the code declares: one backtest, its setup
// stored with the run. Opened by Run again of a run's page (`?from=<id>`), Run repeats that backtest: its dataset, its
// days, its profile and its parameter values. The looks are in AlphaPageView; the Setup, Optimize and Code tabs are the route's.

export interface AlphaPageProps {
  api: AlphaPageApi;
  name: string;
  tab: PageTab;
  /** `?from=<id>`: the run Run again of a run's page asked to repeat. */
  from?: string | null | undefined;
  now: () => string;
  /** The bodies of the other tabs, which the route builds. Setup is given the page's mark for the runs it stores. */
  setup: ((onStored: (ids: readonly string[]) => void) => ReactNode) | null;
  optimize: ReactNode;
  code: ReactNode;
  /** The point the charts show before anyone points at them (a test). */
  point?: number | undefined;
  /** Go to an address of this app. */
  onNavigate: (address: string) => void;
  /** Write the tab into the address, without a new history entry. */
  onTab: (address: string) => void;
  /** Put text on the clipboard. */
  onCopy: (text: string) => void;
  /** The period of the runs table (`?period=`); left out, the table holds every run read. */
  runsPeriod?: RunsPeriod | undefined;
}

/** The dataset a backtest of an alpha with no data of its own reads: the one its newest run read. */
function datasetOf(data: AlphaPageData): string | null {
  if (data.alpha.data !== null || data.alpha.universe !== null) {
    return null;
  }
  return data.runs.find((run) => run.dataset !== "")?.dataset ?? null;
}

export function AlphaPage({ api, name, tab, from = null, now, setup, optimize, code, point, onNavigate, onTab, onCopy, runsPeriod }: AlphaPageProps) {
  const resource = useResource<AlphaPageData>((signal) => api.show(name, signal), { now });
  const data = resource.state.data;
  const latest = data ? latestOf(data.runs) : null;
  const again = data ? againOf(data.runs, from) : null;
  const returns = useRunReturns((id, signal) => api.returns(id, signal), latest?.id ?? "", latest !== null && tab === "results", now);
  const [runsPage, setRunsPage] = useState(1);
  const [picked, setPicked] = useState<string[]>([]);
  const [fresh, setFresh] = useState<ReadonlySet<string>>(new Set());
  const [running, setRunning] = useState<{ percent: number; label: string } | null>(null);
  const [refusal, setRefusal] = useState<RunRefusal | null>(null);
  const handle = useRef<SetupRunHandle | null>(null);
  useEffect(() => () => handle.current?.cancel(), []);

  // Back on Results from another tab: a run the Setup or the Code tab started is in the list.
  const shown = useRef(tab);
  const { refresh } = resource;
  useEffect(() => {
    if (tab === "results" && shown.current !== "results") {
      refresh();
    }
    shown.current = tab;
  }, [tab, refresh]);

  // The runs a run stored are marked New on Results, and the table goes back to its first page.
  const markFresh = (ids: readonly string[]) => {
    setFresh((current) => new Set([...current, ...ids]));
    setRunsPage(1);
  };

  const run = () => {
    if (!data || running !== null) {
      return;
    }
    setRefusal(null);
    setRunning({ percent: 0, label: "" });
    api
      .runSetup(name, again ? againAsk(again) : { mode: "one", dataset: datasetOf(data) }, false, (event) => {
        if (event.type === "progress") {
          setRunning({ percent: event.percent, label: event.label });
        }
      })
      .then(
        (started) => {
          handle.current = started;
          return started.done;
        },
        (error: unknown) => ({ ok: false as const, code: "NETWORK", message: error instanceof Error ? error.message : "Cannot reach the PC.", checks: [], trials: null, needsConfirm: false }),
      )
      .then((end) => {
        handle.current = null;
        setRunning(null);
        if (end.ok) {
          markFresh(runIdsOf(end.data));
        } else {
          setRefusal({ message: end.message, checks: end.checks.map((check) => check.text) });
        }
        resource.refresh();
      });
  };

  const toggle = (id: string) =>
    setPicked((current) => (current.includes(id) ? current.filter((key) => key !== id) : current.length >= COMPARE_LIMIT ? current : [...current, id]));

  const body =
    tab === "results" ? (
      data ? (
        <ResultsTab
          name={name}
          runs={data.runs}
          total={data.total}
          latest={latest}
          failed={failedOf(data.runs)}
          returns={returns.state}
          running={running}
          runsPage={runsPage}
          picked={picked}
          fresh={fresh}
          point={point}
          onRun={run}
          onRetryReturns={returns.retry}
          onRunsPage={setRunsPage}
          onToggle={toggle}
          onClearPicks={() => setPicked([])}
          onCompare={() => onNavigate(`/research/runs/compare?ids=${picked.join(",")}`)}
          onAddress={onNavigate}
          runsPeriod={runsPeriod ? { ...runsPeriod, onPeriod: (next) => { setRunsPage(1); runsPeriod.onPeriod(next); } } : undefined}
        />
      ) : null
    ) : tab === "setup" ? (
      setup?.(markFresh)
    ) : tab === "optimize" ? (
      optimize
    ) : (
      code
    );

  return (
    <AlphaPageView
      name={name}
      state={resource.state}
      tab={tab}
      body={body}
      running={running}
      refusal={refusal}
      again={again?.id ?? null}
      onTab={(next) => onTab(pageAddress(name, next, runsPeriod?.period))}
      onRun={run}
      onMenu={(id) => (id === "copy" ? onCopy(name) : onTab(pageAddress(name, "code")))}
      onClearRefusal={() => setRefusal(null)}
      onDuplicate={(to) => api.duplicate(name, to).then((copy) => onNavigate(pageAddress(copy.name, "results")))}
      onArchive={() => api.archive(name).then(() => onNavigate("/research/alphas"))}
      onVersionSource={(hash) => api.versionSource(name, hash)}
      onRetry={data ? resource.refresh : resource.retry}
      onAddress={onNavigate}
    />
  );
}
