import { useTicker } from "../../devices/useTicker";
import { NowProvider } from "../../shared/clock";
import { useEffect, useState } from "react";
import type { JobDetail as JobDetailData, JobsPagesApi, RetryTarget } from "../../../design/contract/workers";
import { toErrorView, useResource } from "../../shared/resource";
import { JobDetailView, NO_JOB_LOCAL, type JobLocal } from "./JobDetailView";
import { canRetry } from "./machine";
import { useMainLink } from "../mainLink";

// The page of one job as a container: reads `jobs show`, the workers a retry may go to, and sends Cancel, Check again,
// Mark as lost anyway (after its confirm), Retry and Retry import. After each, the job is read again. All the looks are
// in JobDetailView.

export interface JobDetailProps {
  api: JobsPagesApi;
  id: string;
  now: () => string;
  /** Read again every so often: the heartbeat and the state move. */
  refreshMs?: number | undefined;
  copy: (text: string) => void;
  onOpenWorker: (id: string) => void;
  onOpenRun: (id: string) => void;
  /** The schedule that started a `schedule` job. */
  onOpenSchedule: (bot: string, id: string) => void;
  onJobs: () => void;
  /** Opens another job: the new one a retry made. */
  onOpenJob?: ((id: string) => void) | undefined;
}

export function JobDetail({ api, id, now, refreshMs, copy, onOpenWorker, onOpenRun, onOpenSchedule, onJobs, onOpenJob }: JobDetailProps) {
  const clock = useTicker(now);
  const resource = useResource<JobDetailData>((signal) => api.show(id, signal), { now, ...(refreshMs ? { refreshMs } : {}) });
  const link = useMainLink(resource, resource.state.data?.main_name ?? "the main", now);
  const [local, setLocal] = useState<JobLocal>(NO_JOB_LOCAL);
  const [targets, setTargets] = useState<RetryTarget[] | null>(null);
  const [askLost, setAskLost] = useState(false);
  const [busy, setBusy] = useState<"lost" | "import" | null>(null);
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
    <NowProvider now={clock}>
    <JobDetailView
      id={id}
      state={resource.state}
      link={link}
      targets={targets}
      local={local}
      onCancel={() => after(api.cancel(id))}
      onCheckStop={() => after(api.checkStop(id))}
      onRetry={(target) =>
        after(
          api.retry(id, target).then((next) => {
            if (next.job.id !== id) {
              onOpenJob?.(next.job.id);
            }
            return next;
          }),
        )
      }
      askLost={askLost}
      markingLost={busy === "lost"}
      importing={busy === "import"}
      onMarkLost={() => setAskLost(true)}
      onMarkLostClose={() => setAskLost(false)}
      onMarkLostConfirm={() => {
        setBusy("lost");
        return after(api.markLost(id)).finally(() => {
          setBusy(null);
          setAskLost(false);
        });
      }}
      onRetryImport={() => {
        setBusy("import");
        return after(api.retryImport(id)).finally(() => setBusy(null));
      }}
      onCopy={(text) => {
        copy(text);
        setLocal((was) => ({ ...was, copied: text }));
      }}
      onOpenWorker={onOpenWorker}
      onOpenRun={onOpenRun}
      onOpenSchedule={onOpenSchedule}
      onJobs={onJobs}
      onReload={resource.retry}
    />
    </NowProvider>
  );
}
