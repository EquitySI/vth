import { useEffect, useMemo, useReducer, useRef, useState } from "react";
import type { SetupAnswer } from "../../../api/alphas";
import { useResource } from "../../shared/resource";
import { usePlacement, type PlacementWiring } from "../../workers/placement/usePlacement";
import { runIdsOf, type SetupRunHandle } from "../client";
import type { SetupApi, SetupOpened } from "./setupClient";
import { askOf, cellOf, cellsOf, initialModel, reducer, type Action, type RunMode } from "./setupModel";
import { SetupView } from "./SetupView";

// The Setup tab as a container: reads what the code declares, keeps what the person changes, asks `alphas setup` again a
// moment after each change (the checks and the size of the run are the engine's answer), asks first above the cap, and
// runs the matrix, cell by cell, where "Run on" says (`--on`): the job's page opens from the line under the buttons. The
// looks are in SetupView.

/** How long the tab waits after the last change before it asks the engine. */
export const CHECK_DELAY_MS = 400;

export interface SetupTabProps {
  api: SetupApi;
  name: string;
  now: () => string;
  /** Go to an address of this app. */
  onNavigate: (address: string) => void;
  /** The runs a finished run stored, for the page to mark. */
  onStored?: (ids: readonly string[]) => void;
  /** "Run on": the workers of the main. Left out: no control, the run stays on this computer. */
  placement?: PlacementWiring | undefined;
}

export function SetupTab({ api, name, now, onNavigate, onStored, placement }: SetupTabProps) {
  const resource = useResource<SetupOpened>((signal) => api.open(name, signal), { now });
  const opened = resource.state.data;
  if (opened) {
    return <Ready key={opened.answer.spec.source_hash} api={api} name={name} opened={opened} onNavigate={onNavigate} onStored={onStored} placement={placement} />;
  }
  return <SetupView name={name} state={resource.state} opened={null} answer={null} checking={false} checkError={null} model={null} on={null} onRetry={resource.retry} onOpen={onNavigate} />;
}

interface ReadyProps {
  api: SetupApi;
  name: string;
  opened: SetupOpened;
  onNavigate: (address: string) => void;
  onStored: ((ids: readonly string[]) => void) | undefined;
  placement: PlacementWiring | undefined;
}

function Ready({ api, name, opened, onNavigate, onStored, placement }: ReadyProps) {
  const [model, dispatch] = useReducer(reducer, opened.answer, initialModel);
  const [answer, setAnswer] = useState<SetupAnswer>(opened.answer);
  const [checking, setChecking] = useState(false);
  const [checkError, setCheckError] = useState<string | null>(null);
  const handle = useRef<SetupRunHandle | null>(null);
  const first = useRef(true);
  const { spec } = opened.answer;
  const { draft } = model;
  const datasets = draft.dataset ?? spec.datasets.map((dataset) => dataset.name).join(",");
  const ask = useMemo(() => ({ kind: "backtest" as const, datasets: datasets === "" ? [] : datasets.split(","), source: null }), [datasets]);
  const place = usePlacement(placement, ask);
  useEffect(() => () => handle.current?.cancel(), []);

  // A change is asked again a moment later: the engine answers the checks and the plan for the setup as it is now.
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return undefined;
    }
    const controller = new AbortController();
    const timer = setTimeout(() => {
      setChecking(true);
      api.check(name, askOf(spec, draft, "grid"), controller.signal).then(
        (next) => {
          if (!controller.signal.aborted) {
            setAnswer(next);
            setCheckError(null);
            setChecking(false);
          }
        },
        (error: unknown) => {
          if (!controller.signal.aborted) {
            setCheckError(error instanceof Error ? error.message : "The setup could not be checked.");
            setChecking(false);
          }
        },
      );
    }, CHECK_DELAY_MS);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [api, name, spec, draft]);

  const start = (mode: RunMode, confirm: boolean) => {
    dispatch({ type: "starting", mode, cells: cellsOf(spec, draft) });
    place?.on.onClear();
    api
      .run(name, { ...askOf(spec, draft, mode), ...(place ? { on: place.args } : {}) }, confirm, (event) => {
        if (event.type === "cell") {
          dispatch({ type: "cell", key: event.key, cell: cellOf(event.cell) });
        } else if (event.type === "notice") {
          place?.placed(event.message);
        }
      })
      .then(
        (started) => {
          handle.current = started;
          dispatch({ type: "started" });
          return started.done;
        },
        (error: unknown) => ({ ok: false as const, code: "NETWORK", message: error instanceof Error ? error.message : "Cannot reach the PC.", checks: [], trials: null, needsConfirm: false }),
      )
      .then((end) => {
        handle.current = null;
        if (end.ok) {
          place?.placed(end.data.dispatch);
          const runs = runIdsOf(end.data);
          dispatch({ type: "finished", runs });
          onStored?.(runs);
        } else if (end.needsConfirm && end.trials !== null) {
          dispatch({ type: "failed", message: "" });
          dispatch({ type: "ask", mode, trials: end.trials });
        } else {
          dispatch({ type: "failed", message: [end.message, ...end.checks.map((check) => check.text)].join(" ") });
        }
      });
  };

  const on = {
    act: (action: Action) => dispatch(action),
    onRun: (mode: RunMode) => {
      const plan = answer.plans[mode];
      if (mode === "grid" && plan.needs_confirm) {
        dispatch({ type: "ask", mode, trials: plan.trials });
        return;
      }
      start(mode, false);
    },
    onConfirm: () => {
      const asked = model.confirm;
      if (asked) {
        start(asked.mode, true);
      }
    },
    onStop: () => handle.current?.cancel(),
  };

  return (
    <SetupView
      name={name}
      state={{ status: "full", data: opened, error: null, stale: false, slow: false, fetched_at: null }}
      opened={opened}
      answer={answer}
      checking={checking}
      checkError={checkError}
      model={model}
      on={on}
      onRetry={() => undefined}
      onOpen={onNavigate}
      placement={place}
    />
  );
}
