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
  /** `jobs show --result`: the envelope it kept. */
  envelope?: { ok: boolean; data?: Record<string, unknown> | undefined; error?: { code: string; message: string } | undefined } | null | undefined;
}

export interface JobCancelData {
  job_id: string;
  cancel_requested: boolean;
  state: string;
}

export interface JobRetryData {
  job: JobRow;
  retry_of: string;
  result: { ok: boolean };
}
