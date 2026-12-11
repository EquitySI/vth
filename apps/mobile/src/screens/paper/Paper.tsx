import { useMemo, useReducer, useRef, useState } from "react";
import type { LiveApi } from "../../api/live";
import type { ControlState, PaperControl, PaperView, PendingControl } from "../../design/contract/paper";
import { useActive } from "../overview/useActive";
import { nowIso, unpaired, useRefreshOnReturn } from "../runs/useResearch";
import { toErrorView, useResource } from "../shared/resource";
import { diffFresh, NO_FRESH, type Fresh } from "./format";
import { PaperSessionView } from "./PaperSessionView";
import { APP_ROWS_PAGE, initialPaperUi, paperReducer, queryOf, type PaperTab } from "./screen";

// The container of S-17 on the app: loads the status, reads it again every 3 s while the tab is in front and the app
// is active (Spec 16 section 18.17), and sends a control once the person has confirmed it. A control the PC took stays
// "pending" until the status shows its effect.

export const PAPER_POLL_MS = 3000;

export interface PaperProps {
  /** Null while no PC is paired. */
  api: LiveApi | null;
}

/** The state a control waits for: `paper pause` is done when the status says paused. */
const EFFECT: Record<PendingControl, ControlState> = { pause: "paused", resume: "running", stop: "stopped", stop_flatten: "stopped" };

export function Paper({ api }: PaperProps) {
  const active = useActive();
  const [ui, dispatch] = useReducer(paperReducer, undefined, () => initialPaperUi(APP_ROWS_PAGE));
  const resource = useResource((signal) => (api ? api.paperView(queryOf(ui), signal) : unpaired()), {
    now: nowIso,
    isEmpty: (view: PaperView) => view.status.session === null,
    ...(active ? { refreshMs: PAPER_POLL_MS } : {}),
  });
  useRefreshOnReturn(active, resource.refresh);

  const [seen, setSeen] = useState<{ view: PaperView | null; fresh: Fresh }>({ view: null, fresh: NO_FRESH });
  const data = resource.state.data;
  if (data !== null && data !== seen.view && !resource.state.stale) {
    setSeen({ view: data, fresh: diffFresh(seen.view, data) });
  }

  // The control the PC took: it is pending until the status shows its effect, then it is forgotten.
  const [taken, setTaken] = useState<PendingControl | null>(null);
  if (taken !== null && data !== null && !resource.state.stale && data.status.control_state === EFFECT[taken]) {
    setTaken(null);
  }
  const state = useMemo(
    () => (data === null || taken === null ? resource.state : { ...resource.state, data: { ...data, pending_control: taken } }),
    [resource.state, data, taken],
  );

  const openTab = (tab: PaperTab) => {
    dispatch({ type: "tab", tab });
    resource.refresh();
  };

  // Two presses can come before the first has drawn its busy button: the ref makes the second send nothing.
  const sending = useRef(false);
  const send = () => {
    const control: PaperControl | null = ui.confirming;
    if (!control || !api || sending.current) {
      return;
    }
    sending.current = true;
    dispatch({ type: "send" });
    api.paperControl(control, queryOf(ui)).then(
      (view) => {
        sending.current = false;
        resource.patch(() => view);
        setTaken(view.status.control_state === EFFECT[control] ? null : control);
        dispatch({ type: "sent" });
      },
      (error: unknown) => {
        sending.current = false;
        dispatch({ type: "failed", error: toErrorView(error) });
      },
    );
  };

  return (
    <PaperSessionView
      state={state}
      ui={ui}
      fresh={seen.fresh}
      onRetry={resource.retry}
      onTab={openTab}
      onMoreRows={() => {
        dispatch({ type: "moreRows" });
        resource.refresh();
      }}
      onMoreEvents={() => dispatch({ type: "moreEvents" })}
      onAsk={(control) => dispatch({ type: "ask", control })}
      onCancel={() => dispatch({ type: "cancel" })}
      onConfirm={send}
    />
  );
}
