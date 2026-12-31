import type { CliEvent } from "../../src/api/cli";
import type { JobFacts, JobRow, NodeRow, PlacesData, PlacesWorker, ReadyReport } from "../../src/api/nodes-types";
import type { RunInfo, ScheduleInfo } from "../../src/api/schedules-types";
import { type Envelope, type Transport, setTransport } from "../../src/api/transport";
import { FIXTURE_BOTS_LIST } from "./bots";

// A main with its workers and jobs, as `vth nodes` and `vth jobs` answer (DIST-01, DIST-04, DIST-05): the fixtures of
// the workers and jobs tests, and a fake transport that answers those commands and records what it was sent.

export const NOW = new Date("2026-12-19T10:00:00Z");
export const MAIN_ID = "n_main00000001";
export const FP = "4f3a91c07b2ed4189a65f03cb147e28d0c1d2e3f405162738495a6b7c8d9eaf0";
export const OTHER_FP = "9".repeat(64);

const at = (seconds: number) => new Date(NOW.getTime() - seconds * 1000).toISOString();

export const GPU: NodeRow = {
  id: "n_gpu0000000001",
  name: "gpu-box",
  url: "https://100.101.102.140:8765",
  fingerprint: FP,
  device_id: "d_aa11bb22cc",
  version: "0.9.4",
  protocol: 1,
  added: at(86_400 * 3),
  checked: at(20),
  verified: at(20),
  state: "connected",
  reason: null,
  revoked: false,
  revoked_at: null,
};
export const LAPTOP: NodeRow = { ...GPU, id: "n_lap0000000002", name: "old-laptop", url: "https://100.101.102.141:8765", state: "unverifiable", reason: "did not answer", checked: at(600), verified: at(3_600) };
export const GONE: NodeRow = { ...GPU, id: "n_gone000000003", name: "spare", url: "https://100.101.102.142:8765", state: "revoked", revoked: true, revoked_at: at(86_400) };

export const DATASET = { id: "vnx-1d", file: "vnx-1d.parquet", size_bytes: 2_400_000, fingerprint: "ab".repeat(32) };

export const MAIN_REPORT: ReadyReport = {
  node_id: MAIN_ID,
  name: "workstation",
  version: "0.9.4",
  protocol: 1,
  protocol_range: [1, 1],
  holds_credentials: true,
  ready: true,
  reasons: [],
  datasets: [DATASET, { id: "btc-1h", size_bytes: 9_000_000, fingerprint: "cd".repeat(32) }],
  plugins: [{ name: "vth-ta-extra", version: "1.2.0", kind: "ta" }],
  accepts: ["backtest", "optimize", "data download"],
};

export const GPU_REPORT: ReadyReport = {
  ...MAIN_REPORT,
  node_id: GPU.id,
  name: "gpu-box",
  holds_credentials: false,
  datasets: [DATASET],
  plugins: [{ name: "vth-ta-extra", version: "1.1.0", kind: "ta" }],
  state: "connected",
};

export function jobRow(partial: Partial<JobRow> & Pick<JobRow, "id">): JobRow {
  return {
    request_id: `r_${partial.id}`,
    command: "backtest",
    argv: ["backtest", "--alpha", "momentum", "--dataset", "vnx-1d"],
    kind: "stream",
    origin: "local",
    caller: "local",
    target: GPU.id,
    worker_id: GPU.id,
    placement: "only ready worker: gpu-box",
    state: "running",
    health: "ok",
    attempts: 1,
    retry_of: null,
    durable: true,
    created: at(120),
    started: at(110),
    finished: null,
    heartbeat: at(5),
    cancel_requested: false,
    error: null,
    result_ref: null,
    result_kept: false,
    events: 12,
    progress: 40,
    ...partial,
  };
}

/** The dispatch block of a worker job the main has nothing more to say about. */
export const NO_FACTS: JobFacts = { stop: null, stop_at: null, unverifiable_since: null, missed: 0, result_state: null, spooled: null, import_failure: null, checked_at: null };

export const RUNNING_JOB = jobRow({ id: "job_run0000001" });
export const DONE_JOB = jobRow({ id: "job_done000002", state: "succeeded", finished: at(30), heartbeat: at(30), result_ref: "r_7f3a", progress: 100 });
export const FAILED_JOB = jobRow({ id: "job_fail000003", state: "failed", finished: at(60), error: { code: "DATA_ERROR", message: "dataset vnx-1d has no bars in the range" } });
export const MAIN_JOB = jobRow({ id: "job_main000004", target: "main", worker_id: null, placement: "main: no worker ready (n_lap0000000002: unverifiable)", state: "succeeded", finished: at(300), result_ref: "r_11aa" });

/** One worker of `jobs places` as the main answers: a connected one fits and lacks nothing, any other was not checked. */
export function placeRow(node: NodeRow, partial: Partial<PlacesWorker> = {}): PlacesWorker {
  const checked = node.state === "connected";
  return {
    id: node.id,
    name: node.name,
    state: node.state,
    reason: checked ? null : "the worker gave no answer the main could check",
    checked,
    ok: checked ? true : null,
    send: [],
    reasons: [],
    load: checked ? { running: 0, capacity: null } : null,
    missing_dataset: null,
    missing_plugin: null,
    ...partial,
  };
}

/** `jobs places`: what the job needs and each worker's answer. */
export function placesData(workers: PlacesWorker[], needs: Partial<PlacesData["needs"]> = {}): PlacesData {
  return { main: { id: MAIN_ID, name: "workstation" }, needs: { kind: "optimize", datasets: [], plugins: [], needs_login: false, ...needs }, workers };
}

/** The dataset and the plugin of the lacks below, as the main names them. */
export const NEEDED = { id: DATASET.id, fingerprint: `vt1:${DATASET.fingerprint}`, size_bytes: DATASET.size_bytes };
export const LACKS_DATASET: Partial<PlacesWorker> = { send: [DATASET.id], missing_dataset: { ...NEEDED, sent: true } };
export const LACKS_LARGE: Partial<PlacesWorker> = { ok: false, reasons: ["dataset vnx-1d is 5120 MiB, over the 4096 MiB a main sends; copy it to the worker by hand"], missing_dataset: { ...NEEDED, sent: false } };
export const LACKS_PLUGIN: Partial<PlacesWorker> = {
  ok: false,
  reasons: ["plugin vth-ta-extra 1.2.0 is not installed on the worker; install it at the worker"],
  missing_plugin: { name: "vth-ta-extra", version: "1.2.0", has: null },
};

export interface Main {
  nodes: NodeRow[];
  jobs: JobRow[];
  reports: Record<string, ReadyReport>;
  /** Every argv sent, in order. */
  sent: string[][];
  /** A command that fails: its first two words, and the CLI's message. */
  failing: Record<string, string>;
  /** The main does not answer: every call fails before it reaches it (DIST-08). */
  down?: boolean;
  /** Workers that do not answer the main: a stop sent to them is not confirmed (DIST-08). */
  silent?: string[];
  /** A command refused with an error code: its first two words, the code and the CLI's message. */
  refusing?: Record<string, { code: string; message: string }>;
  /** The schedules of every agent, and their runs (`bots schedules list` and `runs`). */
  schedules?: ScheduleInfo[];
  scheduleRuns?: RunInfo[];
  /** The page was opened from a paired laptop: the gateway refuses `nodes` commands with 403. */
  remote?: boolean;
  /** Commands the gateway refuses to this seat with 403: their first two words. */
  forbidden?: string[];
  /** What `jobs places` answers; else each worker that is not revoked, by its state. */
  places?: PlacesData;
}

export function main(partial: Partial<Main> = {}): Main {
  return { nodes: [GPU, LAPTOP, GONE], jobs: [RUNNING_JOB, DONE_JOB, FAILED_JOB, MAIN_JOB], reports: { [GPU.id]: GPU_REPORT }, sent: [], failing: {}, ...partial };
}

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

/** What `nodes add --check` answers for the worker at `url`. */
export const PROBE = { node_id: "n_new0000000009", hostname: "render-node", version: "0.9.4", os: "Linux 6.8", code_seconds_left: 240 };

const after = (argv: string[], flag: string) => (argv.includes(flag) ? argv[argv.indexOf(flag) + 1] : undefined);

function answer(state: Main, argv: string[]): Envelope {
  const key = argv.slice(0, 2).join(" ");
  const failing = state.failing[key];
  if (failing) {
    return fail("ERROR", failing);
  }
  const refusing = state.refusing?.[key];
  if (refusing) {
    return fail(refusing.code, refusing.message);
  }
  const id = argv[2];
  switch (key) {
    case "nodes self":
      return ok({ role: "main", node_id: MAIN_ID, name: "workstation", version: "0.9.4", protocol: 1, protocol_range: { min: 1, max: 1 }, os: "Linux 6.8", capacity: 1, workers: state.nodes.filter((node) => !node.revoked).length, mains: 0 });
    case "nodes rename": {
      const name = after(argv, "--name") ?? "";
      const other = state.nodes.find((node) => node.id !== id && !node.revoked && node.name.toLowerCase() === name.toLowerCase());
      if (other) {
        return fail("NAME_TAKEN", `the name '${name}' is taken by worker ${other.id}; choose another`);
      }
      state.nodes = state.nodes.map((node) => (node.id === id ? { ...node, name } : node));
      return ok(state.nodes.find((node) => node.id === id));
    }
    case "nodes list":
      return ok({ node_id: MAIN_ID, items: state.nodes });
    case "nodes status":
      return ok({ items: state.nodes.filter((node) => node.id === id || node.name === id) });
    case "nodes ready": {
      if (id === undefined) {
        return ok(MAIN_REPORT);
      }
      const report = state.reports[id];
      return report ? ok(report) : ok({ node_id: id, ready: false, reasons: ["did not answer"], state: "unverifiable" });
    }
    case "nodes add": {
      if (argv.includes("--check")) {
        return ok({ ...PROBE, url: String(id), fingerprint: after(argv, "--fp") ?? null, stored: false });
      }
      const added: NodeRow = { ...GPU, id: "n_new0000000009", name: after(argv, "--name") ?? "render-node", url: String(id), fingerprint: after(argv, "--fp") ?? null };
      state.nodes = [...state.nodes, added];
      return ok(added);
    }
    case "nodes revoke":
      state.nodes = state.nodes.map((node) => (node.id === id ? { ...node, revoked: true, state: "revoked", revoked_at: NOW.toISOString() } : node));
      return ok({ node_id: id, revoked: true, worker_confirmed: true, jobs_cancelled: 0 });
    case "bots list":
      return ok(FIXTURE_BOTS_LIST);
    case "bots schedules":
      return argv[2] === "list" ? ok({ items: state.schedules ?? [], total: state.schedules?.length ?? 0, scheduler: { enabled: true, running: true } }) : ok({ bot_id: argv.at(-1), schedule_id: null, items: state.scheduleRuns ?? [], total: state.scheduleRuns?.length ?? 0 });
    case "jobs list":
      return ok({ items: state.jobs });
    case "jobs places":
      return ok(state.places ?? placesData(state.nodes.filter((node) => !node.revoked).map((node) => placeRow(node))));
    case "jobs show": {
      const row = state.jobs.find((job) => job.id === id);
      return row ? ok(row) : fail("NOT_FOUND", `job '${id}' not found`);
    }
    case "jobs cancel": {
      const row = state.jobs.find((job) => job.id === id);
      if (argv.includes("--mark-lost")) {
        const error = { code: "MARKED_LOST", message: "marked lost by the person: the worker never confirmed the stop" };
        state.jobs = state.jobs.map((job) => (job.id === id ? { ...job, state: "lost", error, finished: NOW.toISOString(), health: "lost" } : job));
        return ok({ job_id: id, state: "lost", marked_lost: true });
      }
      if (row?.worker_id && state.silent?.includes(row.worker_id)) {
        const facts = { ...NO_FACTS, ...row.dispatch, stop: "stop_unknown" as const, stop_at: NOW.toISOString() };
        state.jobs = state.jobs.map((job) => (job.id === id ? { ...job, cancel_requested: true, dispatch: facts } : job));
        return ok({ job_id: id, state: "running", stop: "stop_unknown", worker_confirmed: false });
      }
      state.jobs = state.jobs.map((job) => (job.id === id ? { ...job, state: "cancelled", cancel_requested: true, finished: NOW.toISOString() } : job));
      return ok({ job_id: id, cancel_requested: true, state: "cancelled" });
    }
    case "jobs import": {
      const row = state.jobs.find((job) => job.id === id);
      if (!row) {
        return fail("NOT_FOUND", `job '${id}' not found`);
      }
      if (row.worker_id && state.silent?.includes(row.worker_id)) {
        return ok({ job_id: id, answer: "unverifiable", message: "the worker did not answer", job: row });
      }
      const done = { ...row, state: "succeeded", finished: NOW.toISOString(), result_ref: "r_imported", dispatch: { ...NO_FACTS, ...row.dispatch, result_state: null, import_failure: null } };
      state.jobs = state.jobs.map((job) => (job.id === id ? done : job));
      return ok({ job_id: id, answer: "imported", message: "imported", job: done });
    }
    default:
      return fail("ERROR", `unexpected ${argv.join(" ")}`);
  }
}

/** Answers `nodes` and `jobs` from `state`; `jobs retry` opens a new job that retries the one named. */
export function installMain(state: Main): void {
  const transport: Transport = {
    async run(argv) {
      const words = argv.map(String);
      if (state.down) {
        throw new TypeError("Failed to fetch");
      }
      if ((state.remote && words[0] === "nodes") || state.forbidden?.includes(words.slice(0, 2).join(" "))) {
        throw new Error("the gateway failed (403)");
      }
      state.sent.push(words);
      return answer(state, words);
    },
    stream(argv, onEvent: (event: CliEvent) => void) {
      const words = argv.map(String);
      state.sent.push(words);
      if (words[0] === "jobs" && words[1] === "retry") {
        const of = words[2] ?? "";
        state.jobs = [jobRow({ id: "job_retry00005", retry_of: of, state: "running" }), ...state.jobs];
      }
      onEvent({ event: "start" } as CliEvent);
      return { cancel() {}, done: new Promise<Envelope>(() => undefined) };
    },
  };
  setTransport(transport);
}

export const sentOf = (state: Main, words: string) => state.sent.filter((argv) => argv.join(" ").startsWith(words));
