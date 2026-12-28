import { useEffect, useReducer, useRef, type ReactNode } from "react";
import type { ScheduleDetail as ScheduleDetailData, SchedulesApi } from "../../design/contract/schedules";
import { toErrorView, useResource } from "../shared/resource";
import { detailReducer, initialDetailUi } from "./detail";
import { ON_MAIN } from "./node";
import { ScheduleDetailView } from "./ScheduleDetailView";
import { useScheduleNodes, type NodesRead } from "./useNodes";

// The container of one schedule: loads it and its runs, runs the actions (Pause, Resume, Run now with Stop, Delete)
// and tells the list what changed. Run now keeps the page open until the run ends (Spec 32 section 12.4).

export interface ScheduleDetailProps {
  api: SchedulesApi;
  /** Reads the main and its workers. */
  nodes: NodesRead;
  now: () => string;
  bot: string;
  id: string;
  /** The Edit form, when it is open. */
  form?: ReactNode | undefined;
  /** The PC asks for nothing before Run now; the app asks "Run it now?". */
  confirmRun: boolean;
  /** Counts the runs the page saw start or end, so the runs reload. */
  refreshToken?: number | undefined;
  onBack?: (() => void) | undefined;
  onChanged: (detail: ScheduleDetailData) => void;
  onDeleted: () => void;
  onEdit: (detail: ScheduleDetailData) => void;
  onOpenSession: (sessionId: string) => void;
  onOpenNode: (id: string) => void;
  onOpenJob: (id: string) => void;
}

export function ScheduleDetail({ api, nodes, now, bot, id, form, confirmRun, refreshToken = 0, onBack, onChanged, onDeleted, onEdit, onOpenSession, onOpenNode, onOpenJob }: ScheduleDetailProps) {
  const detail = useResource((signal) => api.show(bot, id, signal), { now });
  const runs = useResource((signal) => api.runs(bot, id, signal), { now });
  const [ui, dispatch] = useReducer(detailReducer, initialDetailUi);
  const run = useRef<AbortController | null>(null);
  const { refresh } = runs;
  // The worker it names is asked whether it takes commands now; a command of the main reads only the names.
  const shown = detail.state.data;
  const known = useScheduleNodes(nodes, shown?.kind !== "command" ? null : shown.on === ON_MAIN ? "none" : shown.on, detail.state.fetched_at);

  useEffect(() => {
    if (refreshToken > 0) {
      refresh();
    }
  }, [refreshToken, refresh]);
  useEffect(() => () => run.current?.abort(), []);

  const change = (request: Promise<ScheduleDetailData>) => {
    dispatch({ type: "busy" });
    request.then(
      (next) => {
        detail.patch(() => next);
        onChanged(next);
        dispatch({ type: "done" });
      },
      (error: unknown) => dispatch({ type: "refused", message: toErrorView(error).message }),
    );
  };

  const start = () => {
    const controller = new AbortController();
    run.current = controller;
    dispatch({ type: "start" });
    api.run(bot, id, controller.signal).then(
      () => {
        dispatch({ type: "finished" });
        detail.refresh();
        runs.refresh();
        api.show(bot, id).then(onChanged, () => undefined);
      },
      (error: unknown) => (controller.signal.aborted ? dispatch({ type: "finished" }) : dispatch({ type: "refused", message: toErrorView(error).message })),
    );
  };

  return (
    <ScheduleDetailView
      detail={detail.state}
      runs={runs.state}
      ui={ui}
      form={form}
      onBack={onBack}
      onRange={(range) => dispatch({ type: "range", range })}
      onMore={() => dispatch({ type: "more" })}
      onRetry={() => {
        if (detail.state.data === null) {
          detail.retry();
        }
        if (runs.state.data === null) {
          runs.retry();
        }
      }}
      onPause={() => change(api.pause(bot, id))}
      onResume={() => change(api.resume(bot, id))}
      onRun={() => (confirmRun ? dispatch({ type: "ask", confirm: "run" }) : start())}
      onStop={() => run.current?.abort()}
      onEdit={() => detail.state.data && onEdit(detail.state.data)}
      onAskDelete={() => dispatch({ type: "ask", confirm: "delete" })}
      onConfirm={() => {
        if (ui.confirm === "run") {
          start();
          return;
        }
        dispatch({ type: "busy" });
        api.remove(bot, id).then(onDeleted, (error: unknown) => dispatch({ type: "refused", message: toErrorView(error).message }));
      }}
      onCancel={() => dispatch({ type: "cancel" })}
      onDismiss={() => dispatch({ type: "dismiss" })}
      onOpenSession={onOpenSession}
      nodes={known}
      onOpenNode={onOpenNode}
      onOpenJob={onOpenJob}
      onLog={api.log}
    />
  );
}
