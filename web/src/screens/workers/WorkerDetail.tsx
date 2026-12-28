import { useTicker } from "../devices/useTicker";
import { NowProvider } from "../shared/clock";
import { useReducer, useState } from "react";
import { MAIN_TARGET, type WorkersApi } from "../../design/contract/workers";
import { toErrorView, useResource } from "../shared/resource";
import { askReducer } from "./ask";
import { useMainLink } from "./mainLink";
import { jobsKey, type WorkerDetailData } from "./detail";
import { WorkerDetailView } from "./WorkerDetailView";

// The page of one worker as a container: reads `nodes list`, `nodes ready <id>` and `jobs list --worker <id>`
// together, runs Check now, Rename and Revoke. All the looks are in WorkerDetailView.

export interface WorkerDetailProps {
  api: WorkersApi;
  id: string;
  now: () => string;
  refreshMs?: number | undefined;
  copy: (text: string) => void;
  onOpenJob: (id: string) => void;
  onOpenSchedule: (bot: string, id: string) => void;
  onAdd: () => void;
  onWorkers: () => void;
}

export async function loadDetail(api: WorkersApi, id: string, signal?: AbortSignal): Promise<WorkerDetailData> {
  const list = await api.list(signal);
  const main = id === list.main.id || id === list.main.name;
  const worker = main ? null : (list.workers.find((one) => one.id === id || one.name === id) ?? null);
  if (!main && !worker) {
    // `status` answers the server's own words for an id it does not know.
    await api.status(id, signal);
  }
  const key = worker ? worker.id : jobsKey(id, list);
  const [ready, jobs, schedules] = await Promise.all([
    worker ? api.ready(worker.id, signal) : Promise.resolve(null),
    api.jobs(key, signal),
    // The section says when it could not be read; the rest of the page still shows.
    api.schedules(worker ? worker.id : MAIN_TARGET, signal).catch(() => null),
  ]);
  return { list, worker: worker ? (list.workers.find((one) => one.id === worker.id) ?? worker) : null, ready, jobs, schedules };
}

export function WorkerDetail({ api, id, now, refreshMs, copy, onOpenJob, onOpenSchedule, onAdd, onWorkers }: WorkerDetailProps) {
  const clock = useTicker(now);
  const resource = useResource<WorkerDetailData>((signal) => loadDetail(api, id, signal), { now, ...(refreshMs ? { refreshMs } : {}) });
  const [ask, dispatch] = useReducer(askReducer, null);
  const link = useMainLink(resource, resource.state.data?.list.main.name ?? "the main", now);
  const [copied, setCopied] = useState<string | null>(null);
  const worker = resource.state.data?.worker ?? null;

  const confirm = () => {
    if (!ask) {
      return undefined;
    }
    const call = ask.kind === "rename" ? api.rename(ask.id, ask.name.trim()) : api.revoke(ask.id);
    return call.then(
      () => {
        dispatch({ type: "close" });
        resource.retry();
      },
      (error: unknown) => dispatch({ type: "refused", problem: toErrorView(error).message }),
    );
  };

  return (
    <NowProvider now={clock}>
    <WorkerDetailView
      state={resource.state}
      link={link}
      ask={ask}
      copied={copied}
      onCopy={(text) => {
        copy(text);
        setCopied(text);
      }}
      onCheck={() => (worker ? api.ready(worker.id).then(() => resource.retry(), () => resource.retry()) : undefined)}
      onRename={() => (worker ? dispatch({ type: "rename", worker }) : undefined)}
      onRevoke={() => (worker ? dispatch({ type: "revoke", worker }) : undefined)}
      onAskName={(text) => dispatch({ type: "name", text })}
      onAskTyped={(text) => dispatch({ type: "typed", text })}
      onAskConfirm={confirm}
      onAskClose={() => dispatch({ type: "close" })}
      onOpenJob={onOpenJob}
      onOpenSchedule={onOpenSchedule}
      onAdd={onAdd}
      onWorkers={onWorkers}
      onRetry={resource.retry}
    />
    </NowProvider>
  );
}
