import { useEffect, useReducer, useRef } from "react";
import { alphaSetup, type SetupParamRow } from "../../../api/alphas";
import { apiError } from "../../../design/contract/common";
import type { GridMode, OptimizeApi, OptimizeOptions, OptimizeRequest } from "../../../design/contract/optimize";
import type { OptimizeClient } from "../../optimize/client";
import { draftFromRequest, formReducer, initialModel, requestOf, requestOfView, startState, type DraftField, type ParamField } from "../../optimize/form";
import { OptimizeRun } from "../../optimize/OptimizeRun";
import type { OptimizeListApi } from "../../optimize/types";
import { guard } from "../../runs/client";
import { toErrorView, useResource } from "../../shared/resource";
import { usePlacement, type PlacementWiring } from "../../workers/placement/usePlacement";
import { draftFromSpec, initialTabLocal, needsCapAnswer, tabReducer } from "./optimizeModel";
import { OptimizeTabView, type OptimizeLoaded } from "./OptimizeTabView";

// The Optimize tab of one alpha as a container: its optimizations (newest first), and Run optimize, which opens the form
// filled from the alpha's declaration (`alphas setup`): the grid the code declares, by its step; or, with `?from=`, the
// settings of an earlier optimization. The form asks the engine how many trials the grid makes after each change, asks
// first above the cap, then starts the optimization where "Run on" says and shows it under the list, in the tab. Start
// again and Change settings of a past optimization read its settings first.

/** How long the form waits after the last change before it asks the engine to count. */
export const PREVIEW_DELAY_MS = 400;
/** How many optimizations the tab lists; the Optimize list has the rest. */
export const PAST_RUNS = 5;

/** `datasetOf`: the dataset the start names, which "Run on" asks about. */
type TabApi = OptimizeApi & Partial<Pick<OptimizeClient, "datasetOf">>;

export interface OptimizeTabProps {
  api: TabApi;
  list: OptimizeListApi;
  name: string;
  now: () => string;
  onNavigate: (address: string) => void;
  /** An earlier optimization of this alpha whose settings fill the form (`?from=`). */
  from?: string | null | undefined;
  /** "Run on": the workers of the main. Left out: no control, it runs on this computer. */
  placement?: PlacementWiring | undefined;
}

async function loadTab(api: OptimizeApi, list: OptimizeListApi, name: string, from: string | null, signal: AbortSignal): Promise<OptimizeLoaded> {
  const [options, page, setup, earlier] = await Promise.all([
    api.options(signal),
    list.list({ alpha: name, query: null, sort: { key: "started", asc: false }, page: 1, page_size: PAST_RUNS }, signal),
    guard(() => alphaSetup(name, { mode: "grid" }), "alphas setup"),
    from === null ? null : api.show(from, signal).then(requestOfView, () => null),
  ]);
  const alpha = options.alphas.find((candidate) => candidate.name === name);
  if (!alpha) {
    throw apiError("NOT_FOUND", `alpha ${name} is not in the library`, { command: "alphas library" });
  }
  // Settings of another alpha's optimization do not fill this alpha's form.
  const prefill = earlier !== null && earlier.alpha === name ? earlier : null;
  return {
    alpha,
    options,
    params: setup.spec.params,
    profile: setup.setup.profiles[0] ?? null,
    past: page.items,
    pastTotal: page.total,
    from: prefill ? from : null,
    prefill,
  };
}

export function OptimizeTab({ api, list, name, now, onNavigate, from = null, placement }: OptimizeTabProps) {
  const resource = useResource<OptimizeLoaded>((signal) => loadTab(api, list, name, from, signal), { now });
  const loaded = resource.state.data;
  if (loaded) {
    return <Ready api={api} name={name} now={now} loaded={loaded} reload={resource.refresh} onNavigate={onNavigate} placement={placement} />;
  }
  return <OptimizeTabView name={name} state={resource.state} model={null} local={initialTabLocal(false)} on={null} run={null} onRetry={resource.retry} onOpen={onNavigate} />;
}

interface ReadyProps {
  api: TabApi;
  name: string;
  now: () => string;
  loaded: OptimizeLoaded;
  reload: () => void;
  onNavigate: (address: string) => void;
  placement: PlacementWiring | undefined;
}

function initialForm(options: OptimizeOptions, name: string, params: readonly SetupParamRow[], profile: string | null, prefill: OptimizeRequest | null) {
  return initialModel(prefill ? draftFromRequest(prefill, options) : draftFromSpec(options, name, params, profile));
}

function Ready({ api, name, now, loaded, reload, onNavigate, placement }: ReadyProps) {
  const [model, dispatchForm] = useReducer(formReducer, undefined, () => initialForm(loaded.options, name, loaded.params, loaded.profile, loaded.prefill));
  const [local, dispatch] = useReducer(tabReducer, undefined, () => initialTabLocal(loaded.past.length === 0 || loaded.prefill !== null));
  const starting = useRef<AbortController | null>(null);
  useEffect(() => () => starting.current?.abort(), []);
  const place = usePlacement(placement, { kind: "optimize", alpha: name, dataset: api.datasetOf?.(name) ?? null });

  // After a change the engine counts the trials the grid and the constraint leave, or refuses them.
  const { draft } = model;
  useEffect(() => {
    if (!local.studioOpen) {
      return undefined;
    }
    const request = requestOf(draft);
    if (request === null) {
      return undefined;
    }
    const controller = new AbortController();
    const timer = setTimeout(() => {
      dispatchForm({ type: "checking" });
      api.preview(request, controller.signal).then(
        (preview) => {
          if (!controller.signal.aborted) {
            dispatchForm({ type: "previewed", combinations: preview.combinations });
          }
        },
        (error: unknown) => {
          if (!controller.signal.aborted) {
            const view = toErrorView(error);
            const field = view.code === "CONFIG_ERROR" ? (view.problems[0]?.field === "constraint" ? "constraint" : "grid") : "other";
            dispatchForm({ type: "refused", message: view.message, field });
          }
        },
      );
    }, PREVIEW_DELAY_MS);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [api, draft, local.studioOpen]);

  const begin = (request: OptimizeRequest) => {
    const controller = new AbortController();
    starting.current = controller;
    dispatchForm({ type: "starting" });
    place?.on.onClear();
    api.start(request, controller.signal, place ? { on: place.args, onNotice: place.placed } : undefined).then(
      (started) => {
        if (controller.signal.aborted) {
          return;
        }
        dispatchForm({ type: "started" });
        dispatch({ type: "started", id: started.id });
        reload();
      },
      (error: unknown) => {
        if (!controller.signal.aborted) {
          dispatchForm({ type: "startFailed", message: toErrorView(error).message });
        }
      },
    );
  };

  // Start again and Change settings read the settings of the optimization first: `runs show`.
  const reread = (id: string, open: boolean, then: (request: OptimizeRequest) => void) => {
    dispatch({ type: "reread", id });
    api.show(id).then(
      (view) => {
        dispatch({ type: "rereadDone", open });
        then(requestOfView(view));
      },
      (error: unknown) => dispatch({ type: "rereadFailed", message: toErrorView(error).message }),
    );
  };

  const on = {
    onField: (field: DraftField, value: string) => dispatchForm({ type: "field", field, value }),
    onParam: (param: string, field: ParamField, value: string) => dispatchForm({ type: "param", name: param, field, value }),
    onMode: (param: string, mode: GridMode) => dispatchForm({ type: "mode", name: param, mode }),
    onToggleStudio: () => dispatch({ type: "toggleStudio" }),
    onStart: () => {
      const request = requestOf(model.draft);
      if (request === null || !startState(model).enabled || place?.view.blocked) {
        return;
      }
      const over = needsCapAnswer(model);
      if (over !== null) {
        dispatch({ type: "askCap", trials: over });
        return;
      }
      begin(request);
    },
    onRunCapped: () => {
      const request = requestOf(model.draft);
      dispatch({ type: "closeCap" });
      if (request !== null) {
        begin(request);
      }
    },
    onCloseCap: () => dispatch({ type: "closeCap" }),
    onStartAgain: (id: string) => reread(id, false, begin),
    onChangeSettings: (id: string) => reread(id, true, (request) => dispatchForm({ type: "load", draft: draftFromRequest(request, loaded.options) })),
  };

  // The list above shows how it ended, and "Running on" becomes "Ran on".
  const ended = () => {
    dispatch({ type: "ended" });
    reload();
  };
  const run = local.currentId ? (
    <OptimizeRun key={local.currentId} api={api} id={local.currentId} now={now} onNavigate={onNavigate} embedded onChangeSettings={() => dispatch({ type: "openStudio" })} onEnded={ended} />
  ) : null;

  return (
    <OptimizeTabView
      name={name}
      state={{ status: "full", data: loaded, error: null, stale: false, slow: false, fetched_at: null }}
      model={model}
      local={local}
      on={on}
      run={run}
      placement={place}
      onRetry={() => undefined}
      onOpen={onNavigate}
    />
  );
}
