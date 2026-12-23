import { useEffect, useRef, useState, type ReactNode } from "react";
import { useResource } from "../shared/resource";
import { useRunReturns } from "../run-detail/useRunReturns";
import type { CodeApi } from "../alpha-studio/client";
import { runBlock, withLine, type CheckTab } from "../alpha-studio/studioModel";
import { COMPARE_LIMIT } from "../runs/runsModel";
import { AlphaPageView, type RunRefusal } from "./AlphaPageView";
import { runIdsOf, type AlphaPageApi, type AlphaPageData, type SetupRunHandle } from "./client";
import { CodeTab } from "./CodeTab";
import { ResultsTab } from "./ResultsTab";
import type { RunsPeriod } from "./RunsTable";
import { useCode } from "./useCode";
import { againAsk, againOf, failedOf, latestOf, pageAddress, type PageTab } from "./pageModel";

// The alpha page as a container: reads the alpha and its runs, the curves of its latest backtest, and follows the
// backtest Run starts. Run is `alphas setup NAME --run` with the values the code declares: one backtest, its setup
// stored with the run. Opened by Run again of a run's page (`?from=<id>`), Run repeats that backtest: its dataset, its
// days, its profile and its parameter values. The looks are in AlphaPageView; the Setup and Optimize tabs are the route's.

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
  /** The file of the alpha and its checks, which the Code tab shows. */
  studio: CodeApi;
  /** The check an old Studio address names (`?panel=`). */
  panel?: CheckTab | undefined;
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

export function AlphaPage({ api, name, tab, from = null, now, setup, optimize, studio, panel, point, onNavigate, onTab, onCopy, runsPeriod }: AlphaPageProps) {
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
  // The lines of the backtest Run started here, for the Output of the Code tab.
  const [output, setOutput] = useState<string[]>([]);
  const code = useCode(studio, name, {
    open: tab === "code",
    now,
    panel,
    // An alpha with no data of its own is checked on what it last ran on, else on the first dataset of this PC.
    dataset: async () => (!data || data.alpha.data !== null || data.alpha.universe !== null ? null : (datasetOf(data) ?? (await studio.firstDataset()))),
  });
  const block = runBlock(code.local.problems);
  const handle = useRef<SetupRunHandle | null>(null);
  useEffect(() => () => handle.current?.cancel(), []);

  // Back on Results from another tab: a run the Setup tab started is in the list.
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
    if (!data || running !== null || block !== null) {
      return;
    }
    setRefusal(null);
    setRunning({ percent: 0, label: "" });
    setOutput([]);
    api
      .runSetup(name, again ? againAsk(again) : { mode: "one", dataset: datasetOf(data) }, false, (event) => {
        if (event.type === "progress") {
          setRunning({ percent: event.percent, label: event.label });
          setOutput((lines) => withLine(lines, event.label));
        } else if (event.type === "notice") {
          setOutput((lines) => withLine(lines, event.message));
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
          const ids = runIdsOf(end.data);
          markFresh(ids);
          setOutput((lines) => ids.reduce((held, id) => withLine(held, `Saved as run ${id}.`), lines));
        } else {
          setOutput((lines) => withLine(lines, end.message));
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
      <CodeTab name={name} code={code} output={output} percent={running?.percent ?? null} />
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
      block={block}
      period={runsPeriod?.period}
      onTab={(next) => onTab(pageAddress(name, next, runsPeriod?.period))}
      onRun={run}
      onMenu={(id) => {
        if (id === "copy") {
          onCopy(name);
        }
      }}
      onClearRefusal={() => setRefusal(null)}
      onDuplicate={(to) => api.duplicate(name, to).then((copy) => onNavigate(pageAddress(copy.name, "results")))}
      onArchive={() => api.archive(name).then(() => onNavigate("/research/alphas"))}
      onVersionSource={(hash) => api.versionSource(name, hash)}
      onRetry={data ? resource.refresh : resource.retry}
      onAddress={onNavigate}
    />
  );
}
