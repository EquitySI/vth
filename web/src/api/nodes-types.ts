/** The JSON of `vth nodes` and `vth jobs` (Spec 28 sections 3.1 to 3.3), as the commands write it. */

/** One worker the main keeps: a row of `nodes list` (vt.nodes.list.v1) and of `nodes status` (vt.nodes.status.v1,
 * with `report` when it answered). `state` is connected, unverifiable, incompatible or revoked. */
export interface NodeRow {
  id: string;
  name: string;
  /** `https://HOST:PORT`. */
  url: string;
  /** 64 hex digits; null for a worker over plain http on loopback. */
  fingerprint: string | null;
  device_id: string;
  version: string | null;
  protocol: number;
  added: string;
  checked: string | null;
  verified: string | null;
  state: string;
  reason: string | null;
  revoked: boolean;
  revoked_at: string | null;
  report?: ReadyReport | null | undefined;
  /** When the facts below came: the worker's last good ready report; null when it never answered one. */
  last_ready_at?: string | null | undefined;
  /** The OS and how many jobs it runs at once, as of `last_ready_at`. */
  os?: string | null | undefined;
  capacity?: number | undefined;
  /** What the main keeps of its last good ready report: counts and versions; null when it never answered. */
  facts?: NodeFacts | null | undefined;
  /** Whether the facts are current: false when it did not answer since `last_ready_at`. */
  facts_current?: boolean | undefined;
  /** Its result spool as of `last_ready_at`. */
  spool?: { count: number; bytes: number; cap: number } | null | undefined;
}

export interface NodeFacts {
  version: string | null;
  protocol: { min: number; max: number } | null;
  os: string | null;
  datasets: number;
  plugins: number;
}

/** `nodes add URL --code CODE --fp FP --check` (vt.nodes.add.v1): who answered; nothing was stored. */
export interface NodeProbeData {
  url: string;
  node_id: string;
  hostname: string;
  version: string;
  os: string | null;
  /** 64 hex digits; null over plain http on loopback. */
  fingerprint: string | null;
  code_seconds_left: number;
  stored: false;
}

/** `nodes self` (vt.nodes.self.v1): this home as a node. Only its own console runs it. */
export interface NodeSelfData {
  role: "main" | "worker";
  node_id: string;
  name: string;
  version: string;
  protocol: number;
  protocol_range: { min: number; max: number };
  os: string;
  capacity: number;
  workers: number;
  mains: number;
}

export interface NodesListData {
  /** This main's own node id. */
  node_id: string;
  items: NodeRow[];
}

export interface ReadyDatasetRow {
  id: string;
  file?: string | undefined;
  size_bytes: number;
  /** The content hash. */
  fingerprint: string;
}

export interface ReadyPluginRow {
  name: string;
  version: string;
  kind?: string | undefined;
  /** Its full id (`equitysi.bybit`) and its tier, from a server that sends them. */
  display?: string | undefined;
  tier?: string | undefined;
}

/** `nodes ready` (vt.nodes.ready.v1): this home's report, or a worker's with NODE. */
export interface ReadyReport {
  node_id: string;
  name?: string | undefined;
  version?: string | undefined;
  protocol?: number | undefined;
  protocol_range?: [number, number] | undefined;
  holds_credentials?: boolean | undefined;
  ready: boolean;
  reasons: string[];
  datasets?: ReadyDatasetRow[] | undefined;
  plugins?: ReadyPluginRow[] | undefined;
  /** The job kinds it runs: empty unless it serves with `vth serve --node`. */
  accepts?: string[] | undefined;
  max_dataset_bytes?: number | undefined;
  /** With NODE: the worker's state at this check. */
  state?: string | undefined;
  /** The worker's bounded result spool (DIST-08): counts only. */
  spool?: ReadySpool | undefined;
}

export interface ReadySpool {
  running: number;
  waiting: number;
  kept: number;
  bytes: number;
  cap_bytes: number;
  cap_jobs: number;
  full: boolean;
}

/** What the main knows of a job placed on a worker beyond its state (`dispatch` of `jobs show`, DIST-08). */
export interface JobFacts {
  /** `sent`: the worker answered the stop; `stop_unknown`: it did not. */
  stop: "sent" | "stop_unknown" | null;
  stop_at: string | null;
  unverifiable_since: string | null;
  missed: number;
  result_state: "waiting" | "import_failed" | null;
  spooled: { finished_at: string; bytes: number } | null;
  import_failure: { expected: string; got: string; bytes: number; at: string } | null;
  checked_at: string | null;
}

export interface NodeRevokeData {
  node_id: string;
  revoked: boolean;
  /** Null when it was already revoked; false when the worker did not answer. */
  worker_confirmed: boolean | null;
  jobs_cancelled?: number | undefined;
}

/** One job of the main's registry: `jobs list` items (vt.jobs.list.v1) and `jobs show` (vt.jobs.show.v1). */
export interface JobRow {
  id: string;
  request_id: string | null;
  command: string;
  argv: string[] | null;
  kind: "call" | "stream";
  origin: "local" | "remote";
  caller: string;
  /** `main` or a worker's node id. */
  target: string;
  worker_id: string | null;
  /** The placement reason in words. */
  placement: string;
  state: string;
  /** `ok` or `unverifiable` while running; null otherwise. */
  health: string | null;
  attempts: number;
  retry_of: string | null;
  durable: boolean;
  created: string;
  started: string | null;
  finished: string | null;
  heartbeat: string | null;
  cancel_requested: boolean;
  error: { code: string; message: string | null } | null;
  result_ref: string | null;
  result_kept: boolean;
  events: number;
  progress: number;
  /** Placed on a worker: what the main knows beyond the state (DIST-08); null for a job of the main. */
  dispatch?: JobFacts | null | undefined;
  /** Starts on its worker (UX11-03): a start the worker did not take is tried again, up to 3 starts. */
  starts?: number | undefined;
  failed_starts?: number | undefined;
  start_error?: { code: string; message: string } | null | undefined;
  /** The hash of the result the main checked and imported, and when. */
  result_sha256?: string | null | undefined;
  imported_at?: string | null | undefined;
  /** `jobs show --log`: its last 200 lines, oldest first. */
  log?: { at: string; text: string; error: boolean }[] | undefined;
  /** `jobs show --result`: the envelope it kept. */
  envelope?: { ok: boolean; data?: Record<string, unknown> | undefined; error?: { code: string; message: string } | undefined } | null | undefined;
}

export interface JobCancelData {
  job_id: string;
  cancel_requested?: boolean | undefined;
  state: string;
  /** On a worker: `sent` when it answered the stop, `stop_unknown` when it did not. */
  stop?: "sent" | "stop_unknown" | null | undefined;
  marked_lost?: boolean | undefined;
}

/** `jobs import ID` (vt.jobs.import.v1): what the job's worker answered now. */
export interface JobImportData {
  job_id: string;
  answer: string;
  message: string;
  job: JobRow;
}

export interface JobRetryData {
  job: JobRow;
  retry_of: string;
  result: { ok: boolean };
}

/** One worker of `jobs places`: whether it fits the job, and the first dataset and plugin it lacks. */
export interface PlacesWorker {
  id: string;
  name: string;
  state: string;
  reason: string | null;
  /** False: it gave no answer; `ok` and both lacks are null, never "missing". */
  checked: boolean;
  ok: boolean | null;
  send: string[];
  reasons: string[];
  load: { running: number; capacity: number | null } | null;
  missing_dataset: { id: string; fingerprint: string; size_bytes: number; sent: boolean } | null;
  missing_plugin: { name: string; version: string; has: string | null } | null;
}

/** `vt.jobs.places.v1`: what a job needs and which paired worker has it. */
export interface PlacesData {
  main: { id: string; name: string };
  needs: {
    kind: string;
    datasets: { id: string; fingerprint: string; size_bytes: number }[];
    plugins: { name: string; version: string }[];
    needs_login: boolean;
  };
  workers: PlacesWorker[];
}
