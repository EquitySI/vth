import { useEffect, useEffectEvent, useReducer, useRef } from "react";
import type { MetricMap, StudioApi, StudioEvent } from "../../design/contract/alphas";
import type { Universe, UniverseApi } from "../../design/contract/universe";
import { useResource, toErrorView } from "../shared/resource";
import { riskBody } from "../../components/RiskPanel";
import { StudioView } from "./StudioView";
import {
  applyStudioEvent,
  formOf,
  initialStudioLocal,
  initialTab,
  modelOf,
  resetRun,
  runRequest,
  startedRun,
  studioReducer,
  withProblems,
  withSaved,
  withSetup,
  withValidate,
  type StudioModel,
  type StudioTab,
} from "./studioModel";

// S-07 as a container: opens the file of one alpha, runs Lint, Validate, Save and the streamed backtest
// against the API, and keeps what is typed in the run setup. All the looks are in StudioView.

export interface AlphaStudioProps {
  api: StudioApi;
  name: string;
  universe: Pick<UniverseApi, "markets">;
  /** The time of the data, from the clock the app uses. */
  now: () => string;
  /** Go to an address of this app: "/research/alphas", "/research/runs/r_a91c47e0". */
  onNavigate: (address: string) => void;
  /** The panel the address asks for (?panel=validate); left out, the file decides. */
  panel?: StudioTab | undefined;
  /** Write the panel the person opened into the address, without a new history entry. */
  onPanel?: ((address: string) => void) | undefined;
  /** The run the address names (`?run=`): shown in Result on opening. */
  runId?: string | undefined;
  /** The metrics of a run the address names; `null` when there is none such. */
  restore?: ((id: string, signal: AbortSignal) => Promise<MetricMap | null>) | undefined;
  /** A backtest finished: the address names its run. */
  onRun?: ((id: string) => void) | undefined;
  /** Drawn in the Code tab of the alpha page, under the page's title. */
  embedded?: boolean | undefined;
}

export function AlphaStudio({ api, name, universe, now, onNavigate, panel, onPanel, runId, restore, onRun, embedded }: AlphaStudioProps) {
  const [local, dispatch] = useReducer(studioReducer, undefined, () => initialStudioLocal());
  const generation = useRef(0);
  const resource = useResource<StudioModel>(
    (signal) =>
      Promise.all([api.open(name, signal), universe.markets(signal), runId && restore ? restore(runId, signal).catch(() => null) : Promise.resolve(null)]).then(
        ([opened, markets, metrics]) => {
          // The run the address names is the run of this reading: its metrics are the Result.
          const view =
            runId && metrics
              ? { ...opened.studio, run: { state: "succeeded" as const, percent: 100, run_id: runId, metrics, error: null, output: [] } }
              : opened.studio;
          if (!signal.aborted) {
            // The file was read: its tab, and what was typed about the last reading, start again.
            dispatch({ type: "opened", tab: panel ?? (runId && metrics ? "result" : initialTab(view)) });
          }
          generation.current += 1;
          return modelOf({ ...opened, studio: view }, markets, generation.current);
        },
      ),
    { now },
  );
  const { patch } = resource;
  const model = resource.state.data;

  const onEvent = useEffectEvent((event: StudioEvent) => {
    patch((current) => applyStudioEvent(current, event));
    dispatch({ type: "tab", tab: event.type === "finished" ? "result" : "output" });
    if (event.type === "finished") {
      onRun?.(event.run_id);
    }
    if (event.type !== "progress") {
      // The backtest ended: Run backtest takes a press again.
      dispatch({ type: "done", what: "run" });
    }
  });
  useEffect(() => api.subscribe((event) => onEvent(event)), [api]);

  // The code now: what is typed, else the file as it was read. Each call that sends it sends this.
  const code = local.text ?? model?.view.code ?? "";
  // One call of each kind at a time: a second press while one is out does nothing.
  const out = useRef(new Set<string>());
  const once = (what: string, start: () => Promise<unknown>): void => {
    if (out.current.has(what)) {
      return;
    }
    out.current.add(what);
    void start().finally(() => out.current.delete(what));
  };

  // Lint while typing, as built: a pause of 500 ms after the last key, and once for the file as it is opened. The answer marks the editor.
  const opened = model?.generation ?? 0;
  useEffect(() => {
    if (opened === 0) {
      return undefined;
    }
    const controller = new AbortController();
    const timer = setTimeout(() => {
      api.lint(name, code, controller.signal).then(
        ({ problems }) => patch((current) => withProblems(current, problems)),
        // The server may be restarting: the old marks stay.
        () => undefined,
      );
    }, 500);
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [api, name, code, opened, patch]);

  const lint = () => {
    if (!model) {
      return;
    }
    dispatch({ type: "started", what: "lint" });
    once("lint", () =>
      api.lint(name, code).then(
        ({ problems }) => {
          patch((current) => withProblems(current, problems));
          dispatch({ type: "done", what: "lint" });
          dispatch({ type: "tab", tab: "problems" });
        },
        (error: unknown) => dispatch({ type: "failed", what: "lint", error: toErrorView(error) }),
      ),
    );
  };

  const validate = () => {
    if (!model) {
      return;
    }
    dispatch({ type: "started", what: "validate" });
    dispatch({ type: "tab", tab: "validate" });
    const form = formOf(model.view, local.form);
    once("validate", () => api.validate(name, code, model.view.universe === null ? form.dataset || null : null).then(
      (result) => {
        patch((current) => withValidate(current, result));
        dispatch({ type: "done", what: "validate" });
      },
      (error: unknown) => dispatch({ type: "failed", what: "validate", error: toErrorView(error) }),
    ));
  };

  const save = () => {
    if (!model || out.current.has("save")) {
      return;
    }
    dispatch({ type: "started", what: "save" });
    once("save", () =>
      api.save(name, code, model.view.etag).then(
        (saved) => {
          patch((current) => withSaved(current, saved, code));
          dispatch({ type: "saved" });
        },
        (error: unknown) => {
          const view = toErrorView(error);
          // The file changed on disk since it was read: `alphas save --if-match` refused it.
          const changed = view.code === "ALPHA_CONFLICT" || /changed on disk/.test(view.message);
          dispatch(changed ? { type: "conflict", message: view.message } : { type: "failed", what: "save", error: view });
        },
      ),
    );
  };

  const run = () => {
    if (!model || out.current.has("run")) {
      return;
    }
    const request = runRequest({ ...model.view, code }, formOf(model.view, local.form), riskBody(local.risk));
    if (!request) {
      return;
    }
    dispatch({ type: "started", what: "run" });
    dispatch({ type: "tab", tab: "output" });
    patch(startedRun);
    once("run", () =>
      api.run(request).then(
        // The run is on its way: its progress and its end come as events.
        () => undefined,
        (error: unknown) => {
          patch(resetRun);
          dispatch({ type: "failed", what: "run", error: toErrorView(error) });
        },
      ),
    );
  };

  /** Compare with risk controls: the same setup run raw, managed and as a benchmark; it saves no run. */
  const compare = () => {
    if (!model || out.current.has("compare")) {
      return;
    }
    const request = runRequest({ ...model.view, code }, formOf(model.view, local.form), riskBody(local.risk));
    if (!request || Object.keys(request.risk).length === 0) {
      return;
    }
    dispatch({ type: "started", what: "compare" });
    dispatch({ type: "tab", tab: "result" });
    once("compare", () =>
      api.compare(request).then(
        (result) => dispatch({ type: "compared", result }),
        (error: unknown) => dispatch({ type: "failed", what: "compare", error: toErrorView(error) }),
      ),
    );
  };

  /** Change data: `alphas save NAME --data` with the etag of the file, and what it answers is what the screen shows. */
  const useData = (chosen: Universe) => {
    if (!model || out.current.has("data")) {
      return;
    }
    dispatch({ type: "started", what: "data" });
    once("data", () =>
      api.setUniverse(name, chosen, model.view.etag).then(
        (setup) => {
          if ((setup.currency ?? model.view.currency) !== model.view.currency) {
            dispatch({ type: "newSetup" });
          }
          patch((current) => withSetup(current, setup));
          dispatch({ type: "done", what: "data" });
          dispatch({ type: "closeData" });
        },
        (error: unknown) => {
          dispatch({ type: "failed", what: "data", error: toErrorView(error) });
          dispatch({ type: "closeData" });
        },
      ),
    );
  };

  const reload = () => {
    dispatch({ type: "cancelDiscard" });
    resource.refresh();
  };

  return (
    <StudioView
      embedded={embedded}
      name={name}
      state={resource.state}
      local={local}
      onTab={(tab) => {
        dispatch({ type: "tab", tab });
        onPanel?.(`/research/alphas/${encodeURIComponent(name)}?panel=${tab}`);
      }}
      onMoreProblems={() => dispatch({ type: "moreProblems" })}
      onChooseLine={(line) => dispatch({ type: "chooseLine", line })}
      onText={(value) => dispatch({ type: "text", value })}
      onDataset={(value) => dispatch({ type: "dataset", value })}
      onPickData={(value) => dispatch({ type: "pickData", value })}
      onCloseData={() => dispatch({ type: "closeData" })}
      onUseData={useData}
      onProfile={(value) => dispatch({ type: "profile", value })}
      onCapital={(value) => dispatch({ type: "capital", value })}
      onParam={(field, value) => dispatch({ type: "param", name: field, value })}
      onSave={save}
      onLint={lint}
      onValidate={validate}
      onRun={run}
      onRisk={(value) => dispatch({ type: "risk", value })}
      onCompare={compare}
      onAskDiscard={() => dispatch({ type: "askDiscard" })}
      onConfirmDiscard={reload}
      onCancelDiscard={() => dispatch({ type: "cancelDiscard" })}
      onClearNotice={() => dispatch({ type: "clearNotice" })}
      onRetry={model ? resource.refresh : resource.retry}
      onAddress={onNavigate}
    />
  );
}
