import { useEffect, useReducer, useRef } from "react";
import { alphaSetup, type SetupParamRow } from "../../../api/alphas";
import { apiError } from "../../../design/contract/common";
import type { GridMode, OptimizeApi, OptimizeOptions, OptimizeRequest } from "../../../design/contract/optimize";
import { formReducer, initialModel, requestOf, startState, type DraftField, type ParamField } from "../../optimize/form";
import type { OptimizeListApi } from "../../optimize/types";
import { guard } from "../../runs/client";
import { toErrorView, useResource } from "../../shared/resource";
import { draftFromSpec, needsCapAnswer, tabReducer } from "./optimizeModel";
import { OptimizeTabView, type OptimizeLoaded } from "./OptimizeTabView";

// The Optimize tab of one alpha as a container: its optimizations (newest first), and Run optimize, which opens the form
// filled from the alpha's declaration (`alphas setup`): the grid the code declares, by its step. The form asks the engine
// how many trials the grid makes after each change, asks first above the cap, then starts the optimization and opens it.

/** How long the form waits after the last change before it asks the engine to count. */
export const PREVIEW_DELAY_MS = 400;
/** How many optimizations the tab lists; the Optimize list has the rest. */
export const PAST_RUNS = 5;

export interface OptimizeTabProps {
  api: OptimizeApi;
  list: OptimizeListApi;
  name: string;
  now: () => string;
  onNavigate: (address: string) => void;
}

async function loadTab(api: OptimizeApi, list: OptimizeListApi, name: string, signal: AbortSignal): Promise<OptimizeLoaded> {
  const [options, page, setup] = await Promise.all([
    api.options(signal),
    list.list({ alpha: name, query: null, sort: { key: "started", asc: false }, page: 1, page_size: PAST_RUNS }, signal),
    guard(() => alphaSetup(name, { mode: "grid" }), "alphas setup"),
  ]);
  const alpha = options.alphas.find((candidate) => candidate.name === name);
  if (!alpha) {
    throw apiError("NOT_FOUND", `alpha ${name} is not in the library`, { command: "alphas library" });
  }
  return { alpha, options, params: setup.spec.params, profile: setup.setup.profiles[0] ?? null, past: page.items, pastTotal: page.total };
}

export function OptimizeTab({ api, list, name, now, onNavigate }: OptimizeTabProps) {
  const resource = useResource<OptimizeLoaded>((signal) => loadTab(api, list, name, signal), { now });
  const loaded = resource.state.data;
  if (loaded) {
    return <Ready api={api} name={name} loaded={loaded} onNavigate={onNavigate} />;
  }
  return <OptimizeTabView name={name} state={resource.state} model={null} local={{ studioOpen: false, capAsk: null }} on={null} onRetry={resource.retry} onOpen={onNavigate} />;
}

interface ReadyProps {
  api: OptimizeApi;
  name: string;
  loaded: OptimizeLoaded;
  onNavigate: (address: string) => void;
}

function initialForm(options: OptimizeOptions, name: string, params: readonly SetupParamRow[], profile: string | null) {
  return initialModel(draftFromSpec(options, name, params, profile));
}

function Ready({ api, name, loaded, onNavigate }: ReadyProps) {
  const [model, dispatchForm] = useReducer(formReducer, undefined, () => initialForm(loaded.options, name, loaded.params, loaded.profile));
  const [local, dispatch] = useReducer(tabReducer, undefined, () => ({ studioOpen: loaded.past.length === 0, capAsk: null }));
  const starting = useRef<AbortController | null>(null);
  useEffect(() => () => starting.current?.abort(), []);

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
    api.start(request, controller.signal).then(
      (started) => onNavigate(`/research/optimize/${encodeURIComponent(started.id)}`),
      (error: unknown) => {
        if (!controller.signal.aborted) {
          dispatchForm({ type: "startFailed", message: toErrorView(error).message });
        }
      },
    );
  };

  const on = {
    onField: (field: DraftField, value: string) => dispatchForm({ type: "field", field, value }),
    onParam: (param: string, field: ParamField, value: string) => dispatchForm({ type: "param", name: param, field, value }),
    onMode: (param: string, mode: GridMode) => dispatchForm({ type: "mode", name: param, mode }),
    onToggleStudio: () => dispatch({ type: "toggleStudio" }),
    onStart: () => {
      const request = requestOf(model.draft);
      if (request === null || !startState(model).enabled) {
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
  };

  return (
    <OptimizeTabView
      name={name}
      state={{ status: "full", data: loaded, error: null, stale: false, slow: false, fetched_at: null }}
      model={model}
      local={local}
      on={on}
      onRetry={() => undefined}
      onOpen={onNavigate}
    />
  );
}
