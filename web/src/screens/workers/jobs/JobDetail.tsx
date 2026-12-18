import { useEffect, useState } from "react";
import type { JobDetail as JobDetailData, JobsPagesApi, RetryTarget } from "../../../design/contract/workers";
import { toErrorView, useResource } from "../../shared/resource";
import { JobDetailView, NO_JOB_LOCAL, type JobLocal } from "./JobDetailView";
import { canRetry } from "./machine";

// The page of one job as a container: reads `jobs show`, the workers a retry may go to, and sends Cancel, Check again
// and Retry. After each, the job is read again. All the looks are in JobDetailView.

export interface JobDetailProps {
  api: JobsPagesApi;
  id: string;
  now: () => string;
  /** Read again every so often: the heartbeat and the state move. */
  refreshMs?: number | undefined;
  copy: (text: string) => void;
  onOpenWorker: (id: string) => void;
  onOpenRun: (id: string) => void;
  onJobs: () => void;
}

export function JobDetail({ api, id, now, refreshMs, copy, onOpenWorker, onOpenRun, onJobs }: JobDetailProps) {
  const resource = useResource<JobDetailData>((signal) => api.show(id, signal), { now, ...(refreshMs ? { refreshMs } : {}) });
  const [local, setLocal] = useState<JobLocal>(NO_JOB_LOCAL);
  const [targets, setTargets] = useState<RetryTarget[] | null>(null);
  const detail = resource.state.data;
  const retryable = detail ? canRetry(detail.job, detail.retryable) : false;
  const attempts = detail?.job.attempts.length ?? 0;

  useEffect(() => {
    if (!retryable) {
      return undefined;
    }
    const controller = new AbortController();
    api.retryTargets(id, controller.signal).then(setTargets, () => setTargets([]));
    return () => controller.abort();
  }, [api, id, retryable, attempts]);

  const after = (call: Promise<{ answer: JobLocal["answer"] } | unknown>) =>
    call.then(
      (answered) => {
        const answer = answered && typeof answered === "object" && "answer" in answered ? (answered.answer as JobLocal["answer"]) : null;
        setLocal((was) => ({ ...was, answer, failure: null }));
        resource.refresh();
      },
      (error: unknown) => setLocal((was) => ({ ...was, failure: toErrorView(error).message })),
    );

  return (
    <JobDetailView
      id={id}
      state={resource.state}
      targets={targets}
      local={local}
      onCancel={() => after(api.cancel(id))}
      onCheckStop={() => after(api.checkStop(id))}
      onRetry={(target) => after(api.retry(id, target))}
      onCopy={(text) => {
        copy(text);
        setLocal((was) => ({ ...was, copied: text }));
      }}
      onOpenWorker={onOpenWorker}
      onOpenRun={onOpenRun}
      onJobs={onJobs}
      onReload={resource.retry}
    />
  );
}
