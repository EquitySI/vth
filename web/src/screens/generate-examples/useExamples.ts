import { useCallback, useSyncExternalStore } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { ExamplesApi, ExamplesView } from "../../design/contract/overview";
import { toErrorView, useResource } from "../shared/resource";
import type { ExamplesActions } from "./ExamplesLayer";
import { examplesFlow, type ExamplesFlowStore } from "./flow";

// Generate examples as the container runs it: `examples status` loads the phase the screen opens in, then the person's
// choices and the streamed steps move it through examplesReducer, in a flow that outlives the screen.

export interface ExamplesFlow {
  state: ScreenState<ExamplesView>;
  actions: Omit<ExamplesActions, "onOpenGuide" | "onShowJobs" | "onOpen">;
  /** Open the question from outside (the palette, a link). */
  ask: () => void;
}

/** Starts `examples generate`. It answers when the command has begun, so a button stays busy until then; while one is on
 * its way a second call takes it. */
export function startGenerate(api: ExamplesApi, flow: ExamplesFlowStore, force: boolean, onGenerated: () => void): Promise<void> {
  if (flow.pending) {
    return flow.pending;
  }
  const pending = new Promise<void>((resolve) => {
    api
      .generate({
        force,
        onStart: () => {
          flow.dispatch({ type: "start" });
          resolve();
        },
        onStep: (step) => flow.dispatch({ type: "step", step }),
      })
      .then(
        (result) => {
          flow.dispatch({ type: "finish", result });
          onGenerated();
          resolve();
        },
        (error: unknown) => {
          flow.dispatch({ type: "fail", error: toErrorView(error) });
          resolve();
        },
      )
      .finally(() => {
        flow.pending = null;
      });
  });
  flow.pending = pending;
  return pending;
}

export function useExamples(
  api: ExamplesApi,
  options: { now: () => string; onGenerated: () => void; flow?: ExamplesFlowStore },
): ExamplesFlow {
  const flow = options.flow ?? examplesFlow;
  const status = useResource((signal) => api.status(signal), { now: options.now });
  const stored = useSyncExternalStore(flow.subscribe, flow.get, flow.get);
  const loaded = status.state.data;
  // The status says what the server holds; the flow takes over from the first action.
  const take = useCallback(() => {
    if (flow.get() === null && loaded) {
      flow.dispatch({ type: "loaded", view: loaded });
    }
  }, [flow, loaded]);
  const generate = useCallback(
    (): Promise<void> => {
      take();
      return startGenerate(api, flow, flow.get()?.phase === "partial", options.onGenerated);
    },
    [api, flow, take, options.onGenerated],
  );
  const view = stored ?? loaded;
  const actions: ExamplesFlow["actions"] = {
    onAsk: () => {
      take();
      flow.dispatch({ type: "ask" });
    },
    // A press of Generate is on its way: the question stays until the command has begun.
    onCancel: () => {
      if (!flow.pending) {
        flow.dispatch({ type: "cancel" });
      }
    },
    onConfirm: generate,
    onRunFailed: generate,
    onDismiss: () => flow.dispatch({ type: "dismiss" }),
    onRetry: () => {
      const code = view?.error?.code;
      if (view?.phase === "error" && code !== "EXAMPLES_BUSY") {
        void generate();
        return;
      }
      flow.dispatch({ type: "reset" });
      status.retry();
    },
  };
  return { state: { ...status.state, data: view }, actions, ask: actions.onAsk };
}
