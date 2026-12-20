import { useEffect, useEffectEvent, useMemo, useReducer, useRef, useState } from "react";
import type { StrategiesClient } from "../strategy-shared/client";
import type { ScreenState } from "../../design/contract/common";
import type { StrategyAccount, StrategyDiff, StrategyFit } from "../../design/contract/strategies";
import { useResource, toErrorView } from "../shared/resource";
import { errorState, fullState, loadingState } from "../shared/state";
import { StrategyResultsPanel } from "../strategy-shared/StrategyResultsPanel";
import { versionName } from "../strategy-shared/words";
import { createSwitchClient, strategyAccounts } from "../switch-version/client";
import { SwitchHost } from "../switch-version/SwitchHost";
import { detailAddress, detailPlaceOf, type DetailPlace } from "./address";
import { RefitDialog, StartPaperDialog } from "./dialogs";
import { comparePair, dialogReducer, endProblem, orderValueProblem } from "./model";
import { startStrategyPaper, type StartPaper } from "./paper";
import { StrategyDetailView, type DetailData } from "./StrategyDetailView";
import { useDetailJob } from "./useDetailJob";

// S-41 as a container. The version, the view, Compare and the switch dialog are the address; this loads what they need,
// runs the reproduce and the refit, and starts a paper session of a version (simulated).

export interface StrategyDetailProps {
  api: StrategiesClient;
  now: () => string;
  name: string;
  query: URLSearchParams;
  navigate: (address: string, options?: { replace?: boolean | undefined }) => void;
  /** Starts the paper job; a test gives its own. */
  startPaper?: StartPaper | undefined;
}

export async function loadDetail(api: StrategiesClient, name: string, version: number | null, signal?: AbortSignal): Promise<DetailData> {
  const show = await api.show(name, version, signal);
  const run = show.version.fit_run;
  const failed = show.reproduced && !show.reproduced.ok ? show.reproduced.run : null;
  const [fit, holdout, options, reproduce] = await Promise.all([
    api.fitRun(run, signal),
    api.lookOf(run, signal),
    api.choices(signal),
    failed ? api.fitRun(failed, signal) : Promise.resolve(null),
  ]);
  const { data } = show.version;
  const dataset = options.choices.datasets.find((entry) => entry.id === data.dataset);
  return {
    show,
    fit,
    holdout,
    differences: reproduce?.reproduced?.differences ?? null,
    // A dataset that is gone still has the days the version read.
    dataset: { id: data.dataset, start: dataset?.start ?? data.start, end: dataset?.end ?? data.as_of },
  };
}

/** `strategies diff` of the two versions Compare names, read when they change. */
function useDiff(api: StrategiesClient, now: () => string, pair: [string, string] | null) {
  const key = pair?.join(" ") ?? null;
  const [attempt, setAttempt] = useState(0);
  const [answer, setAnswer] = useState<{ key: string; state: ScreenState<StrategyDiff> } | null>(null);
  const load = useEffectEvent((signal: AbortSignal) => {
    if (!key || !pair) {
      return;
    }
    api.diff(pair[0], pair[1], signal).then(
      (diff) => {
        if (!signal.aborted) {
          setAnswer({ key, state: fullState(diff, now()) });
        }
      },
      (error: unknown) => {
        if (!signal.aborted) {
          setAnswer({ key, state: errorState<StrategyDiff>(toErrorView(error)) });
        }
      },
    );
  });
  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    return () => controller.abort();
  }, [key, attempt]);
  return {
    diff: key === null ? null : answer?.key === key ? answer.state : loadingState<StrategyDiff>(),
    retry: () => {
      setAnswer(null);
      setAttempt((count) => count + 1);
    },
  };
}

interface LoadedProps extends StrategyDetailProps {
  place: DetailPlace;
  job: ReturnType<typeof useDetailJob>;
  /** Counts what this page changed: each change reads the version again. */
  changes: number;
  onChanged: () => void;
  note: Note | null;
  onNote: (note: Note | null) => void;
}

interface Note {
  ref: string;
  title: string;
  text: string;
}

function Loaded(props: LoadedProps) {
  const { api, now, name, place, navigate, job, changes } = props;
  const resource = useResource<DetailData>((signal) => loadDetail(api, name, place.version, signal), { now });
  const [dialog, dispatch] = useReducer(dialogReducer, null);
  const switching = useMemo(() => createSwitchClient(), []);
  // The accounts the Switch menu offers; a failed read leaves the menu off (the runs view still says what each runs).
  const accounts = useResource<StrategyAccount[]>((signal) => strategyAccounts(signal), { now });
  const refresh = resource.refresh;
  const read = useRef(changes);
  useEffect(() => {
    if (changes !== read.current) {
      read.current = changes;
      refresh();
    }
  }, [changes, refresh]);

  const data = resource.state.data;
  const shown = data?.show.version.version ?? null;
  const ref = shown === null ? null : versionName(name, shown);
  const compare = place.view === "versions" && place.compare !== null && place.compare !== shown && data?.show.versions.some((v) => v.version === place.compare) ? place.compare : null;
  const { diff, retry: retryDiff } = useDiff(api, now, shown !== null && compare !== null ? comparePair(name, shown, compare) : null);

  const go = (next: Partial<DetailPlace>, options?: { replace?: boolean }) => navigate(detailAddress(name, { ...place, ...next }), options);

  const reproduce = () => {
    if (!ref) {
      return undefined;
    }
    dispatch({ type: "close" });
    props.onNote(null);
    return job.reproduce(ref);
  };

  const askRefit = () => {
    if (ref && data) {
      dispatch({ type: "refit", ref, end: data.dataset.end });
    }
  };

  const submitRefit = () => {
    if (dialog?.kind !== "refit" || !data) {
      return;
    }
    dispatch({ type: "try" });
    if (endProblem(dialog.end, data.dataset) === null) {
      dispatch({ type: "close" });
      props.onNote(null);
      job.refit(dialog.ref, dialog.end);
    }
  };

  const askPaper = () => {
    if (ref) {
      props.onNote(null);
      dispatch({ type: "paper", ref });
    }
  };

  const submitPaper = () => {
    if (dialog?.kind !== "paper" || dialog.sending || !data) {
      return;
    }
    dispatch({ type: "try" });
    if (orderValueProblem(dialog.value) !== null) {
      return;
    }
    dispatch({ type: "send" });
    const started = dialog.ref;
    (props.startPaper ?? startStrategyPaper)(started, data.show.version.data.dataset, dialog.value, {
      started: () => {
        dispatch({ type: "close" });
        props.onNote({ ref: started, title: `A paper session of ${started} is starting`, text: "It runs as a job on the simulated account. Follow it on Paper; its stage shows here." });
        props.onChanged();
      },
      refused: (message) => dispatch({ type: "refused", message }),
    });
  };

  const write = (text: string) => dispatch({ type: "write", text });
  const close = () => dispatch({ type: "close" });

  return (
    <StrategyDetailView
      name={name}
      state={resource.state}
      place={place}
      today={now().slice(0, 10)}
      results={data ? <StrategyResultsPanel api={api} fit={data.fit} holdout={data.holdout} now={now} /> : null}
      diff={diff}
      job={job.job}
      note={props.note && props.note.ref === ref ? props.note : null}
      dialog={
        place.assign ? (
          <SwitchHost
            api={switching}
            accountKey={place.assign.account}
            target={place.assign.target}
            onClose={() => go({ assign: null }, { replace: true })}
            onSwitched={() => {
              accounts.refresh();
              props.onChanged();
            }}
          />
        ) : data && dialog?.kind === "refit" ? (
          <RefitDialog dialog={dialog} dataset={data.dataset} onWrite={write} onClose={close} onConfirm={submitRefit} />
        ) : data && dialog?.kind === "paper" ? (
          <StartPaperDialog dialog={dialog} show={data.show} onWrite={write} onClose={close} onConfirm={submitPaper} onReproduce={reproduce} />
        ) : null
      }
      onPlace={(next) => go(next)}
      onReproduce={reproduce}
      onRefit={askRefit}
      onStartPaper={askPaper}
      accounts={accounts.state.data ?? []}
      onSwitch={(account, target) => go({ view: "runs", compare: null, assign: { account, target } })}
      onCancelJob={job.cancel}
      onDismissJob={job.dismiss}
      onDismissNote={() => props.onNote(null)}
      onRetry={resource.retry}
      onRetryDiff={retryDiff}
      onNavigate={(address) => navigate(address)}
    />
  );
}

/** Mount it anew for another strategy (key it by the name): a running job belongs to one. */
export function StrategyDetail(props: StrategyDetailProps) {
  const place = detailPlaceOf(props.query);
  const [changes, setChanges] = useState(0);
  const [note, setNote] = useState<Note | null>(null);
  const changed = () => setChanges((count) => count + 1);
  const job = useDetailJob(props.api, (kind, ref, fit: StrategyFit) => {
    if (kind === "refit") {
      props.navigate(`/research/strategies/new?step=results&fit=${fit.run}`);
      return;
    }
    if (fit.reproduced?.ok) {
      setNote({ ref, title: `${ref} reproduces`, text: "The rows, every fold's weights, the next weights and the out-of-sample metrics equal what it pins." });
    }
    changed();
  });
  // Another version is another page of the same strategy: it loads from the start.
  return <Loaded key={place.version ?? "newest"} {...props} place={place} job={job} changes={changes} onChanged={changed} note={note} onNote={setNote} />;
}
