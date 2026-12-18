import { useEffect, useMemo, useReducer, useRef } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { OptimizeApi, OptimizeOptions, OptimizeRequest } from "../../design/contract/optimize";
import { useResource, toErrorView } from "../shared/resource";
import { PlacedLine, PlacementBlock } from "../workers/placement/PlacementBlock";
import { usePlacement, type PlacementWiring } from "../workers/placement/usePlacement";
import { OptimizeFormView } from "./OptimizeFormView";
import { draftFromRequest, formReducer, initialDraft, initialModel, requestOf, requestOfView, startState, type FormModel } from "./form";

// S-11 at /optimize as a container: loads the choices of the form (and the settings of an earlier
// optimization when it is opened from one), keeps what the person typed, asks the server how many
// combinations the grid makes after each change, and starts the optimization. All the looks are in
// OptimizeFormView.

/** How long the form waits after the last change before it asks the server to count. */
export const PREVIEW_DELAY_MS = 400;

export interface OptimizeProps {
  api: OptimizeApi;
  /** The time of the data, from the mock clock. */
  now: () => string;
  /** An optimization whose settings fill the form: Start again, Change settings. */
  from: string | null;
  /** An alpha the form opens with. */
  alpha?: string | null | undefined;
  /** Settings the form opens with, when `from` names none: a grid someone shared or a preset. */
  settings?: OptimizeRequest | null | undefined;
  /** Go to an address of the app. */
  onNavigate: (address: string) => void;
  /** "Run on": where the optimization runs (DIST-06); none draws no control and runs it here. */
  placement?: PlacementWiring | undefined;
}

interface Loaded {
  options: OptimizeOptions;
  /** The settings of the optimization `from` names; none when it was not asked for or did not load. */
  prefill: OptimizeRequest | null;
}

const NO_OPTIONS: OptimizeOptions = { alphas: [], profiles: [], objectives: [] };
const BLANK: FormModel = initialModel(initialDraft(NO_OPTIONS));

export function Optimize({ api, now, from, alpha, settings, onNavigate, placement }: OptimizeProps) {
  const resource = useResource<Loaded>(
    async (signal) => {
      const options = await api.options(signal);
      const earlier = from === null ? null : await api.show(from, signal).then((view) => requestOfView(view), () => null);
      return { options, prefill: earlier };
    },
    { now, isEmpty: (data) => data.options.alphas.length === 0 },
  );
  const { state, retry } = resource;
  const options: ScreenState<OptimizeOptions> = { ...state, data: state.data?.options ?? null };
  if (state.data && state.data.options.alphas.length > 0) {
    return (
      <Ready api={api} loaded={state.data} from={from} alpha={alpha ?? null} settings={settings ?? null} state={options} onNavigate={onNavigate} onRetry={retry} placement={placement} />
    );
  }
  return (
    <OptimizeFormView
      options={options}
      model={BLANK}
      from={null}
      onAlpha={noop}
      onField={noop}
      onParam={noop}
      onMode={noop}
      onStart={noop}
      onRetry={retry}
      onOpen={onNavigate}
    />
  );
}

function noop(): void {
  return undefined;
}

interface ReadyProps {
  api: OptimizeApi;
  loaded: Loaded;
  from: string | null;
  alpha: string | null;
  settings: OptimizeRequest | null;
  state: ScreenState<OptimizeOptions>;
  onNavigate: (address: string) => void;
  onRetry: () => void;
  placement?: PlacementWiring | undefined;
}

function Ready({ api, loaded, from, alpha, settings, state, onNavigate, onRetry, placement }: ReadyProps) {
  const { options, prefill } = loaded;
  const [model, dispatch] = useReducer(formReducer, undefined, () => {
    const filled = prefill ?? settings;
    return initialModel(filled ? draftFromRequest(filled, options) : initialDraft(options, alpha ?? undefined));
  });
  const starting = useRef<AbortController | null>(null);
  useEffect(() => () => starting.current?.abort(), []);
  const dataset = options.alphas.find((one) => one.name === model.draft.alpha)?.data.datasets[0];
  const ask = useMemo(() => ({ kind: "optimize" as const, datasets: dataset ? [dataset] : [], source: null }), [dataset]);
  const place = usePlacement(placement, ask);

  // After a change the server counts the combinations the grid and the constraint leave, or refuses them.
  const { draft } = model;
  useEffect(() => {
    const request = requestOf(draft);
    if (request === null) {
      return undefined;
    }
    const controller = new AbortController();
    const timer = setTimeout(() => {
      dispatch({ type: "checking" });
      api.preview(request, controller.signal).then(
        (preview) => {
          if (!controller.signal.aborted) {
            dispatch({ type: "previewed", combinations: preview.combinations });
          }
        },
        (error: unknown) => {
          if (controller.signal.aborted) {
            return;
          }
          const view = toErrorView(error);
          const field = view.code === "CONFIG_ERROR" ? (view.problems[0]?.field === "constraint" ? "constraint" : "grid") : "other";
          dispatch({ type: "refused", message: view.message, field });
        },
      );
    }, PREVIEW_DELAY_MS);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [api, draft]);

  const onStart = () => {
    const request = requestOf(model.draft);
    if (request === null || !startState(model).enabled) {
      return;
    }
    const controller = new AbortController();
    starting.current = controller;
    dispatch({ type: "starting" });
    api.start(request, controller.signal, place ? { on: place.args, onNotice: place.placed } : undefined).then(
      (started) => onNavigate(`/research/optimize/${started.id}`),
      (error: unknown) => {
        if (!controller.signal.aborted) {
          dispatch({ type: "startFailed", message: toErrorView(error).message });
        }
      },
    );
  };

  return (
    <OptimizeFormView
      options={state}
      model={model}
      from={prefill ? from : null}
      onAlpha={(name) => {
        const next = options.alphas.find((candidate) => candidate.name === name);
        if (next) {
          dispatch({ type: "alpha", alpha: next });
        }
      }}
      onField={(field, value) => dispatch({ type: "field", field, value })}
      onParam={(name, field, value) => dispatch({ type: "param", name, field, value })}
      onMode={(name, mode) => dispatch({ type: "mode", name, mode })}
      onStart={onStart}
      onRetry={onRetry}
      onOpen={onNavigate}
      placement={
        place ? (
          <>
            <PlacementBlock model={place.model} view={place.view} on={place.on} />
            <PlacedLine model={place.model} on={place.on} />
          </>
        ) : undefined
      }
    />
  );
}
