import type { IsoTime } from "./common";
import type { LastRun, ScheduleStatus } from "./schedules";

// The data of the distributed mode (UX-10): the main, its compute workers, the jobs it places on them and the
// remotes paired to it. The plan is the architect's DIST-00 (vth issue 869): `vth nodes add|list|status|revoke|ready`,
// `vth nodes pair-code` at the worker's console, `vth jobs list|show|cancel|retry`. Field names follow the plan's
// "Contracts that must not drift"; a field the plan does not name is marked GAP and is mock only.
//
// Addresses are `host:port` without a scheme, as the rest of the design writes them. No token is ever in this data:
// the main stores a worker's token and only its fingerprint is shown.

/** The states of a worker as the main sees it. A worker that did not answer is "unchecked", never "missing". */
export const WORKER_STATES = ["checking", "connected", "reconnecting", "offline", "incompatible", "revoked"] as const;
export type WorkerState = (typeof WORKER_STATES)[number];

/** The durable job record's states on the main (DIST-01). */
export const JOB_STATES = ["queued", "placed", "running", "succeeded", "failed", "lost", "cancelled"] as const;
export type JobState = (typeof JOB_STATES)[number];

/** The answer of `vth jobs cancel`: the stop was confirmed, or it was sent and not confirmed (offline is never proof of
 * stopped). */
export type CancelAnswer = "cancelled" | "stop_unknown";

/** The compute kinds a worker may run (the allow-list of dispatchable commands), and `schedule`: the run of a command
 * schedule placed on a worker, which is never retried. Everything else is main only: the
 * job registry also keeps the main's other streamed calls (a chat, a paper start), which are of the kind `other`. */
export const JOB_KINDS = ["backtest", "optimize", "data_download", "alpha_check", "schedule", "other"] as const;
export type JobKind = (typeof JOB_KINDS)[number];

/** Which side of a link must be updated when their versions do not overlap. */
export type SkewSide = "worker" | "main";

/** The scope of a paired link: a compute worker, a laptop operator, a phone. */
export type Scope = "worker" | "operator" | "mobile";

/** Where a remote runs. `worker` is not a remote: it is the platform of a worker link in the device store. */
export type RemotePlatform = "laptop" | "desktop" | "ios" | "android";

/** A version range a side accepts, inclusive: "0.9.0" to "0.9.x". */
export interface VersionRange {
  min: string;
  max: string;
}

/** What the main last verified about a worker. Null is "unverifiable" (it could not be checked), never zero. */
export interface WorkerFacts {
  version: string | null;
  /** The protocol versions the worker speaks. */
  protocol: { min: number; max: number } | null;
  os: string | null;
  datasets: number | null;
  plugins: number | null;
}

export interface WorkerLoad {
  /** Jobs running now. */
  running: number;
  /** How many jobs it runs at once. GAP: no command reports a capacity; null is "not available". */
  capacity: number | null;
}

/** One row of `vth nodes list` and the head of `vth nodes status <id>`. */
export interface Worker {
  /** The node id: distinct per machine; a cloned machine needs its own. */
  id: string;
  name: string;
  /** host:port the main dials. */
  url: string;
  state: WorkerState;
  /** The state in words: "answered 4 s ago", "no answer for 2 days". */
  reason: string;
  /** When the facts were last verified; null when never. */
  last_verified: IsoTime | null;
  facts: WorkerFacts;
  /** Whether the facts are current; false: they are as of `last_verified` and now unverifiable. */
  facts_current: boolean;
  /** Null when it cannot be read (offline, revoked). */
  load: WorkerLoad | null;
  scope: "worker";
  /** The TLS fingerprint pinned at pairing, in colon groups. */
  fingerprint: string;
  paired_at: IsoTime;
  /** GAP: the plan writes audit lines for pairing but names no field for who paired; mock only. */
  paired_by: string | null;
  revoked_at: IsoTime | null;
  /** The device that revoked it (always the main's own console). GAP: from the audit log; mock only. */
  revoked_by: string | null;
  /** Set when the versions do not overlap: which side to update and the range it must reach. */
  skew: { side: SkewSide; needs: VersionRange } | null;
  /** Results the worker finished while the main was away, held in its bounded spool. GAP: DIST-04 names the spool,
   * not its fields. */
  spool: { results: number; bytes: number; cap_bytes: number } | null;
  /** UX-10 W4 (DIST-08): the most answers a job of this worker missed in a row; 0 or left out when it answers. */
  missed?: number | undefined;
  /** Jobs running there that the main cannot confirm now: unverifiable until the window ends and the stop check fails. */
  unverifiable_jobs?: number | undefined;
  /** Cancels sent to it that it did not confirm (`stop_unknown`). */
  unconfirmed_stops?: number | undefined;
  /** Whether it runs command schedules (`vth serve --node --accept-commands`); null while it was not asked. */
  accepts_commands?: boolean | null | undefined;
  /** Why it answered that it takes no job, in its own words; empty when it takes them or was not asked. */
  not_ready?: readonly string[] | undefined;
  /** When the worker gave the facts shown: its last good ready report (`last_ready_at`); null when it never did. */
  facts_at?: IsoTime | null | undefined;
  /** Reconnecting: the try the main's check is at, of how many before the worker is offline. */
  reconnect?: { attempt: number; of: number } | null | undefined;
}

/** This machine, the main. It is first in the list, has the Main badge and cannot be revoked. */
export interface MainNode {
  id: string;
  name: string;
  url: string;
  version: string;
  protocol: { min: number; max: number };
  os: string;
  /** The worker versions this main accepts. */
  accepts: VersionRange;
  datasets: number;
  plugins: number;
  load: WorkerLoad;
}

/** Who looks: the main at its own console (loopback web UI), or a remote (a laptop) that sees the lists read-only. */
export interface ViewedFrom {
  from: "main" | "remote";
  /** The remote's own name, when a remote looks. */
  remote_name: string | null;
  /** Whether the remote reaches the main now; false: what it shows is as of `as_of`. */
  linked: boolean;
  as_of: IsoTime | null;
}

export interface WorkersList {
  main: MainNode;
  workers: Worker[];
  viewed_from: ViewedFrom;
}

// ---- readiness: `vth nodes ready <id>` (DIST-05) ----

export type DatasetMatch = "matches" | "differs" | "missing";
export type PluginMatch = "matches" | "older" | "newer" | "missing";

export interface ReadyDataset {
  id: string;
  /** The content hash on the worker; null when missing. */
  hash: string | null;
  /** The main's hash, the source of truth. */
  main_hash: string;
  /** Size on the main, in bytes (what a pull would send). */
  size_bytes: number;
  match: DatasetMatch;
}

export interface ReadyPlugin {
  /** The name pip knows the package by. */
  id: string;
  /** Its full id (`equitysi.bybit`) and its tier: with both, the page shows its name and its mark. */
  display?: string | undefined;
  tier?: "official" | "community" | undefined;
  /** The version on the worker; null when missing. */
  version: string | null;
  main_version: string;
  match: PluginMatch;
  /** The command to run at the worker's own console (remote install is refused). Null when nothing is needed. */
  install: string | null;
}

export interface WorkerReady {
  worker_id: string;
  /** When the list was read. */
  checked_at: IsoTime;
  /** False: the worker did not answer; the lists are as of `checked_at` and unverifiable now. */
  current: boolean;
  datasets: ReadyDataset[];
  plugins: ReadyPlugin[];
  /** The worker's result spool as it answered now (DIST-08); null when it holds none or did not answer. */
  spool?: Worker["spool"] | undefined;
  /** Whether it runs command schedules, as it answered now; null when it did not say. */
  accepts_commands?: boolean | null | undefined;
}

// ---- jobs: `vth jobs list|show|cancel|retry` (DIST-01, DIST-04) ----

/** Where a job runs: a worker's id, or the main. */
export type Target = string;
export const MAIN_TARGET = "main";

/** The words for a field no command gives yet (a GAP of the contract). */
export const NOT_AVAILABLE = "not available";

/** How the place was chosen. The reason is a line of words on screen, never a hidden choice. */
export type PlacementRule = "named" | "only_ready" | "main_fallback" | "asked";

export interface Placement {
  /** "auto" or a worker the person named. A named worker always wins and is never swapped. */
  asked: "auto" | Target;
  rule: PlacementRule;
  /** Where it was placed. */
  target: Target;
  /** "named by you", "only ready worker", "main: no worker ready", "2 workers ready: chosen by you". */
  reason: string;
}

export interface Attempt {
  /** 1, 2, 3: after 3 failed starts the job stops. */
  n: number;
  worker_id: Target;
  started_at: IsoTime;
  ended_at: IsoTime | null;
  state: JobState;
  reason: string | null;
}

export interface Job {
  id: string;
  /** The argv as typed: "backtest momentum-12 --dataset vnx-1d". */
  command: string;
  kind: JobKind;
  /** Where it runs now (the last attempt's worker); null while queued. */
  worker_id: Target | null;
  state: JobState;
  /** Set when a cancel was sent and not confirmed. */
  stop: "stop_unknown" | null;
  placement: Placement;
  /** Idempotency: a retry of the same request replays the first result. */
  request_id: string;
  attempts: Attempt[];
  /** The imported run's id on the main, once it succeeded. */
  result_ref: string | null;
  created_at: IsoTime;
  started_at: IsoTime | null;
  ended_at: IsoTime | null;
  /** UX-10 W4 (DIST-08): since when its worker does not answer. The job is unverifiable (it may still run there) until
   * the heartbeat window ends and a stop check fails; then it is lost. */
  unverifiable_since?: IsoTime | null | undefined;
  /** What happened to its result: `waiting` it finished on the worker and the result waits in the worker's spool;
   * `import_failed` the result did not match its hash and was not imported. */
  result_state?: "waiting" | "import_failed" | null | undefined;
}

// ---- remotes: the devices paired to the main ----

export interface Remote {
  id: string;
  name: string;
  platform: RemotePlatform;
  scope: Exclude<Scope, "worker">;
  paired_at: IsoTime;
  last_seen: IsoTime;
  revoked: boolean;
  revoked_at: IsoTime | null;
}

// ---- adding a worker: `vth nodes pair-code` at the worker, `vth nodes add <url> --code <code>` at the main ----

/** What the worker answered to Check: its identity, to compare at its console before anything is stored. */
export interface WorkerProbe {
  url: string;
  node_id: string;
  hostname: string;
  version: string;
  os: string;
  /** The TLS fingerprint the worker answered with, in colon groups. */
  fingerprint: string;
  /** Seconds left on the code. */
  code_seconds_left: number;
}

export type AddErrorKind =
  | "CODE_WRONG"
  | "RATE_LIMITED"
  | "CODE_EXPIRED"
  | "UNREACHABLE"
  | "VERSION_SKEW"
  | "ALREADY_PAIRED"
  | "NODE_ID_CLASH"
  | "NOT_AT_CONSOLE"
  /** The worker answered with another certificate than the fingerprint typed: nothing was stored. */
  | "FINGERPRINT_DIFFERS"
  /** The code was used already (`PAIR_CODE_USED`). */
  | "CODE_USED"
  /** Another active worker has the name typed (`NAME_TAKEN`). */
  | "NAME_TAKEN";

export interface AddErrorDetail {
  /** CODE_WRONG: tries left before the rate limit. */
  attempts_left?: number;
  /** RATE_LIMITED: seconds until a code is taken again. */
  retry_after?: number;
  /** UNREACHABLE: what was tried, in words ("host:port over TLS: connection refused"). */
  tried?: string[];
  /** VERSION_SKEW. */
  side?: SkewSide;
  version?: string;
  needs?: VersionRange;
  /** ALREADY_PAIRED, NODE_ID_CLASH: the worker it matches. */
  worker?: string;
  /** FINGERPRINT_DIFFERS: the fingerprint that answered, in colon groups. */
  seen?: string;
}

/** A refusal of Check or Add, with the server's words. */
export class AddWorkerError extends Error {
  readonly kind: AddErrorKind;
  readonly detail: AddErrorDetail;
  constructor(kind: AddErrorKind, message: string, detail: AddErrorDetail = {}) {
    super(message);
    this.name = "AddWorkerError";
    this.kind = kind;
    this.detail = detail;
  }
}

export interface AddWorkerRequest {
  url: string;
  code: string;
  /** The fingerprint the person confirmed; the main pins it. */
  fingerprint: string;
  name: string;
}

export interface RevokeWorkerResult {
  worker_id: string;
  /** Jobs that were running there: unverifiable now, lost after the heartbeat window. */
  unverifiable: string[];
}

export interface WorkersApi {
  /** ["nodes", "list"] */
  list(signal?: AbortSignal): Promise<WorkersList>;
  /** ["nodes", "status", ID] */
  status(id: string, signal?: AbortSignal): Promise<Worker>;
  /** ["nodes", "ready", ID]: also "Check now". */
  ready(id: string, signal?: AbortSignal): Promise<WorkerReady>;
  /** ["jobs", "list", "--worker", ID]: running and recent. */
  jobs(id: string, signal?: AbortSignal): Promise<Job[]>;
  /** ["bots", "schedules", "list"], those that run on this node: a worker's id, or `main`. */
  schedules(id: string, signal?: AbortSignal): Promise<PlacedSchedule[]>;
  /** ["nodes", "rename", ID, "--name", NAME]: refused with `NAME_TAKEN` when another active worker has it. */
  rename(id: string, name: string, signal?: AbortSignal): Promise<Worker>;
  /** ["nodes", "revoke", ID]: only at the main's own console. */
  revoke(id: string, signal?: AbortSignal): Promise<RevokeWorkerResult>;
  /** Step 2 of Add worker: dial the URL with the code and read the worker's identity. Nothing is stored yet:
   * ["nodes", "add", URL, "--code", CODE, "--fp", FP, "--check"]. An https worker is reached only with the fingerprint
   * typed, so the probe never trusts another certificate. */
  probe(url: string, code: string, fingerprint: string | null, signal?: AbortSignal): Promise<WorkerProbe>;
  /** ["nodes", "add", URL, "--code", CODE, "--fingerprint", FP, "--name", NAME] */
  add(request: AddWorkerRequest, signal?: AbortSignal): Promise<Worker>;
}

export interface JobsApi {
  /** ["jobs", "show", ID] */
  job(id: string, signal?: AbortSignal): Promise<Job>;
  /** ["jobs", "cancel", ID] */
  cancel(id: string, signal?: AbortSignal): Promise<{ job: Job; answer: CancelAnswer }>;
  /** ["jobs", "retry", ID, "--on", TARGET]: a lost compute job, on the same or another worker. */
  retry(id: string, target: "auto" | Target, signal?: AbortSignal): Promise<Job>;
}

// ---- placement on the forms that start compute (UX-10 W2) ----

/** What a job needs on the machine that runs it: placement checks it against the worker's `ready` list. */
export interface JobNeeds {
  kind: JobKind;
  datasets: { id: string; hash: string; size_bytes: number }[];
  plugins: { id: string; version: string }[];
  /** The source needs a broker login (a data download from a broker): it stays on the main, no placement control.
   * GAP: the plan does not say which sources need a login; marked "Example" on screen. */
  needs_login: boolean;
}

/** What `nodes ready` said of one worker against a job's needs. Null fields: nothing is missing of that kind. */
export interface WorkerFit {
  worker_id: string;
  /** False: the worker did not answer (reconnecting, just added): unchecked, not asked; never "missing". */
  checked: boolean;
  /** `sent`: the main sends it when the job starts, so the worker may be chosen; false: it is over the limit. */
  missing_dataset: { id: string; hash: string; size_bytes: number; sent: boolean } | null;
  /** The plugin the worker lacks or has older, with the console command that installs it there. */
  missing_plugin: { id: string; version: string; has: string | null; install: string } | null;
}

/** What a form asks the main about a job before it starts (`jobs places`): the command the form starts, its alpha and
 * the dataset that command names. The main answers the needs with their content hashes and versions. */
export interface JobAsk {
  kind: "setup" | "optimize" | "download";
  alpha: string | null;
  /** Null when the start names none. For a download: the dataset it writes. */
  dataset: string | null;
}

/** A worker as "Run on" draws it: `jobs places` gives a form no address, no certificate and no other fact of it. */
export type PlaceWorker = Pick<Worker, "id" | "name" | "state" | "reason" | "load">;

/** What the "Run on" control is built from: `jobs places`, read when a form opens and when what it asks changes. */
export interface PlacementOptions {
  main_name: string;
  needs: JobNeeds;
  workers: PlaceWorker[];
  fits: WorkerFit[];
  /** This seat may not ask where a job runs: it runs on the main, and there is no control. */
  refused: boolean;
}

/** A dataset the main sends to a worker before the job is placed there. GAP: the plan pulls datasets by content hash
 * over the paired channel (DIST-05) but names no command; ["nodes", "send", ID, "--dataset", DS]. */
export interface DatasetSend {
  worker_id: string;
  dataset: string;
  sent_bytes: number;
  total_bytes: number;
  state: "sending" | "done" | "failed";
}

/** The job a form starts once placement says where. `asked` is what the person picked; `choice` the worker they chose
 * when several were ready (kept for this job). */
export interface PlaceRequest {
  command: string;
  needs: JobNeeds;
  /** Where placement put it and why, as the reason line said it. The main checks it again by the same rules. */
  placement: Placement;
}

export interface PlacementApi {
  /** ["nodes", "list"] and ["nodes", "ready", ID] for each worker that answers, against these needs. */
  options(ask: JobAsk, signal?: AbortSignal): Promise<PlacementOptions>;
  /** Send a missing dataset to a worker; `onProgress` gets each step. */
  send(workerId: string, dataset: string, onProgress?: (step: DatasetSend) => void, signal?: AbortSignal): Promise<DatasetSend>;
  /** The form's start with `--on TARGET`: the main writes the job record and answers it (DIST-01, DIST-04). */
  place(request: PlaceRequest, signal?: AbortSignal): Promise<Job>;
}

// ---- the job page (UX-10 W2): what `vth jobs show` adds to the record ----

/** One line of the job's log tail, with its time. */
export interface JobLogLine {
  at: IsoTime;
  text: string;
  error?: boolean | undefined;
}

/** The schedule run a `schedule` job is of, and how it ended there: the run keeps the exit code and the log. */
export interface JobSchedule {
  bot_id: string;
  schedule_id: string;
  schedule_name: string;
  run_id: string;
  exit_code: number | null;
  duration_ms: number;
  has_log: boolean;
  ended: boolean;
}

/** A schedule whose runs go to one node, as the node's page lists it. */
export interface PlacedSchedule {
  bot_id: string;
  bot_name: string;
  id: string;
  name: string;
  /** The registered command; null for an agent task. */
  command: string | null;
  trigger_text: string;
  status: ScheduleStatus;
  next_run_at: IsoTime | null;
  last_run: LastRun | null;
}

export interface JobDetail {
  job: Job;
  /** A `schedule` job only; null when its run could not be read. */
  schedule?: JobSchedule | null | undefined;
  /** The worker it runs on now, as the main last saw it; null on the main or while queued. */
  worker: Worker | null;
  /** The main's name, for the main target. */
  main_name: string;
  /** The name of every machine the job was placed or ran on, so a queued job and a past attempt read by name. */
  attempt_names?: Record<string, string> | undefined;
  /** The last heartbeat from the worker. GAP: DIST-04 names the heartbeat, not its field. */
  heartbeat_at: IsoTime | null;
  /** Seconds without a heartbeat before the job is checked and marked lost. GAP: set in DIST-04. */
  heartbeat_window_s: number;
  /** Succeeded: the import of the result into the main's store with its hash check. */
  result: { run_id: string; hash: string; hash_ok: boolean; imported_at: IsoTime } | null;
  /** How many times the main started it on its worker, how many of those failed, and the most it tries. */
  starts?: { count: number; failed: number; max: number } | null | undefined;
  /** Failed: the error's words and the last lines it wrote. */
  error: { message: string; last_lines: string[] } | null;
  /** The last lines of the job's log. GAP: `jobs show --log`; capped at 200 lines. */
  log: JobLogLine[];
  /** Compute jobs are side-effect free and deterministic: only they may be retried. */
  retryable: boolean;
  viewed_from: ViewedFrom;
  /** UX-10 W4 (DIST-08): answers missed in a row while it is unverifiable. */
  missed?: number | undefined;
  /** Finished on the worker, the result in its spool: when it finished and how big the result is. */
  spooled?: { finished_at: IsoTime; bytes: number } | null | undefined;
  /** The import that failed its hash check: the hash the worker announced, the one the main computed, when. */
  import_failure?: { expected: string; got: string; bytes: number; at: IsoTime } | null | undefined;
}

/** A worker a retry may go to, with what `nodes ready` says about the job's needs there. */
export interface RetryTarget {
  target: Target;
  name: string;
  state: WorkerState | "main";
  /** "ready", or why not, in words: "lacks dataset vnx-1d", "offline", "unchecked: not asked". */
  verdict: string;
  ready: boolean;
}

export interface JobsFilter {
  states: JobState[];
  /** Worker ids, or "main". Empty is all. */
  workers: string[];
}

export interface JobsListAnswer {
  jobs: Job[];
  /** The machines jobs ran on, for the Worker filter. */
  machines: { id: Target; name: string }[];
  viewed_from: ViewedFrom;
}

/** What `jobs list` filters on the main: one state, one worker (a node id or "main"), one kind. */
export interface JobsServerFilter {
  state?: JobState | undefined;
  worker?: Target | undefined;
  kind?: JobKind | undefined;
}

/** `vth jobs list|show|cancel|retry`, as the job pages use it. */
export interface JobsPagesApi {
  /** ["jobs", "list", "--state", S, "--worker", W, "--kind", K]: the filter is sent to the main. */
  list(signal?: AbortSignal, filter?: JobsServerFilter): Promise<JobsListAnswer>;
  /** ["jobs", "show", ID, "--log"] */
  show(id: string, signal?: AbortSignal): Promise<JobDetail>;
  /** ["jobs", "cancel", ID]: `stop_unknown` when the worker did not confirm. */
  cancel(id: string, signal?: AbortSignal): Promise<{ detail: JobDetail; answer: CancelAnswer }>;
  /** ["jobs", "cancel", ID, "--check"]: ask the worker again whether it stopped. GAP: the plan has no check command. */
  checkStop(id: string, signal?: AbortSignal): Promise<{ detail: JobDetail; answer: CancelAnswer }>;
  /** The workers a retry may go to, each with its verdict for this job's needs. */
  retryTargets(id: string, signal?: AbortSignal): Promise<RetryTarget[]>;
  /** ["jobs", "retry", ID, "--on", TARGET]: a new attempt, on the same or another worker. */
  retry(id: string, target: Target, signal?: AbortSignal): Promise<JobDetail>;
  /** ["jobs", "cancel", ID, "--mark-lost"]: stop waiting for a stop that was not confirmed and mark the job lost. A
   * result it sends later is not imported. */
  markLost(id: string, signal?: AbortSignal): Promise<JobDetail>;
  /** ["jobs", "import", ID]: pull the result from the worker again and check its hash. */
  retryImport(id: string, signal?: AbortSignal): Promise<JobDetail>;
}

// ---- how this page reaches its main (UX-10 W4, DIST-08) ----

/** The page's link to its main: answering, reconnecting (the first 10 s), offline. */
export type MainLinkState = "connected" | "reconnecting" | "offline";

export interface MainLink {
  state: MainLinkState;
  main_name: string;
  /** The last answer from the main: what is on screen is as of then. */
  last_contact: IsoTime | null;
  /** When the page last dialed. */
  tried_at: IsoTime | null;
}
