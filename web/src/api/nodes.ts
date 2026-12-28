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
  JobsServerFilter,
  JobSchedule,
  PlacedSchedule,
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
import { AddWorkerError, MAIN_TARGET, NOT_AVAILABLE } from "../design/contract/workers";
import { botsList } from "./bots";
import { ApiError, opt, run, stream } from "./cli";
import { scheduleRuns, schedulesList } from "./schedules";
import { NotPairedError } from "./transport";
import { desktopRemote } from "./devices";
import { viewed } from "./settings";
import { COMMAND_JOB, chainOf, colonGroups, detailOf, jobKindOf, jobOf, mainOf, readyOf, workerOf } from "./nodes-map";
import type { JobCancelData, JobImportData, JobRow, NodeProbeData, NodeRevokeData, NodeRow, NodeSelfData, NodesListData, ReadyReport } from "./nodes-types";

export * from "./nodes-types";

// -- the commands ---------------------------------------------------------------------------------------------------

/** `vth nodes list` (vt.nodes.list.v1): the workers this main added, newest first, as last checked. */
export const nodesList = () => run<NodesListData>(["nodes", "list"]);
/** `vth nodes status [NODE]` (vt.nodes.status.v1): ask now; one that does not answer is unverifiable. */
export const nodesStatus = (id?: string) => run<{ items: NodeRow[] }>(["nodes", "status", id]);
/** `vth nodes ready [NODE]` (vt.nodes.ready.v1): this home's report, or a worker's, asked now. */
export const nodesReady = (id?: string) => run<ReadyReport>(["nodes", "ready", id]);
/** `vth nodes add URL --code CODE --fp FP --name NAME` (vt.nodes.add.v1): pair with a worker and pin its fingerprint. */
export const nodesAdd = (url: string, code: string, fp: string | null, name: string | null = null) =>
  run<NodeRow>(["nodes", "add", url, "--code", code, ...opt("fp", fp), ...opt("name", name)]);
/** `vth nodes add URL --code CODE --fp FP --check` (vt.nodes.add.v1): ask the worker who it is; nothing is stored. */
export const nodesProbe = (url: string, code: string, fp: string | null) => run<NodeProbeData>(["nodes", "add", url, "--code", code, ...opt("fp", fp), "--check"]);
/** `vth nodes rename NODE --name NAME` (vt.nodes.rename.v1). */
export const nodesRename = (id: string, name: string) => run<NodeRow>(["nodes", "rename", id, "--name", name]);
/** `vth nodes self` (vt.nodes.self.v1): this home as a node; only its own console runs it. */
export const nodesSelf = () => run<NodeSelfData>(["nodes", "self"]);
/** `vth nodes revoke NODE` (vt.nodes.revoke.v1). */
export const nodesRevoke = (id: string) => run<NodeRevokeData>(["nodes", "revoke", id]);
/** `vth jobs list --limit N` (vt.jobs.list.v1): newest first; the main filters by state, worker and kind. */
export const jobsList = (limit = 200, filter: JobsServerFilter = {}) =>
  run<{ items: JobRow[] }>(["jobs", "list", "--limit", limit, ...opt("state", filter.state), ...opt("worker", filter.worker), ...opt("kind", filter.kind)]);
/** `vth jobs show ID` (vt.jobs.show.v1); with `log`, its last 200 lines. */
export const jobsShow = (id: string, log = false) => run<JobRow>(["jobs", "show", id, ...(log ? ["--log"] : [])]);
/** `vth jobs cancel ID` (vt.jobs.cancel.v1): on a worker, `stop` says whether it confirmed. */
export const jobsCancel = (id: string) => run<JobCancelData>(["jobs", "cancel", id]);
/** `vth jobs cancel ID --mark-lost` (vt.jobs.cancel.v1): stop waiting for a stop that was not confirmed. */
export const jobsMarkLost = (id: string) => run<JobCancelData>(["jobs", "cancel", id, "--mark-lost"]);
/** `vth jobs import ID` (vt.jobs.import.v1): ask the job's worker now and take the result it keeps. */
export const jobsImport = (id: string) => run<JobImportData>(["jobs", "import", id]);

// -- who looks ------------------------------------------------------------------------------------------------------

const AT_CONSOLE: ViewedFrom = { from: "main", remote_name: null, linked: true, as_of: null };
const FROM_BROWSER: ViewedFrom = { from: "remote", remote_name: "this browser", linked: true, as_of: null };

/** A refusal of the gateway: the server answered and would not run the command for this caller. */
function refusedHere(error: unknown): boolean {
  return error instanceof NotPairedError || (error instanceof Error && /gateway failed \((401|403)\)/.test(error.message));
}

let seat: Promise<ViewedFrom> | null = null;

/** Who looks, from the server's own answer, never from the address bar: a desktop app paired with a main is a remote;
 * else `nodes self` decides. The main's own console runs it (an answer, or the command's own error, comes back); the
 * gateway refuses it to a paired laptop or phone, which is a remote. A call that never reached the server decides
 * nothing: it reads as a remote, so no main-only control shows, and the next call asks again. */
export function viewer(): Promise<ViewedFrom> {
  seat ??= (async () => {
    const desktop = await desktopRemote.status().catch(() => null);
    if (desktop?.paired) {
      return { from: "remote", remote_name: "this desktop app", linked: true, as_of: null };
    }
    try {
      await nodesSelf();
      return AT_CONSOLE;
    } catch (error) {
      if (error instanceof ApiError) {
        return AT_CONSOLE;
      }
      if (refusedHere(error)) {
        return FROM_BROWSER;
      }
      seat = null;
      return FROM_BROWSER;
    }
  })();
  return seat;
}

/** Forget who looks: the next call asks the server again (a new pairing, the tests). */
export function forgetViewer(): void {
  seat = null;
}

/** Where this page reached the main, as host:port. */
function hereAddress(): string {
  return typeof window === "undefined" ? "this computer" : window.location.host || "this computer";
}

// -- workers --------------------------------------------------------------------------------------------------------

const ONLY_AT_MAIN = "Only at the main's own console.";

/** The seconds a refusal names: "(3 tries left)", "takes no code for 42 s". */
function countIn(text: string, pattern: RegExp): number | undefined {
  const found = pattern.exec(text);
  return found ? Number(found[1]) : undefined;
}

/** A version refusal in words (`nodes.check_protocol`): which side, the protocol the worker speaks, the main's range. */
function skewError(text: string, side: "main" | "worker"): AddWorkerError {
  const range = /speaks (\d+) to (\d+)/.exec(text);
  const peer = /speaks node protocol (\d+)/.exec(text);
  return new AddWorkerError("VERSION_SKEW", text, {
    side,
    ...(peer?.[1] ? { version: `protocol ${peer[1]}` } : {}),
    ...(range?.[1] && range[2] ? { needs: { min: `protocol ${range[1]}`, max: `protocol ${range[2]}` } } : {}),
  });
}

/** The refusals of `nodes add` and its `--check` (`services/remote/node_client.py`), as the design's kinds: by the
 * error code the CLI gives, then by its words for the refusals that have none. */
export function addError(error: unknown): unknown {
  if (!(error instanceof Error)) {
    return error;
  }
  const text = error.message;
  const kind = error instanceof ApiError ? error.kind : "";
  switch (kind) {
    case "PAIR_CODE_WRONG": {
      const left = countIn(text, /\((\d+) tries left\)/);
      return new AddWorkerError("CODE_WRONG", text, left === undefined ? {} : { attempts_left: left });
    }
    case "PAIR_CODE_USED":
      return new AddWorkerError("CODE_USED", text);
    case "PAIR_CODE_EXPIRED":
      return new AddWorkerError("CODE_EXPIRED", text);
    case "PAIR_RATE_LIMITED":
      return new AddWorkerError("RATE_LIMITED", text, { retry_after: countIn(text, /for (\d+) s\b/) ?? 60 });
    case "ALREADY_PAIRED":
      return new AddWorkerError("ALREADY_PAIRED", text, { worker: /already added as (.+?) at /.exec(text)?.[1] ?? "" });
    case "NODE_ID_CLASH":
      return new AddWorkerError("NODE_ID_CLASH", text, { worker: /already added as (.+?) at /.exec(text)?.[1] ?? (/this main's own node id/.test(text) ? "this main" : "") });
    case "NAME_TAKEN":
      return new AddWorkerError("NAME_TAKEN", text, { worker: /taken by worker (\S+?);/.exec(text)?.[1] ?? "" });
    default:
      break;
  }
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
    return new AddWorkerError("RATE_LIMITED", text, { retry_after: countIn(text, /for (\d+) s\b/) ?? 60 });
  }
  if (/did not answer|cannot reach|unreachable/i.test(text)) {
    return new AddWorkerError("UNREACHABLE", text, { tried: [text] });
  }
  if (/update the main|update this main/i.test(text)) {
    return skewError(text, "main");
  }
  if (/update the worker|older than this one|protocol/i.test(text)) {
    return skewError(text, "worker");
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
  const rows = (await jobsList(200, { worker: id })).items;
  const mine = rows.filter((row) => (id === MAIN_TARGET ? row.target === MAIN_TARGET && row.worker_id === null : row.worker_id === id));
  return mine.map((row) => jobOf(row, chainOf(row, rows)));
}

/** The schedules whose runs go to `id`: a command schedule names its node, every agent schedule runs on the main. */
export async function placedSchedules(id: string): Promise<PlacedSchedule[]> {
  const [list, bots] = await Promise.all([schedulesList(), botsList()]);
  const names = new Map(bots.items.map((bot) => [bot.id, bot.name]));
  return list.items
    .filter((item) => (item.on ?? MAIN_TARGET) === id)
    .map((item) => ({
      bot_id: item.bot_id,
      bot_name: names.get(item.bot_id) ?? item.bot_id,
      id: item.id,
      name: item.name,
      command: item.command ?? null,
      trigger_text: item.trigger_text,
      status: item.status,
      next_run_at: item.next_run_at,
      last_run: item.last_run,
    }));
}

async function revokeWorker(id: string): Promise<RevokeWorkerResult> {
  const before = await jobRows();
  const answer = await nodesRevoke(id);
  const running = before.filter((row) => row.worker_id === id && row.state === "running").map((row) => row.id);
  return { worker_id: answer.node_id, unverifiable: answer.worker_confirmed ? [] : running };
}

/** The worker's address as `nodes add` takes it: https://HOST:PORT unless typed with its scheme. */
function workerUrl(url: string): string {
  return /^https?:\/\//.test(url) ? url : `https://${url}`;
}

/** `nodes add --check`: who answered at the address the person typed, through the fingerprint they typed. */
async function probeWorker(url: string, code: string, fingerprint: string | null): Promise<WorkerProbe> {
  try {
    const seen = await nodesProbe(workerUrl(url), code, fingerprint || null);
    return {
      url: seen.url,
      node_id: seen.node_id,
      hostname: seen.hostname,
      version: seen.version,
      os: seen.os ?? NOT_AVAILABLE,
      fingerprint: colonGroups(seen.fingerprint),
      code_seconds_left: seen.code_seconds_left,
    };
  } catch (error) {
    throw addError(error);
  }
}

/** Each call fails with an error the screens show: the CLI's own message. */
export const workersApi: WorkersApi = {
  list: () => viewed(workersList, "nodes list"),
  status: (id) => viewed(() => workerStatus(id), "nodes status"),
  ready: (id) => viewed(() => workerReady(id), "nodes ready"),
  jobs: (id) => viewed(() => workerJobs(id), "jobs list"),
  schedules: (id) => viewed(() => placedSchedules(id), "bots schedules list"),
  rename: (id, name) => viewed(async () => workerOf(await nodesRename(id, name), await jobRows()), "nodes rename"),
  revoke: (id) => viewed(() => revokeWorker(id), "nodes revoke"),
  // Check and Add fail with the design's kinds (AddWorkerError), which the flow draws one by one.
  probe: (url, code, fingerprint) => probeWorker(url, code, fingerprint),
  async add(request: AddWorkerRequest): Promise<Worker> {
    try {
      return workerOf(await nodesAdd(workerUrl(request.url), request.code, request.fingerprint || null, request.name.trim() || null), []);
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

/** The nodes a schedule may name: this main, and its workers. */
export interface ScheduleNodes {
  main: { id: string; name: string };
  workers: Worker[];
  /** False when this device may not list the workers (a remote): a worker is then known by its id only. */
  listed: boolean;
}

/** The main and its workers for the schedules. `ask` names the workers asked now whether they take a command: all of
 * them for the form, one for its schedule's page, none where only the names are drawn. */
export async function scheduleNodes(ask: "all" | "none" | { id: string } = "none"): Promise<ScheduleNodes> {
  const [seen, name] = await Promise.all([viewer(), mainName()]);
  if (seen.from === "remote") {
    return { main: { id: MAIN_TARGET, name }, workers: [], listed: false };
  }
  const list = await nodesList();
  const workers = await Promise.all(
    list.items.map(async (node) => {
      const asked = !node.revoked && ask !== "none" && (ask === "all" || ask.id === node.id);
      const report = asked ? await nodesReady(node.id).catch(() => null) : null;
      return workerOf({ ...node, state: report?.state ?? node.state }, [], report);
    }),
  );
  return { main: { id: list.node_id, name }, workers, listed: true };
}

/** The run a `schedule` job is of, from the schedule's runs: its argv names the bot and the run, never the schedule. */
async function scheduleOfJob(row: JobRow): Promise<JobSchedule | null> {
  if (row.command !== COMMAND_JOB || row.argv?.length !== 5) {
    return null;
  }
  const [bot, runId] = [row.argv[2] ?? "", row.argv[4] ?? ""];
  const [runs, list] = await Promise.all([scheduleRuns(bot, undefined, { limit: 200 }), schedulesList({ bot })]);
  const found = runs.items.find((one) => one.run_id === runId);
  return found
    ? {
        bot_id: bot,
        schedule_id: found.schedule_id,
        schedule_name: list.items.find((one) => one.id === found.schedule_id)?.name ?? found.schedule_id,
        run_id: runId,
        exit_code: found.exit_code ?? null,
        duration_ms: found.duration_ms,
        has_log: Boolean(found.log),
        ended: found.status !== "running",
      }
    : null;
}

export async function jobsAnswer(filter: JobsServerFilter = {}): Promise<JobsListAnswer> {
  const [rows, nodes, name, viewed] = await Promise.all([jobsList(200, filter).then((answer) => answer.items), nodeRows(), mainName(), viewer()]);
  const machines = [{ id: MAIN_TARGET, name }, ...nodes.map((node) => ({ id: node.id, name: node.name }))];
  return { jobs: rows.map((row) => jobOf(row, chainOf(row, rows))), machines, viewed_from: viewed };
}

export async function jobDetail(id: string): Promise<JobDetail> {
  const [row, rows, nodes, name, viewed] = await Promise.all([jobsShow(id, true), jobsList(500).then((answer) => answer.items).catch(() => [] as JobRow[]), nodeRows(), mainName(), viewer()]);
  const node = row.worker_id ? nodes.find((one) => one.id === row.worker_id) : undefined;
  const names = Object.fromEntries([[MAIN_TARGET, name], ...nodes.map((one) => [one.id, one.name])]);
  const schedule = await scheduleOfJob(row).catch(() => null);
  return { ...detailOf(row, chainOf(row, rows), node ? workerOf(node, rows) : null, name, viewed, names), schedule };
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
  list: (_signal, filter) => viewed(() => jobsAnswer(filter), "jobs list"),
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

/** A source of `vth sources list` (vt.sources.list.v1), as far as placement reads it. */
interface SourceLogin {
  id: string;
  needs_login?: boolean;
}

/** The sources this home says a worker may download from without a login; none when it does not say. */
async function loginFree(): Promise<ReadonlySet<string>> {
  const { items } = await run<{ items: SourceLogin[] }>(["sources", "list"]);
  return new Set(items.filter((one) => one.needs_login === false).map((one) => one.id));
}

/** A download whose sources (comma separated in `ask.source`) are not all login-free stays on the main. A source this
 * home does not list, and a list that cannot be read, count as needing one. */
export async function needsLogin(ask: JobAsk): Promise<boolean> {
  if (ask.kind !== "data_download") {
    return false;
  }
  const sources = (ask.source ?? "").split(",").filter((one) => one !== "");
  if (sources.length === 0) {
    return true;
  }
  const free = await loginFree().catch((): ReadonlySet<string> => new Set());
  return sources.some((one) => !free.has(one));
}

/** "Run on" for a form: the workers, each asked now whether it is ready. A dataset a worker lacks is sent by the main
 * when the job starts (`nodes ready` and the dispatch, DIST-05), so no dataset refusal is drawn before it. */
export async function placementOptions(ask: JobAsk): Promise<PlacementOptions> {
  const viewed = await viewer();
  const name = await mainName();
  const needs = { kind: ask.kind, datasets: [], plugins: [], needs_login: await needsLogin(ask) };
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
