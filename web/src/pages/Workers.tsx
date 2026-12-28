import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { jobsPagesApi, viewer, workersApi } from "../api/nodes";
import { Notice, Screen, Skeleton, UpdatingMark } from "../design/primitives";
import { scheduleAddress } from "../screens/schedules/addresses";
import { useResource } from "../screens/shared/resource";
import { AddWorker } from "../screens/workers/AddWorker";
import { copyText } from "../screens/workers/clipboard";
import { JobDetail } from "../screens/workers/jobs/JobDetail";
import { Jobs } from "../screens/workers/jobs/Jobs";
import { JOBS_PATH, jobPage, readJobsAddress, writeJobsAddress } from "../screens/workers/jobs/jobs";
import { WorkerDetail } from "../screens/workers/WorkerDetail";
import { Workers } from "../screens/workers/Workers";
import { ADD_WORKER_PATH, WORKERS_PATH, readWorkersAddress, workerAddress, writeWorkersAddress } from "../screens/workers/workers";

// Workers and jobs (DIST-06): the main's paired workers at /workers, Add worker at /workers/add, one worker at
// /workers/:id, the jobs at /jobs and one job at /jobs/:id. They read `vth nodes` and `vth jobs`.

const now = () => new Date().toISOString();
/** Workers and jobs move on their own (heartbeats, states): their pages read again this often. */
const REFRESH_MS = 5_000;

export function WorkersPage() {
  const navigate = useNavigate();
  const [query] = useSearchParams();
  return (
    <>
      <UpdatingMark />
      <Workers
        api={workersApi}
        now={now}
        address={readWorkersAddress(query)}
        refreshMs={REFRESH_MS}
        onAddress={(address, options) => navigate(writeWorkersAddress(address), { replace: options?.replace ?? false })}
        onOpen={(id) => navigate(workerAddress(id))}
        onAdd={() => navigate(ADD_WORKER_PATH)}
        onJobs={() => navigate(JOBS_PATH)}
      />
    </>
  );
}

export function WorkerPage() {
  const navigate = useNavigate();
  const { id = "" } = useParams();
  return (
    <WorkerDetail
      key={id}
      api={workersApi}
      id={id}
      now={now}
      refreshMs={REFRESH_MS}
      copy={copyText}
      onOpenJob={(job) => navigate(jobPage(job))}
      onOpenSchedule={(bot, schedule) => navigate(scheduleAddress(bot, schedule))}
      onAdd={() => navigate(ADD_WORKER_PATH)}
      onWorkers={() => navigate(WORKERS_PATH)}
    />
  );
}

export function AddWorkerPage() {
  const navigate = useNavigate();
  const resource = useResource(async (signal) => {
    const [viewed, list] = await Promise.all([viewer(), workersApi.list(signal)]);
    return { viewed, mainName: list.main.name };
  }, { now });
  const data = resource.state.data;
  if (!data) {
    return (
      <Screen title="Add worker" back={{ label: "Workers", onPress: () => navigate(WORKERS_PATH) }}>
        {resource.state.error ? (
          <Notice tone="danger" title="The workers could not be read" action={{ label: "Try again", onPress: resource.retry }}>
            {resource.state.error.message}
          </Notice>
        ) : (
          <Skeleton label="Reading the workers" shape="rows" rows={3} />
        )}
      </Screen>
    );
  }
  return (
    <AddWorker
      api={workersApi}
      viewed={data.viewed}
      mainName={data.mainName}
      copy={copyText}
      onOpenWorker={(id) => navigate(workerAddress(id))}
      onWorkers={() => navigate(WORKERS_PATH)}
    />
  );
}

export function JobsPage() {
  const navigate = useNavigate();
  const [query] = useSearchParams();
  return (
    <>
      <UpdatingMark />
      <Jobs
        api={jobsPagesApi}
        now={now}
        address={readJobsAddress(query)}
        refreshMs={REFRESH_MS}
        onAddress={(address, options) => navigate(writeJobsAddress(address), { replace: options?.replace ?? false })}
        onOpen={(id) => navigate(jobPage(id))}
        onWorkers={() => navigate(WORKERS_PATH)}
      />
    </>
  );
}

export function JobPage() {
  const navigate = useNavigate();
  const { id = "" } = useParams();
  return (
    <JobDetail
      key={id}
      api={jobsPagesApi}
      id={id}
      now={now}
      refreshMs={REFRESH_MS}
      copy={copyText}
      onOpenWorker={(worker) => navigate(workerAddress(worker))}
      onOpenRun={(run) => navigate(`/research/runs/${encodeURIComponent(run)}`)}
      onOpenSchedule={(bot, schedule) => navigate(scheduleAddress(bot, schedule))}
      onJobs={() => navigate(JOBS_PATH)}
      onOpenJob={(job) => navigate(jobPage(job))}
    />
  );
}
