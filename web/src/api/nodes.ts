/** The `vth nodes` and `vth jobs` commands the workers, jobs and placement screens use (Spec 28 sections 3.1 to 3.3),
 * and the screens' calls built on them. A main's own console runs them all; a remote (a laptop's browser, a desktop
 * app paired with the main) may read and cancel jobs and place compute, and is refused the workers (`nodes`). */
import type {
  AddWorkerRequest,
  CancelAnswer,
  Job,
  JobAsk,
  JobDetail,
  JobsListAnswer,
  JobsPagesApi,
  PlacementApi,
  PlacementOptions,
  RetryTarget,
  RevokeWorkerResult,
  ViewedFrom,
  Worker,
  WorkerFit,
  WorkerProbe,
  WorkerReady,
  WorkersApi,
  WorkersList,
} from "../design/contract/workers";
import { AddWorkerError, MAIN_TARGET } from "../design/contract/workers";
import { ApiError, opt, run, stream } from "./cli";
import { isDesktop } from "./desktop";
import { desktopRemote } from "./devices";
import { viewed } from "./settings";
import { chainOf, colonGroups, detailOf, jobKindOf, jobOf, mainOf, readyOf, workerOf } from "./nodes-map";
import type { JobCancelData, JobImportData, JobRow, NodeRevokeData, NodeRow, NodesListData, ReadyReport } from "./nodes-types";

export * from "./nodes-types";

// -- the commands ---------------------------------------------------------------------------------------------------

/** `vth nodes list` (vt.nodes.list.v1): the workers this main added, newest first, as last checked. */
export const nodesList = () => run<NodesListData>(["nodes", "list"]);
/** `vth nodes status [NODE]` (vt.nodes.status.v1): ask now; one that does not answer is unverifiable. */
export const nodesStatus = (id?: string) => run<{ items: NodeRow[] }>(["nodes", "status", id]);
/** `vth nodes ready [NODE]` (vt.nodes.ready.v1): this home's report, or a worker's, asked now. */
export const nodesReady = (id?: string) => run<ReadyReport>(["nodes", "ready", id]);
/** `vth nodes add URL --code CODE --fp FP` (vt.nodes.add.v1): pair with a worker and pin its fingerprint. */
export const nodesAdd = (url: string, code: string, fp: string | null) => run<NodeRow>(["nodes", "add", url, "--code", code, ...opt("fp", fp)]);
/** `vth nodes revoke NODE` (vt.nodes.revoke.v1). */
export const nodesRevoke = (id: string) => run<NodeRevokeData>(["nodes", "revoke", id]);
/** `vth jobs list --limit N` (vt.jobs.list.v1): newest first. */
export const jobsList = (limit = 200) => run<{ items: JobRow[] }>(["jobs", "list", "--limit", limit]);
/** `vth jobs show ID` (vt.jobs.show.v1). */
export const jobsShow = (id: string) => run<JobRow>(["jobs", "show", id]);
/** `vth jobs cancel ID` (vt.jobs.cancel.v1): on a worker, `stop` says whether it confirmed. */
export const jobsCancel = (id: string) => run<JobCancelData>(["jobs", "cancel", id]);
/** `vth jobs cancel ID --mark-lost` (vt.jobs.cancel.v1): stop waiting for a stop that was not confirmed. */
export const jobsMarkLost = (id: string) => run<JobCancelData>(["jobs", "cancel", id, "--mark-lost"]);
/** `vth jobs import ID` (vt.jobs.import.v1): ask the job's worker now and take the result it keeps. */
export const jobsImport = (id: string) => run<JobImportData>(["jobs", "import", id]);

// -- who looks ------------------------------------------------------------------------------------------------------

const LOOPBACK = /^(localhost|127(\.\d{1,3}){3}|\[?::1\]?)$/;

/** The main's own console is the web UI on its loopback address, or the desktop app that runs `vth` itself. A browser
 * that reached the main over the network, or a desktop app paired with a main, is a remote. */
export async function viewer(): Promise<ViewedFrom> {
  const desktop = await desktopRemote.status().catch(() => null);
  if (desktop?.paired) {
    return { from: "remote", remote_name: "this desktop app", linked: true, as_of: null };
  }
  const host = typeof window === "undefined" ? "localhost" : window.location.hostname;
  return isDesktop() || LOOPBACK.test(host) ? { from: "main", remote_name: null, linked: true, as_of: null } : { from: "remote", remote_name: "this browser", linked: true, as_of: null };
}

/** Where this page reached the main, as host:port. */
function hereAddress(): string {
  return typeof window === "undefined" ? "this computer" : window.location.host || "this computer";
}

// -- workers --------------------------------------------------------------------------------------------------------

const ONLY_AT_MAIN = "Only at the main's own console.";

/** The words of `nodes add` refusals (`services/remote/node_client.py`), as the design's kinds. */
export function addError(error: unknown): unknown {
  if (!(error instanceof Error)) {
    return error;
  }
  const text = error.message;
  if (/gateway failed \(403\)|not allowed/.test(text)) {
    return new AddWorkerError("NOT_AT_CONSOLE", `${ONLY_AT_MAIN} ${text}`);
  }
  const seen = /has fingerprint ([0-9a-f]{64}), not the pinned/.exec(text);
  if (seen?.[1]) {
    return new AddWorkerError("FINGERPRINT_DIFFERS", text, { seen: colonGroups(seen[1]) });
  }
  if (/refused the code/.test(text)) {
    return new AddWorkerError("CODE_WRONG", text);
  }
  if (/\b429\b|RATE_LIMITED/.test(text)) {
    return new AddWorkerError("RATE_LIMITED", text);
  }
  if (/did not answer|cannot reach|unreachable/i.test(text)) {
    return new AddWorkerError("UNREACHABLE", text, { tried: [text] });
  }
  if (/update the main|update this main/i.test(text)) {
    return new AddWorkerError("VERSION_SKEW", text, { side: "main" });
  }
  if (/update the worker|older than this one|protocol/i.test(text)) {
    return new AddWorkerError("VERSION_SKEW", text, { side: "worker" });
  }
  if (/already/i.test(text)) {
    return new AddWorkerError("ALREADY_PAIRED", text);
  }
  return error;
}

const nowIso = () => new Date().toISOString();

async function jobRows(): Promise<JobRow[]> {
  return (await jobsList(200).catch(() => ({ items: [] as JobRow[] }))).items;
}

async function remoteList(viewed: ViewedFrom): Promise<WorkersList> {
  const desktop = await desktopRemote.status().catch(() => null);
  const name = desktop?.main_name || "the main";
  return {
    main: mainOf("main", { node_id: "main", name, version: desktop?.main_version ?? undefined, ready: true, reasons: [] }, [], desktop?.url?.replace(/^https?:\/\//, "") ?? hereAddress()),
    workers: [],
    viewed_from: viewed,
  };
}

/** The workers of this main, and this main first. */
export async function workersList(): Promise<WorkersList> {
  const viewed = await viewer();
  if (viewed.from === "remote") {
    return remoteList(viewed);
  }
  const [list, report, jobs] = await Promise.all([nodesList(), nodesReady().catch(() => null), jobRows()]);
  return {
    main: mainOf(list.node_id, report, jobs, hereAddress()),
    workers: list.items.map((node) => workerOf(node, jobs)),
    viewed_from: viewed,
  };
}

/** `nodes ready NODE` against this main's own report. A worker that did not answer has no list to compare. */
export async function workerReady(id: string): Promise<WorkerReady> {
  const [report, main] = await Promise.all([nodesReady(id), nodesReady()]);
  const current = report.state === undefined || report.state === "connected";
  return current ? readyOf(id, report, main, nowIso(), true) : { worker_id: id, checked_at: nowIso(), current: false, datasets: [], plugins: [] };
}

async function workerStatus(id: string): Promise<Worker> {
  const [found, jobs] = await Promise.all([nodesStatus(id), jobRows()]);
  const node = found.items[0];
  if (!node) {
    throw new ApiError("NOT_FOUND", `worker '${id}' not found`);
  }
  return workerOf(node, jobs);
}

async function workerJobs(id: string): Promise<Job[]> {
  const rows = await jobRows();
  const mine = rows.filter((row) => (id === MAIN_TARGET ? row.target === MAIN_TARGET && row.worker_id === null : row.worker_id === id));
  return mine.map((row) => jobOf(row, chainOf(row, rows)));
}

async function revokeWorker(id: string): Promise<RevokeWorkerResult> {
  const before = await jobRows();
  const answer = await nodesRevoke(id);
  const running = before.filter((row) => row.worker_id === id && row.state === "running").map((row) => row.id);
  return { worker_id: answer.node_id, unverifiable: answer.worker_confirmed ? [] : running };
}

/** Each call fails with an error the screens show: the CLI's own message. */
export const workersApi: WorkersApi = {
  list: () => viewed(workersList, "nodes list"),
  status: (id) => viewed(() => workerStatus(id), "nodes status"),
  ready: (id) => viewed(() => workerReady(id), "nodes ready"),
  jobs: (id) => viewed(() => workerJobs(id), "jobs list"),
  rename: () => Promise.reject(new Error("Rename is not available: no command renames a worker yet.")),
  revoke: (id) => viewed(() => revokeWorker(id), "nodes revoke"),
  probe: (): Promise<WorkerProbe> => Promise.reject(new Error("nodes add pairs in one step: there is no separate check.")),
  async add(request: AddWorkerRequest): Promise<Worker> {
    const url = /^https?:\/\//.test(request.url) ? request.url : `https://${request.url}`;
    try {
      return workerOf(await nodesAdd(url, request.code, request.fingerprint || null), []);
    } catch (error) {
      throw addError(error);
    }
  },
};

// -- jobs -----------------------------------------------------------------------------------------------------------

let mainNameCache: Promise<string> | null = null;

/** This main's name, read once: `nodes ready` on the main, the paired main's name on a desktop remote. */
function mainName(): Promise<string> {
  mainNameCache ??= (async () => {
    const desktop = await desktopRemote.status().catch(() => null);
    if (desktop?.paired && desktop.main_name) {
      return desktop.main_name;
    }
    const report = await nodesReady().catch(() => null);
    return report?.name ?? "the main";
  })();
  return mainNameCache;
}

async function nodeRows(): Promise<NodeRow[]> {
  return (await nodesList().catch(() => null))?.items ?? [];
}

export async function jobsAnswer(): Promise<JobsListAnswer> {
  const [rows, nodes, name, viewed] = await Promise.all([jobsList(200).then((answer) => answer.items), nodeRows(), mainName(), viewer()]);
  const machines = [{ id: MAIN_TARGET, name }, ...nodes.map((node) => ({ id: node.id, name: node.name }))];
  return { jobs: rows.map((row) => jobOf(row, chainOf(row, rows))), machines, viewed_from: viewed };
}

export async function jobDetail(id: string): Promise<JobDetail> {
  const [row, rows, nodes, name, viewed] = await Promise.all([jobsShow(id), jobsList(500).then((answer) => answer.items).catch(() => [] as JobRow[]), nodeRows(), mainName(), viewer()]);
  const node = row.worker_id ? nodes.find((one) => one.id === row.worker_id) : undefined;
  const names = Object.fromEntries([[MAIN_TARGET, name], ...nodes.map((one) => [one.id, one.name])]);
  return detailOf(row, chainOf(row, rows), node ? workerOf(node, rows) : null, name, viewed, names);
}

const answerOf = (detail: JobDetail): CancelAnswer => (detail.job.state === "cancelled" ? "cancelled" : "stop_unknown");

/** `jobs retry` runs the job again as a new one and answers only when that ends: the page opens the new job as soon as
 * the registry lists it. A target places it (`--on`): a worker, `auto` or `main`. */
async function retryJob(id: string, target: string | null): Promise<JobDetail> {
  const started = await stream(["jobs", "retry", id, ...opt("on", target)], () => undefined);
  let failure: unknown = null;
  started.done.catch((error: unknown) => {
    failure = error;
  });
  for (let tries = 0; tries < 40; tries += 1) {
    const rows = (await jobsList(50)).items;
    const found = rows.find((row) => row.retry_of === id);
    if (found) {
      return jobDetail(found.id);
    }
    if (failure) {
      throw failure;
    }
    const finished = await Promise.race([started.done.then((envelope) => envelope, () => null), new Promise((resolve) => setTimeout(() => resolve(undefined), 250))]);
    if (finished && typeof finished === "object" && "ok" in finished && !finished.ok) {
      const error = (finished as { error?: { code?: string; message?: string } }).error;
      throw new ApiError(error?.code ?? "ERROR", error?.message ?? "the retry failed");
    }
  }
  return jobDetail(id);
}

async function cancelJob(id: string): Promise<{ detail: JobDetail; answer: CancelAnswer }> {
  await jobsCancel(id);
  const detail = await jobDetail(id);
  return { detail, answer: answerOf(detail) };
}

/** Check again: `jobs import` asks the worker now; a worker that answers gets the stop again. */
async function checkStop(id: string): Promise<{ detail: JobDetail; answer: CancelAnswer }> {
  await jobsImport(id);
  const detail = await jobDetail(id);
  return { detail, answer: answerOf(detail) };
}

/** The command placements a retry may name: `auto` decides by the rules, the main, and each worker as last checked. A
 * job that runs on the main only (a `check`, a `compare`) is retried there. */
export async function retryTargetsOf(id: string): Promise<RetryTarget[]> {
  const [row, nodes, name] = await Promise.all([jobsShow(id), nodeRows(), mainName()]);
  const main: RetryTarget = { target: MAIN_TARGET, name, state: "main", verdict: "runs here, on the main", ready: true };
  if (!PLACED_COMMANDS.has(row.command)) {
    return [{ ...main, verdict: "runs on the main only" }];
  }
  const auto: RetryTarget = { target: "auto", name: "Auto", state: "main", verdict: "the only ready worker, else this main", ready: true };
  const workers = nodes
    .filter((node) => !node.revoked)
    .map((node): RetryTarget => {
      const worker = workerOf(node, []);
      const ready = worker.state === "connected";
      return { target: node.id, name: node.name, state: worker.state, verdict: ready ? "answered at the last check" : (node.reason ?? worker.reason), ready };
    });
  return [auto, main, ...workers];
}

/** The commands `--on` places (`DISPATCHABLE` of the dispatch rules). */
const PLACED_COMMANDS: ReadonlySet<string> = new Set(["backtest", "optimize", "data download"]);

async function markLostJob(id: string): Promise<JobDetail> {
  await jobsMarkLost(id);
  return jobDetail(id);
}

async function importJob(id: string): Promise<JobDetail> {
  await jobsImport(id);
  return jobDetail(id);
}

export const jobsPagesApi: JobsPagesApi = {
  list: () => viewed(jobsAnswer, "jobs list"),
  show: (id) => viewed(() => jobDetail(id), "jobs show"),
  cancel: (id) => viewed(() => cancelJob(id), "jobs cancel"),
  checkStop: (id) => viewed(() => checkStop(id), "jobs import"),
  retryTargets: (id) => viewed(() => retryTargetsOf(id), "jobs show"),
  retry: (id, target) => viewed(async () => retryJob(id, PLACED_COMMANDS.has((await jobsShow(id)).command) ? target : null), "jobs retry"),
  markLost: (id) => viewed(() => markLostJob(id), "jobs cancel"),
  retryImport: (id) => viewed(() => importJob(id), "jobs import"),
};

// -- placement ------------------------------------------------------------------------------------------------------

/** A worker that answered but cannot take this kind of job (it keeps credentials, or does not serve with `--node`) is
 * drawn as incompatible, with the worker's own reasons. */
function withReport(worker: Worker, report: ReadyReport | null, kind: string): Worker {
  if (!report || worker.state !== "connected") {
    return worker;
  }
  const reasons = [...report.reasons];
  if (report.accepts && !report.accepts.includes(kind)) {
    reasons.push(`it does not run ${kind} jobs: start it with vth serve --node`);
  }
  return reasons.length === 0 && report.ready ? worker : { ...worker, state: "incompatible", reason: reasons.join("; ") || "not ready" };
}

const COMMAND_OF: Readonly<Record<string, string>> = { backtest: "backtest", optimize: "optimize", data_download: "data download", alpha_check: "check" };

/** The core download sources a worker may download from (`NO_LOGIN_SOURCES` of the dispatch rules): any other source
 * may need a login, so its download stays on the main. */
const NO_LOGIN_SOURCES: ReadonlySet<string> = new Set(["binance", "dnse", "synthetic", "tradingview", "yahoo"]);

/** A download whose sources (comma separated in `ask.source`) are not all login-free stays on the main. */
export function needsLogin(ask: JobAsk): boolean {
  if (ask.kind !== "data_download") {
    return false;
  }
  const sources = (ask.source ?? "").split(",").filter((one) => one !== "");
  return sources.length === 0 || sources.some((one) => !NO_LOGIN_SOURCES.has(one));
}

/** "Run on" for a form: the workers, each asked now whether it is ready. A dataset a worker lacks is sent by the main
 * when the job starts (`nodes ready` and the dispatch, DIST-05), so no dataset refusal is drawn before it. */
export async function placementOptions(ask: JobAsk): Promise<PlacementOptions> {
  const viewed = await viewer();
  const name = await mainName();
  const needs = { kind: ask.kind, datasets: [], plugins: [], needs_login: needsLogin(ask) };
  if (viewed.from === "remote") {
    return { main_name: name, needs, workers: [], fits: [], viewed_from: viewed };
  }
  const [nodes, jobs] = await Promise.all([nodeRows(), jobRows()]);
  const kind = COMMAND_OF[ask.kind] ?? jobKindOf(ask.kind);
  const active = nodes.filter((node) => !node.revoked);
  const reports = await Promise.all(active.map((node) => nodesReady(node.id).catch(() => null)));
  const workers = nodes.map((node) => {
    const at = active.indexOf(node);
    const report = at >= 0 ? (reports[at] ?? null) : null;
    const state = report?.state ?? node.state;
    return withReport(workerOf({ ...node, state }, jobs, report), report, kind);
  });
  const fits: WorkerFit[] = workers.map((worker) => ({ worker_id: worker.id, checked: worker.state !== "checking", missing_dataset: null, missing_plugin: null }));
  return { main_name: name, needs, workers, fits, viewed_from: viewed };
}

/** "Run on" reads the workers only: the command places the job itself with `--on`. */
export const placementApi: Pick<PlacementApi, "options"> = { options: (ask) => viewed(() => placementOptions(ask), "nodes ready") };
