/** What the workers and jobs screens draw (design/contract/workers.ts), made from the JSON of `vth nodes` and `vth jobs`.
 * Pure. A field no command gives yet is null and the screens write it as "not available" or "unverifiable". */
import type {
  Attempt,
  Job,
  JobAsk,
  JobDetail,
  JobKind,
  JobState,
  MainNode,
  PlaceWorker,
  Placement,
  PlacementOptions,
  PlacementRule,
  PluginMatch,
  ReadyDataset,
  ReadyPlugin,
  ViewedFrom,
  Worker,
  WorkerFit,
  WorkerReady,
  WorkerState,
} from "../design/contract/workers";
import { JOB_STATES, MAIN_TARGET, NOT_AVAILABLE } from "../design/contract/workers";
import type { JobRow, NodeRow, PlacesData, PlacesWorker, ReadyReport } from "./nodes-types";

export { NOT_AVAILABLE };

/** The commands `jobs retry` runs again (`RETRYABLE` of the job registry): they change no account. */
export const RETRYABLE: ReadonlySet<string> = new Set(["backtest", "compare", "check", "optimize", "data download"]);

/** Seconds without a heartbeat before a job is checked: a dispatched job (`LOST_SECONDS`), a job of the main itself
 * (`STALE_SECONDS`). */
export const LOST_SECONDS = 90;
export const STALE_SECONDS = 30;

/** A fingerprint in colon groups of two upper-case hex digits, as a person compares it. */
export function colonGroups(hex: string | null): string {
  if (!hex) {
    return NOT_AVAILABLE;
  }
  const plain = hex.replace(/[^0-9a-fA-F]/g, "").toUpperCase();
  return (plain.match(/.{1,2}/g) ?? []).join(":");
}

/** The main's states, in the design's words. A worker that did not answer is offline: unverifiable, never missing.
 * The main's 30 s check (`vth serve`) says `reconnecting` while a worker that answered misses its tries, and
 * `checking` while it asks one that did not. */
export function workerState(node: Pick<NodeRow, "state" | "revoked">): WorkerState {
  if (node.revoked || node.state === "revoked") {
    return "revoked";
  }
  switch (node.state) {
    case "connected":
      return "connected";
    case "reconnecting":
      return "reconnecting";
    case "incompatible":
      return "incompatible";
    case "unverifiable":
      return "offline";
    default:
      return "checking";
  }
}

/** The try a reconnecting worker is at, from the check's reason: "no answer to try 2 of 5: ...". */
export function reconnectOf(reason: string | null): Worker["reconnect"] {
  const found = /\btry (\d+) of (\d+)/.exec(reason ?? "");
  return found ? { attempt: Number(found[1]), of: Number(found[2]) } : null;
}

/** The state's reason in words: a reconnect says its try, never the transport's error alone. */
function reasonOf(node: NodeRow, state: WorkerState): string {
  const reconnect = state === "reconnecting" ? reconnectOf(node.reason) : null;
  if (reconnect) {
    return `no answer: try ${reconnect.attempt} of ${reconnect.of}`;
  }
  return node.reason ?? STATE_REASON[state];
}

const STATE_REASON: Readonly<Record<WorkerState, string>> = {
  connected: "answered at the last check",
  checking: "not checked yet",
  reconnecting: "reconnecting",
  offline: "did not answer at the last check: unverifiable",
  incompatible: "the versions do not overlap",
  revoked: "revoked at the main's own console",
};

/** The job kind of a command schedule's run (`bots command BOT COMMAND RUN`); a worker's `accepts` lists it only when its
 * owner lets it run commands. */
export const COMMAND_JOB = "bots command";

export function jobKindOf(command: string): JobKind {
  switch (command) {
    case "backtest":
      return "backtest";
    case "optimize":
      return "optimize";
    case "data download":
      return "data_download";
    case "check":
      return "alpha_check";
    case COMMAND_JOB:
      return "schedule";
    default:
      return "other";
  }
}

const OPEN_STATES: readonly string[] = ["placed", "running"];

/** Which side a version refusal names (`nodes.check_protocol`): "update the worker" or "update the main". */
export function skewOf(node: Pick<NodeRow, "reason" | "protocol">, state: WorkerState): Worker["skew"] {
  const reason = node.reason ?? "";
  if (state !== "incompatible" || !/node protocol/.test(reason)) {
    return null;
  }
  const side = /update the (main|this main)/.test(reason) ? "main" : "worker";
  const range = /speaks (\d+) to (\d+)/.exec(reason);
  return { side, needs: { min: range?.[1] ?? NOT_AVAILABLE, max: range?.[2] ?? NOT_AVAILABLE } };
}

/** The node protocol a refused worker speaks, from the reason: "the worker speaks node protocol 2 and ...". */
export function peerProtocolOf(reason: string | null): number | null {
  const found = /speaks node protocol (\d+)/.exec(reason ?? "");
  return found ? Number(found[1]) : null;
}

/** The spool a worker reported, as the screens draw it; null when it holds no result. */
export function spoolOf(report: ReadyReport | null): Worker["spool"] {
  const spool = report?.spool;
  if (!spool || (spool.waiting === 0 && !spool.full)) {
    return null;
  }
  return { results: spool.waiting, bytes: spool.full ? Math.max(spool.bytes, spool.cap_bytes) : spool.bytes, cap_bytes: spool.cap_bytes };
}

/** The spool the main kept from the worker's last good report (`nodes list`); null when it held no result. */
export function keptSpoolOf(spool: NodeRow["spool"]): Worker["spool"] {
  if (!spool || spool.count === 0) {
    return null;
  }
  return { results: spool.count, bytes: spool.bytes, cap_bytes: spool.cap };
}

/** One worker of `nodes list` (or `nodes status`), with what its jobs and its last report say. The facts are those of
 * its last good ready report, as of `last_ready_at`: current only while it answers. */
export function workerOf(node: NodeRow, jobs: readonly JobRow[], report: ReadyReport | null = null): Worker {
  const state = workerState(node);
  const answered = report ?? node.report ?? null;
  const kept = node.facts ?? null;
  const open = jobs.filter((job) => job.worker_id === node.id && OPEN_STATES.includes(job.state));
  const silent = open.filter((job) => job.dispatch?.unverifiable_since || job.health === "unverifiable");
  const range = answered?.protocol_range ? { min: answered.protocol_range[0], max: answered.protocol_range[1] } : null;
  return {
    id: node.id,
    name: node.name,
    url: node.url.replace(/^https?:\/\//, ""),
    state,
    reason: reasonOf(node, state),
    last_verified: node.verified,
    facts: {
      version: answered?.version ?? kept?.version ?? node.version,
      protocol: range ?? kept?.protocol ?? (node.protocol > 0 ? { min: node.protocol, max: node.protocol } : null),
      os: kept?.os ?? node.os ?? null,
      datasets: answered?.datasets ? answered.datasets.length : (kept?.datasets ?? null),
      plugins: answered?.plugins ? answered.plugins.length : (kept?.plugins ?? null),
    },
    facts_current: answered !== null ? state === "connected" : (node.facts_current ?? state === "connected"),
    facts_at: node.last_ready_at ?? null,
    reconnect: state === "reconnecting" ? reconnectOf(node.reason) : null,
    load: state === "connected" ? { running: open.length, capacity: node.capacity ?? null } : null,
    scope: "worker",
    fingerprint: colonGroups(node.fingerprint),
    paired_at: node.added,
    paired_by: null,
    revoked_at: node.revoked_at,
    revoked_by: null,
    skew: skewOf(node, state),
    spool: answered ? spoolOf(answered) : keptSpoolOf(node.spool),
    missed: Math.max(0, ...silent.map((job) => job.dispatch?.missed ?? 0)),
    unverifiable_jobs: silent.length,
    accepts_commands: answered?.accepts ? answered.accepts.includes(COMMAND_JOB) : null,
    not_ready: answered && !answered.ready ? answered.reasons : [],
    unconfirmed_stops: open.filter((job) => job.dispatch?.stop === "stop_unknown").length,
  };
}

/** This machine, from `nodes list` (its node id) and `nodes ready` without a node (its own report). */
export function mainOf(nodeId: string, report: ReadyReport | null, jobs: readonly JobRow[], url: string): MainNode {
  const range = report?.protocol_range ?? [report?.protocol ?? 0, report?.protocol ?? 0];
  return {
    id: nodeId,
    name: report?.name ?? "This main",
    url,
    version: report?.version ?? NOT_AVAILABLE,
    protocol: { min: range[0], max: range[1] },
    os: NOT_AVAILABLE,
    accepts: { min: String(range[0]), max: String(range[1]) },
    datasets: report?.datasets?.length ?? 0,
    plugins: report?.plugins?.length ?? 0,
    load: { running: jobs.filter((job) => job.target === MAIN_TARGET && job.state === "running").length, capacity: null },
  };
}

/** -1, 0 or 1: dotted versions by their numbers, then as text. */
export function compareVersions(a: string, b: string): number {
  const left = a.split(/[.+-]/);
  const right = b.split(/[.+-]/);
  for (let index = 0; index < Math.max(left.length, right.length); index += 1) {
    const x = left[index] ?? "0";
    const y = right[index] ?? "0";
    const nx = Number(x);
    const ny = Number(y);
    const order = Number.isNaN(nx) || Number.isNaN(ny) ? x.localeCompare(y) : nx - ny;
    if (order !== 0) {
      return order < 0 ? -1 : 1;
    }
  }
  return 0;
}

/** The command a person runs at the worker's own console: a main never installs a plugin on a worker. */
export function installCommand(name: string): string {
  return `vth plugins install ${name}`;
}

/** The tier a row carries; undefined for none, or for one this page does not know. */
const tierOfRow = (tier: string | undefined): ReadyPlugin["tier"] => (tier === "official" || tier === "community" ? tier : undefined);

/** What a worker has ready, compared with the main, the source of truth. `current` false: the worker did not answer and
 * this is what it last said. */
export function readyOf(workerId: string, worker: ReadyReport | null, main: ReadyReport | null, checkedAt: string, current: boolean): WorkerReady {
  const have = new Map((worker?.datasets ?? []).map((one) => [one.id, one]));
  const datasets: ReadyDataset[] = (main?.datasets ?? []).map((one) => {
    const found = have.get(one.id);
    return {
      id: one.id,
      hash: found ? found.fingerprint : null,
      main_hash: one.fingerprint,
      size_bytes: one.size_bytes,
      match: !found ? "missing" : found.fingerprint === one.fingerprint ? "matches" : "differs",
    };
  });
  const installed = new Map((worker?.plugins ?? []).map((one) => [one.name.toLowerCase(), one]));
  const plugins: ReadyPlugin[] = (main?.plugins ?? []).map((one) => {
    const found = installed.get(one.name.toLowerCase());
    const order = found ? compareVersions(found.version, one.version) : 0;
    const match: PluginMatch = !found ? "missing" : order === 0 ? "matches" : order < 0 ? "older" : "newer";
    return { id: one.name, display: one.display, tier: tierOfRow(one.tier), version: found?.version ?? null, main_version: one.version, match, install: match === "matches" ? null : installCommand(one.name) };
  });
  return { worker_id: workerId, checked_at: checkedAt, current, datasets, plugins, spool: spoolOf(worker), accepts_commands: worker?.accepts ? worker.accepts.includes(COMMAND_JOB) : null };
}

const isJobState = (value: string): value is JobState => (JOB_STATES as readonly string[]).includes(value);

/** The rule a placement reason names (`services/dispatch/placement.py`). */
export function ruleOf(reason: string): PlacementRule {
  if (reason.startsWith("named by you") || reason === "main: named by you") {
    return "named";
  }
  if (reason.startsWith("only ready worker")) {
    return "only_ready";
  }
  return "main_fallback";
}

export function placementOf(row: Pick<JobRow, "placement" | "target" | "worker_id">): Placement {
  const rule = ruleOf(row.placement);
  const target = row.worker_id ?? row.target ?? MAIN_TARGET;
  return { asked: rule === "named" ? target : "auto", rule, target, reason: row.placement };
}

/** The retries of a job, oldest first, ending with `row`: each retry is its own job that names the one before. */
export function chainOf(row: JobRow, all: readonly JobRow[]): JobRow[] {
  const byId = new Map(all.map((one) => [one.id, one]));
  const chain = [row];
  let at = row.retry_of ? byId.get(row.retry_of) : undefined;
  while (at && chain.length < 50 && !chain.includes(at)) {
    chain.unshift(at);
    at = at.retry_of ? byId.get(at.retry_of) : undefined;
  }
  return chain;
}

function attemptOf(row: JobRow, n: number): Attempt {
  return {
    n,
    worker_id: row.worker_id ?? (row.target || MAIN_TARGET),
    started_at: row.started ?? row.created,
    ended_at: row.finished,
    state: isJobState(row.state) ? row.state : "failed",
    reason: row.error ? (row.error.message ?? row.error.code) : null,
  };
}

/** Whether a cancel waits for its answer: a worker's job by what its worker said (DIST-08), a job of the main while the
 * request is not yet seen. */
function stopOf(row: JobRow, state: JobState): Job["stop"] {
  if (state !== "running") {
    return null;
  }
  if (row.dispatch) {
    return row.dispatch.stop === "stop_unknown" ? "stop_unknown" : null;
  }
  return row.cancel_requested ? "stop_unknown" : null;
}

/** One job of the registry, with what the main cannot confirm about it on a worker. */
export function jobOf(row: JobRow, chain: readonly JobRow[] = [row]): Job {
  const state: JobState = isJobState(row.state) ? row.state : "failed";
  const first = Math.max(1, row.attempts - chain.length + 1);
  const facts = row.dispatch ?? null;
  const silent = state === "running" && row.worker_id !== null && (facts?.unverifiable_since || row.health === "unverifiable");
  return {
    id: row.id,
    command: row.argv ? row.argv.join(" ") : row.command,
    kind: jobKindOf(row.command),
    worker_id: state === "queued" ? row.worker_id : (row.worker_id ?? (row.target || MAIN_TARGET)),
    state,
    stop: stopOf(row, state),
    placement: placementOf(row),
    request_id: row.request_id ?? NOT_AVAILABLE,
    attempts: chain.map((one, index) => attemptOf(one, first + index)),
    result_ref: row.result_ref,
    created_at: row.created,
    started_at: row.started,
    ended_at: row.finished,
    unverifiable_since: silent ? (facts?.unverifiable_since ?? row.heartbeat ?? row.started) : null,
    result_state: facts?.result_state ?? null,
  };
}

/** The most starts the main makes of a job on its worker (`job_log.MAX_STARTS`). */
export const MAX_STARTS = 3;

/** The starts of a job placed on a worker; null for a job of the main, which is never started again. */
export function startsOf(row: Pick<JobRow, "worker_id" | "starts" | "failed_starts">): JobDetail["starts"] {
  if (row.worker_id === null || row.starts === undefined) {
    return null;
  }
  return { count: row.starts, failed: row.failed_starts ?? 0, max: MAX_STARTS };
}

/** The error's last lines: the log lines marked as errors, at most the last 5. */
function lastErrorLines(row: JobRow): string[] {
  return (row.log ?? []).filter((line) => line.error).slice(-5).map((line) => line.text);
}

/** The page of one job, with what `jobs show --log` adds: its log tail, the result's hash and import time, its starts. */
export function detailOf(
  row: JobRow,
  chain: readonly JobRow[],
  worker: Worker | null,
  mainName: string,
  viewed: ViewedFrom,
  names: Record<string, string>,
): JobDetail {
  const job = jobOf(row, chain);
  return {
    job,
    worker,
    main_name: mainName,
    attempt_names: names,
    heartbeat_at: row.heartbeat,
    heartbeat_window_s: row.worker_id ? LOST_SECONDS : STALE_SECONDS,
    result: row.result_ref
      ? { run_id: row.result_ref, hash: row.result_sha256 ?? NOT_AVAILABLE, hash_ok: Boolean(row.result_sha256), imported_at: row.imported_at ?? row.finished ?? row.created }
      : null,
    error: row.error ? { message: row.error.message ? `${row.error.code}: ${row.error.message}` : row.error.code, last_lines: lastErrorLines(row) } : null,
    log: (row.log ?? []).map((line) => ({ at: line.at, text: line.text, error: line.error })),
    starts: startsOf(row),
    retryable: viewed.from === "main" && RETRYABLE.has(row.command) && row.argv !== null,
    viewed_from: viewed,
    missed: row.dispatch?.missed ?? 0,
    spooled: row.dispatch?.result_state === "waiting" ? row.dispatch.spooled : null,
    import_failure: row.dispatch?.result_state === "import_failed" ? row.dispatch.import_failure : null,
  };
}

// -- "Run on" (jobs places) -----------------------------------------------------------------------------------------

/** A setup is one or many backtests; it has no kind of its own. */
const KIND_OF_FORM: Readonly<Record<JobAsk["kind"], JobKind>> = { setup: "backtest", optimize: "optimize", download: "data_download" };

/** The hash of a fingerprint `vt1:HASH`, as a person compares it. */
const hashOf = (fingerprint: string) => fingerprint.slice(fingerprint.indexOf(":") + 1);

function fitOf(row: PlacesWorker): WorkerFit {
  const { missing_dataset: dataset, missing_plugin: plugin } = row;
  return {
    worker_id: row.id,
    checked: row.checked,
    missing_dataset: dataset && { id: dataset.id, hash: hashOf(dataset.fingerprint), size_bytes: dataset.size_bytes, sent: dataset.sent },
    missing_plugin: plugin && { id: plugin.name, version: plugin.version, has: plugin.has, install: installCommand(plugin.name) },
  };
}

/** A worker that answered and cannot take the job for a reason other than a dataset or a plugin (it keeps credentials,
 * or does not run this kind) is drawn as incompatible, with its reasons. */
function placeWorkerOf(row: PlacesWorker): PlaceWorker {
  const { id, name, load } = row;
  const state = workerState({ state: row.state, revoked: false });
  const lacks = row.missing_plugin !== null || row.missing_dataset?.sent === false;
  if (state === "connected" && row.ok === false && !lacks) {
    return { id, name, load, state: "incompatible", reason: row.reasons.join("; ") || "not ready" };
  }
  return { id, name, load, state, reason: row.reason ?? STATE_REASON[state] };
}

/** `jobs places` as "Run on" draws it. */
export function placementOptionsOf(ask: JobAsk, data: PlacesData): PlacementOptions {
  return {
    main_name: data.main.name,
    needs: {
      kind: KIND_OF_FORM[ask.kind],
      datasets: data.needs.datasets.map((one) => ({ id: one.id, hash: hashOf(one.fingerprint), size_bytes: one.size_bytes })),
      plugins: data.needs.plugins.map((one) => ({ id: one.name, version: one.version })),
      needs_login: data.needs.needs_login,
    },
    workers: data.workers.map(placeWorkerOf),
    fits: data.workers.map(fitOf),
    refused: false,
  };
}

/** This seat may not run `jobs places`: the job runs on the main and there is nothing to choose. */
export function refusedOptions(ask: JobAsk, mainName: string): PlacementOptions {
  return { main_name: mainName, needs: { kind: KIND_OF_FORM[ask.kind], datasets: [], plugins: [], needs_login: false }, workers: [], fits: [], refused: true };
}
