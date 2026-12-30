import { useEffect, useMemo, useReducer, useState } from "react";
import type { JobAsk, PlacementApi } from "../../../design/contract/workers";
import { toErrorView } from "../../shared/resource";
import { dispatchedOf, initialPlacement, placementReducer, viewOf, type PlacementModel, type PlacementView } from "./model";
import { onWords, type Asked } from "./placement";

// "Run on" on a form, as a container: asks the main where the job the form would start may run (`jobs places`) and keeps the pick.
// The form adds `args` to its command (`--on auto | main | ID`): the main places the job by the same rules, sends a
// dataset the worker lacks, and answers where it went (`dispatch`), which `placed` turns into the line under the form.

export interface PlacementWiring {
  api: Pick<PlacementApi, "options">;
  /** What "Run on" starts with. */
  initialAsked?: Asked | undefined;
  /** The job's id is opened at /jobs/<id>. */
  onOpenJob: (id: string) => void;
  copy: (text: string) => void;
}

export interface PlacementHandlers {
  onPick: (asked: string) => void;
  onChoose: (target: string) => void;
  onChooseAnother: () => void;
  onCopy: (text: string) => void;
  onOpenJob: (id: string) => void;
  onClear: () => void;
}

export interface PlacementHook {
  model: PlacementModel;
  view: PlacementView;
  on: PlacementHandlers;
  /** The `--on` words of the form's command; none while the job runs here as before. */
  args: string[];
  /** A notice line or the `dispatch` block of the command's answer: where the job went. */
  placed: (value: unknown) => void;
}

/** Null when the form has no placement wired (a test of the form alone). With no `ask` the form names no job yet:
 * nothing is read. */
export function usePlacement(wiring: PlacementWiring | undefined, ask: JobAsk | null): PlacementHook | null {
  const api = wiring?.api ?? null;
  const [model, dispatch] = useReducer(placementReducer, wiring?.initialAsked, initialPlacement);
  const key = ask === null ? "" : JSON.stringify([ask.kind, ask.alpha, ask.dataset]);
  // The ask is held until what it asks changes: a form makes a new object every render.
  const [held, setHeld] = useState({ key, ask });
  if (held.key !== key) {
    setHeld({ key, ask });
  }
  const current = held.ask;

  useEffect(() => {
    if (!api || current === null) {
      return undefined;
    }
    const controller = new AbortController();
    api.options(current, controller.signal).then(
      (options) => {
        if (!controller.signal.aborted) {
          dispatch({ type: "loaded", options });
        }
      },
      (error: unknown) => {
        if (!controller.signal.aborted) {
          dispatch({ type: "failed", message: toErrorView(error).message });
        }
      },
    );
    return () => controller.abort();
  }, [api, current]);

  const view = useMemo(() => viewOf(model), [model]);
  const args = useMemo(() => onWords(view.decision, model.asked, model.choice), [view, model.asked, model.choice]);

  const on = useMemo<PlacementHandlers>(
    () => ({
      onPick: (value) => dispatch({ type: "pick", asked: value }),
      onChoose: (target) => dispatch({ type: "choose", target }),
      onChooseAnother: () => dispatch({ type: "pick", asked: "auto" }),
      onCopy: (text) => {
        wiring?.copy(text);
        dispatch({ type: "copied", text });
      },
      onOpenJob: (id) => wiring?.onOpenJob(id),
      onClear: () => dispatch({ type: "clear" }),
    }),
    [wiring],
  );

  const placed = useMemo(
    () => (value: unknown) => {
      const dispatched = dispatchedOf(value);
      if (dispatched) {
        dispatch({ type: "placed", dispatched });
      }
    },
    [],
  );

  return wiring ? { model, view, on, args, placed } : null;
}
