import { useEffect, useEffectEvent, useReducer, useRef, useState } from "react";
import type { StrategiesClient } from "../strategy-shared/client";
import type { ScreenState } from "../../design/contract/common";
import type { BuilderOptions, BuilderStep, StrategyFit, StrategyHoldout } from "../../design/contract/strategies";
import { Notice, Skeleton } from "../../design/primitives";
import { useAddressSync } from "../shared/addressSync";
import { splitAddress } from "../shared/routing";
import { toErrorView, useResource } from "../shared/resource";
import { StrategyResultsPanel } from "../strategy-shared/StrategyResultsPanel";
import { addressOf, placeOf } from "./address";
import { BuilderView } from "./BuilderView";
import {
  DEFAULTS,
  builderReducer,
  busy,
  correlationChanges,
  initialModel,
  placeOfModel,
  requestOf,
  type BuilderModel,
  type JobStep,
} from "./model";
import { useReturnsView } from "./ReturnsPanel";
import { combineKey } from "./returns";
import { CLOSED, nameOf, nameProblems, saveReducer } from "./save";

// S-40 as a container: loads the choices, keeps the person's choices in step with the address, starts and
// follows the jobs, loads the fit run the address names and saves the fit. All the looks are in BuilderView.

/** The choices that stay in the page, kept while the app runs, so Back returns to them. */
export interface BuilderMemory {
  read: () => BuilderModel | null;
  write: (model: BuilderModel) => void;
}

export interface StrategyBuilderProps {
  api: StrategiesClient;
  now: () => string;
  query: URLSearchParams;
  navigate: (address: string, options?: { replace?: boolean | undefined }) => void;
  memory?: BuilderMemory | undefined;
}

const noop = () => undefined;
const NO_RETURNS = { view: { status: "idle" }, combination: { status: "idle" }, onShow: noop, onCombine: noop } as const;
const NO_CHOICES = { datasets: [], profiles: [], library: [] };

export function StrategyBuilder(props: StrategyBuilderProps) {
  const { state, retry } = useResource<BuilderOptions>((signal) => props.api.choices(signal), { now: props.now });
  const data = state.data;
  if (data && data.choices.library.length > 0 && data.choices.datasets.length > 0) {
    return <Ready {...props} state={state} options={data} onReload={retry} />;
  }
  return (
    <BuilderView
      state={state}
      model={initialModel(NO_CHOICES, placeOf(props.query))}
      save={CLOSED}
      returns={NO_RETURNS}
      dispatch={noop}
      onSaveAction={noop}
      onSaveConfirm={noop}
      onStep={noop}
      onCorrelate={noop}
      onFit={noop}
      onCancel={noop}
      onRetry={retry}
      onNavigate={(address) => props.navigate(address)}
    />
  );
}

/** The results of a fit with the look it already had, if any. */
function Results({ api, fit, now }: { api: StrategiesClient; fit: StrategyFit; now: () => string }) {
  const look = useResource<{ holdout: StrategyHoldout | null }>(
    async (signal) => ({ holdout: await api.lookOf(fit.run, signal) }),
    { now },
  );
  if (look.state.data) {
    return <StrategyResultsPanel api={api} fit={fit} holdout={look.state.data.holdout} now={now} />;
  }
  return look.state.error ? (
    <Notice title="The results did not load" tone="danger" action={{ label: "Try again", onPress: look.retry }}>
      {look.state.error.message}
    </Notice>
  ) : (
    <Skeleton label="Loading the results" shape="chart" slow={look.state.slow} />
  );
}

function Ready(props: StrategyBuilderProps & { state: ScreenState<BuilderOptions>; options: BuilderOptions; onReload: () => void }) {
  const { api, options, navigate, memory, query } = props;
  const { choices } = options;
  const place = placeOf(query);
  const [model, dispatch] = useReducer(builderReducer, null, () => initialModel(choices, place, memory?.read() ?? null));
  const [save, dispatchSave] = useReducer(saveReducer, CLOSED);
  const [attempt, setAttempt] = useState(0);
  const returns = useReturnsView();
  const combineReturns = () => {
    const key = combineKey(model);
    return returns.combine(model)?.then((view) => (view ? dispatch({ type: "combined", key }) : undefined));
  };

  useEffect(() => {
    memory?.write(model);
  }, [memory, model]);

  useAddressSync(
    addressOf(placeOfModel(model)),
    addressOf(place),
    // A step is a place to go back to; a tick or a choice is not.
    (address) => navigate(address, { replace: (place.step ?? "candidates") === placeOf(splitAddress(address).query).step }),
    (address) => {
      const step = placeOf(splitAddress(address).query).step;
      dispatch({ type: "step", step: step ?? "candidates" });
    },
  );

  // A second press while the first request is on its way sends nothing, even before the page has drawn it.
  const sending = useRef(false);
  const run = (kind: JobStep) => {
    if (busy(model) || sending.current) {
      return undefined;
    }
    sending.current = true;
    // The correlation check reads the candidates and the threshold; what the Combine step holds does not stop it.
    const asked = kind === "correlation" ? { ...model, settings: { ...DEFAULTS, threshold: model.settings.threshold } } : model;
    const { request, problems } = requestOf(asked, choices.datasets, kind);
    dispatch({ type: "send", kind, names: request.candidates.map((candidate) => candidate.alpha) });
    if (problems.length > 0) {
      const message = problems.map((problem) => problem.message).join(" ");
      dispatch({ type: "refused", error: { code: "STRATEGY_INVALID", message, problems, retryable: false, command: "strategies fit" } });
      sending.current = false;
      return undefined;
    }
    // The button is busy until the job has started.
    return (kind === "correlation" ? api.fitCorrelation(request) : api.fit(request)).then(
      (job) => {
        sending.current = false;
        dispatch({ type: "started", job });
      },
      (error: unknown) => {
        sending.current = false;
        dispatch({ type: "refused", error: toErrorView(error) });
      },
    );
  };

  const step = (to: BuilderStep) => {
    dispatch({ type: "step", step: to });
    // Opening the correlation step is asking for it; an out-of-date result waits for Run again. A Returns view has no check.
    if (to === "correlation" && model.product === "strategy" && model.candidates.length > 1 && (!model.correlation || (model.step === "candidates" && correlationChanges(model).length > 0))) {
      return run("correlation");
    }
    return undefined;
  };

  // A reload on a later step: the check that step needs is not in the address, so it runs again.
  const started = useRef(false);
  const restore = useEffectEvent(() => {
    const needs = model.product === "strategy" && (model.step === "correlation" || model.step === "combine");
    if (needs && !model.fitRun && !model.correlation && model.candidates.length > 1) {
      run("correlation");
    }
  });
  useEffect(() => {
    if (!started.current) {
      started.current = true;
      restore();
    }
  }, []);

  const jobId = model.job?.id;
  const follow = useEffectEvent((id: string) => api.subscribe(id, (event) => dispatch({ type: "event", event })));
  useEffect(() => (jobId === undefined ? undefined : follow(jobId)), [jobId]);

  const wanted = model.fit ? null : model.fitRun;
  const load = useEffectEvent((fitRun: string, signal: AbortSignal) => {
    api.fitRun(fitRun, signal).then(
      (fit) => {
        if (!signal.aborted) {
          dispatch({ type: "loaded", fit, place });
        }
      },
      (error: unknown) => {
        if (!signal.aborted) {
          dispatch({ type: "missing", error: toErrorView(error) });
        }
      },
    );
  });
  useEffect(() => {
    if (wanted === null) {
      return undefined;
    }
    const controller = new AbortController();
    load(wanted, controller.signal);
    return () => controller.abort();
  }, [wanted, attempt]);

  // A double press on Save sends one `strategies save`, even before the page has drawn the first press.
  const saving = useRef(false);
  const confirmSave = () => {
    const fit = model.fit;
    if (!fit || save.saving || saving.current) {
      return undefined;
    }
    const problems = nameProblems(save);
    if (problems.length > 0) {
      dispatchSave({ type: "invalid", problems });
      return undefined;
    }
    saving.current = true;
    dispatchSave({ type: "send" });
    return api.save(fit.run, nameOf(save), save.note.trim()).then(
      (version) => navigate(`/research/strategies/${encodeURIComponent(version.strategy)}?version=${version.version}`),
      (error: unknown) => {
        saving.current = false;
        dispatchSave({ type: "refused", error: toErrorView(error) });
      },
    );
  };

  return (
    <BuilderView
      state={props.state}
      model={model}
      save={save}
      results={model.fit ? <Results key={model.fit.run} api={api} fit={model.fit} now={props.now} /> : null}
      returns={{ view: returns.viewOf(model), combination: returns.combinationOf(model), onShow: () => returns.show(model.target, model.candidates), onCombine: combineReturns }}
      dispatch={dispatch}
      onSaveAction={dispatchSave}
      onSaveConfirm={confirmSave}
      onStep={step}
      onCorrelate={() => run("correlation")}
      onFit={() => run("fit")}
      // A cancel that comes too late changes nothing: the job's own end arrives.
      onCancel={() => (model.job ? api.cancel(model.job.id).catch(() => undefined) : undefined)}
      onRetry={() => {
        if (model.fitError) {
          setAttempt((count) => count + 1);
        } else {
          props.onReload();
        }
      }}
      onNavigate={(address) => navigate(address)}
    />
  );
}
