import { useEffect, useMemo, useReducer, useRef, useState } from "react";
import type { SetupAnswer } from "../../../api/alphas";
import { useResource } from "../../shared/resource";
import { usePlacement, type PlacementWiring } from "../../workers/placement/usePlacement";
import { runIdsOf, type SetupRunHandle } from "../client";
import type { SetupApi, SetupOpened } from "./setupClient";
import { askOf, cellOf, cellsOf, initialModel, lookaheadAskOf, lookaheadKey, reducer, type Action, type RunMode } from "./setupModel";
import { SetupView } from "./SetupView";

// The Setup tab as a container: reads what the code declares, keeps what the person changes, asks `alphas setup` again a
// moment after each change (the checks and the size of the run are the engine's answer), asks first above the cap, then
// asks the look-ahead check (`--lookahead`), and runs the matrix, cell by cell, where "Run on" says (`--on`): the job's
// page opens from the line under the buttons. A setup the look-ahead check passed is not asked again while the setup and
// the code stay as they are; one it refused keeps Run off until one of them changes. The looks are in SetupView.

/** How long the tab waits after the last change before it asks the engine. */
export const CHECK_DELAY_MS = 400;
/** How often a setup the look-ahead check refused is read again, to see that the code was changed. */
export const CODE_CHECK_MS = 5000;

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
  const handle = useRef<Pick<SetupRunHandle, "cancel"> | null>(null);
  /** Stop was pressed, or the tab closed, while the look-ahead check ran: the run it was for does not start. */
  const stopped = useRef(false);
  const first = useRef(true);
  const { spec } = opened.answer;
  const { draft } = model;
  const datasets = draft.dataset ?? spec.datasets.map((dataset) => dataset.name).join(",");
  const ask = useMemo(() => ({ kind: "backtest" as const, datasets: datasets === "" ? [] : datasets.split(","), source: null }), [datasets]);
  const place = usePlacement(placement, ask);
  const code = answer.spec.source_hash;
  const key = lookaheadKey(spec, draft, code);
  const looked = model.lookahead[key] ?? null;
  const stop = () => {
    stopped.current = true;
    handle.current?.cancel();
  };
  useEffect(
    () => () => {
      stopped.current = true;
      handle.current?.cancel();
    },
    [],
  );
  const shownKey = useRef(key);
  useEffect(() => {
    shownKey.current = key;
  }, [key]);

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

  // A look-ahead refusal goes when the code changes, and nobody tells this tab that it did.
  const refused = looked?.status === "refused";
  useEffect(() => {
    if (!refused) {
      return undefined;
    }
    const controller = new AbortController();
    const timer = setInterval(() => {
      api.check(name, askOf(spec, draft, "grid"), controller.signal).then(
        (next) => {
          if (!controller.signal.aborted && next.spec.source_hash !== code) {
            setAnswer(next);
          }
        },
        () => undefined, // the refusal stands, and the next read asks again
      );
    }, CODE_CHECK_MS);
    return () => {
      clearInterval(timer);
      controller.abort();
    };
  }, [refused, api, name, spec, draft, code]);

  /** The look-ahead check, then the run; a setup that passed it before goes straight to the run. */
  const start = (mode: RunMode, confirm: boolean) => {
    if (looked?.status === "passed") {
      launch(mode, confirm);
      return;
    }
    stopped.current = false;
    dispatch({ type: "checking", mode });
    place?.on.onClear();
    api
      .lookahead(name, lookaheadAskOf(spec, draft))
      .then(
        (started) => {
          handle.current = started;
          if (stopped.current) {
            started.cancel();
          }
          return started.done;
        },
        (error: unknown) => ({ ok: false as const, message: error instanceof Error ? error.message : "Cannot reach the PC." }),
      )
      .then((end) => {
        handle.current = null;
        if (stopped.current) {
          dispatch({ type: "failed", message: "The look-ahead check was stopped." });
          return;
        }
        if (!end.ok || !end.answer.lookahead) {
          dispatch({ type: "failed", message: end.ok ? "The look-ahead check gave no answer." : end.message });
          return;
        }
        const found = end.answer.lookahead;
        const now = end.answer.spec.source_hash;
        const asked = lookaheadKey(spec, draft, now);
        if (now !== code) {
          setAnswer((last) => ({ ...last, spec: end.answer.spec }));
        }
        dispatch({ type: "checked", key: asked, found });
        if (found.status !== "refused") {
          launch(mode, confirm);
        } else if (shownKey.current !== key) {
          // The setup was changed while it was checked: Checks speaks of the new one, so the bar says it.
          dispatch({ type: "failed", message: found.text });
        }
      });
  };

  const launch = (mode: RunMode, confirm: boolean) => {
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
    onStop: stop,
  };

  return (
    <SetupView
      name={name}
      state={{ status: "full", data: opened, error: null, stale: false, slow: false, fetched_at: null }}
      opened={opened}
      answer={answer}
      checking={checking}
      checkError={checkError}
      lookahead={looked}
      model={model}
      on={on}
      onRetry={() => undefined}
      onOpen={onNavigate}
      placement={place}
    />
  );
}
