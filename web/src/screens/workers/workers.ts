import type { MainNode, ViewedFrom, Worker, WorkerLoad, WorkerState, WorkersList } from "../../design/contract/workers";
import { WORKER_STATES } from "../../design/contract/workers";
import { formatBytes } from "../datasets/format";
import { compareVersions } from "../../api/nodes-map";
import { formatAgo, plural } from "../shared/format";

// The Workers list (UX-10), pure: its address, its rows (this machine, the main, always first), what each cell says and
// what a viewer may do. A remote sees the same rows read-only: management is only at the main's own console.

export const WORKERS_PATH = "/workers";
export const ADD_WORKER_PATH = "/workers/add";

export function workerAddress(id: string): string {
  return `${WORKERS_PATH}/${encodeURIComponent(id)}`;
}

export function jobAddress(id: string): string {
  return `/jobs/${encodeURIComponent(id)}`;
}

/** The line a remote reads wherever a main-only action would be. */
export const ONLY_AT_MAIN = "Only at the main's own console.";
export const ONLY_AT_MAIN_WHY = "Adding, renaming and revoking workers is done in the main's web UI on the main itself, never from a remote.";

/** What a main is, in one sentence: the shell chip's title and the list's note. */
export const MAIN_IS =
  "The main owns runs, accounts and keys, live trading, schedules and paper, and places backtests and optimizations on workers.";

export const WORKER_IS = "A worker is another computer that runs backtests, optimizations, alpha checks and data downloads for this main; it never holds accounts, keys or live trading.";

// ---- the address ----

export interface WorkersAddress {
  q: string;
  /** The states shown; empty is all. */
  states: WorkerState[];
}

export const NO_FILTER: WorkersAddress = { q: "", states: [] };

const isState = (value: string): value is WorkerState => (WORKER_STATES as readonly string[]).includes(value);

export function readWorkersAddress(query: URLSearchParams): WorkersAddress {
  return {
    q: query.get("q") ?? "",
    states: (query.get("state") ?? "").split(",").filter(isState),
  };
}

/** The list's address; `keep` holds what the prototype keeps in it (who looks: `from=remote`). */
export function writeWorkersAddress(address: WorkersAddress, keep: URLSearchParams = new URLSearchParams()): string {
  const query = new URLSearchParams();
  if (address.q.trim() !== "") {
    query.set("q", address.q.trim());
  }
  if (address.states.length > 0) {
    query.set("state", address.states.join(","));
  }
  for (const [key, value] of keep) {
    query.set(key, value);
  }
  const text = query.toString();
  return text === "" ? WORKERS_PATH : `${WORKERS_PATH}?${text}`;
}

// ---- who may do what ----

export function canManage(viewed: ViewedFrom): boolean {
  return viewed.from === "main";
}

/** Revoke and Rename are for a worker that is not revoked, by the main's own console. */
export function canRevoke(worker: Worker, viewed: ViewedFrom): boolean {
  return canManage(viewed) && worker.state !== "revoked";
}

// ---- rows ----

export type WorkerRow = { kind: "main"; id: string; name: string; main: MainNode } | { kind: "worker"; id: string; name: string; worker: Worker };

/** The main first (it has the Main badge and cannot be revoked), then the workers as listed. */
export function rowsOf(list: WorkersList): WorkerRow[] {
  return [
    { kind: "main", id: list.main.id, name: list.main.name, main: list.main },
    ...list.workers.map((worker): WorkerRow => ({ kind: "worker", id: worker.id, name: worker.name, worker })),
  ];
}

export function matches(row: WorkerRow, address: WorkersAddress): boolean {
  const q = address.q.trim().toLowerCase();
  if (row.kind === "main") {
    // The main has no worker state: a state filter leaves it out, a search finds it by name.
    return address.states.length === 0 && (q === "" || `${row.name} ${row.main.url} main`.toLowerCase().includes(q));
  }
  const worker = row.worker;
  if (address.states.length > 0 && !address.states.includes(worker.state)) {
    return false;
  }
  return q === "" || `${worker.name} ${worker.url} ${worker.facts.version ?? ""} ${worker.facts.os ?? ""}`.toLowerCase().includes(q);
}

export function listed(list: WorkersList, address: WorkersAddress): WorkerRow[] {
  return rowsOf(list).filter((row) => matches(row, address));
}

export function stateCounts(workers: readonly Worker[]): Record<WorkerState, number> {
  const counts = Object.fromEntries(WORKER_STATES.map((state) => [state, 0])) as Record<WorkerState, number>;
  for (const worker of workers) {
    counts[worker.state] += 1;
  }
  return counts;
}

/** "1 main, 6 workers: 2 connected, 1 offline". Revoked workers are counted apart: they no longer work for the main. */
export function metaLine(list: WorkersList): string {
  const counts = stateCounts(list.workers);
  const paired = list.workers.length - counts.revoked;
  const parts = [`1 main, ${plural(paired, "worker")}`];
  const detail = [
    counts.connected > 0 ? `${counts.connected} connected` : "",
    counts.reconnecting > 0 ? `${counts.reconnecting} reconnecting` : "",
    counts.offline > 0 ? `${counts.offline} offline` : "",
    counts.incompatible > 0 ? `${counts.incompatible} incompatible` : "",
    counts.checking > 0 ? `${counts.checking} checking` : "",
  ].filter(Boolean);
  const revoked = counts.revoked > 0 ? `, ${counts.revoked} revoked` : "";
  return detail.length > 0 ? `${parts[0]}: ${detail.join(", ")}${revoked}` : `${parts[0]}${revoked}`;
}

// ---- cells ----

/** The word for a fact that could not be checked now. */
export const UNVERIFIABLE = "unverifiable";
/** A worker that has not answered yet: unchecked, never "missing". */
export const UNCHECKED = "unchecked";

/** Whether the facts of a worker can be read as current. */
export function factsKnown(worker: Worker): boolean {
  return worker.facts_current || worker.state === "incompatible";
}

export function versionText(worker: Worker): string {
  if (worker.facts.version === null) {
    return worker.state === "checking" ? UNCHECKED : UNVERIFIABLE;
  }
  return worker.facts.version;
}

/** "5 datasets, 4 plugins"; facts that are not current say as of when ("…, as of 2 min ago"); none at all is
 * "unchecked" for a worker never checked, else "unverifiable". */
export function readinessText(worker: Worker, now?: Date): string {
  if (worker.facts.datasets === null || worker.facts.plugins === null) {
    return worker.state === "checking" ? UNCHECKED : UNVERIFIABLE;
  }
  const counts = `${plural(worker.facts.datasets, "dataset")}, ${plural(worker.facts.plugins, "plugin")}`;
  if (factsKnown(worker)) {
    return counts;
  }
  const asOf = now ? factsAsOf(worker, now) : null;
  return asOf ? `${counts}, ${asOf}` : UNVERIFIABLE;
}

/** What a cut or unverifiable fact was last: "Last verified 2 days ago: 2 datasets, 2 plugins". */
export function lastSeenFacts(worker: Worker, now: Date): string | undefined {
  const at = worker.facts_at ?? worker.last_verified;
  if (factsKnown(worker) || worker.facts.datasets === null || worker.facts.plugins === null || at === null) {
    return undefined;
  }
  return `As of ${formatAgo(at, now)}, unverifiable now: version ${worker.facts.version ?? UNVERIFIABLE}, ${plural(worker.facts.datasets, "dataset")}, ${plural(worker.facts.plugins, "plugin")}`;
}

export function osText(worker: Worker): string {
  if (worker.facts.os === null) {
    return worker.state === "checking" ? UNCHECKED : UNVERIFIABLE;
  }
  return worker.facts.os;
}

export function loadText(load: WorkerLoad): string {
  return load.capacity === null ? `${load.running} running` : `${load.running} of ${plural(load.capacity, "job")}`;
}

/** Null load: an offline or revoked worker's load is unverifiable; a new one's is unchecked. */
export function loadWord(worker: Worker): string {
  if (worker.load) {
    return loadText(worker.load);
  }
  return worker.state === "checking" ? UNCHECKED : worker.state === "revoked" ? "none" : UNVERIFIABLE;
}

export function lastVerifiedText(iso: string | null, now: Date): string {
  return iso === null ? "never" : formatAgo(iso, now);
}

export function spoolText(spool: NonNullable<Worker["spool"]>): string {
  return `${plural(spool.results, "result")} waiting in its spool (${formatBytes(spool.bytes)} of ${formatBytes(spool.cap_bytes)})`;
}

/** "Update this side: lab-01." or "Update this side: home-pc, the main." */
export function skewText(worker: Worker, mainName: string): string | null {
  if (!worker.skew) {
    return null;
  }
  const side = worker.skew.side === "worker" ? worker.name : `${mainName}, the main`;
  return `Update this side: ${side}.`;
}

/** A version in words, beside the main's: "0.9.3, older than the main's 0.9.4". */
export function versionWords(version: string | null, mainVersion: string): string | null {
  if (version === null) {
    return null;
  }
  if (mainVersion === "" || mainVersion === "not available") {
    return version;
  }
  const order = compareVersions(version, mainVersion);
  return order === 0 ? `${version}, the same as the main` : `${version}, ${order < 0 ? "older" : "newer"} than the main's ${mainVersion}`;
}

/** A range of node protocols in words: "protocol 1", "protocols 1 to 2". */
export function protocolWords(range: { min: number | string; max: number | string }): string {
  return String(range.min) === String(range.max) ? `protocol ${range.min}` : `protocols ${range.min} to ${range.max}`;
}

/** Why the versions do not overlap, in words: what each side speaks and what the other takes. */
export function skewWhy(worker: Worker, main: Pick<MainNode, "name" | "version" | "protocol">): string {
  const speaks = worker.facts.protocol ? protocolWords(worker.facts.protocol) : "a node protocol this main does not take";
  const runs = worker.facts.version ? `vth ${worker.facts.version}, which speaks ${speaks}` : speaks;
  return `${worker.name} runs ${runs}; ${main.name} runs vth ${main.version} and takes ${protocolWords(main.protocol)}. No job is placed on it until they overlap.`;
}

/** The menu of a row: Open, and for the main's own console Rename and Revoke. The main has Open only. */
export function rowVerbs(row: WorkerRow, viewed: ViewedFrom): { id: "rename" | "revoke"; label: string }[] {
  if (row.kind === "main" || !canRevoke(row.worker, viewed)) {
    return [];
  }
  return [
    { id: "rename", label: "Rename" },
    { id: "revoke", label: "Revoke" },
  ];
}

// ---- what the main cannot confirm (UX-10 W4, DIST-08) ----

/** "2 jobs unverifiable": running jobs on a worker that stopped answering; null when there are none. */
export function unverifiableText(worker: Worker): string | null {
  const count = worker.unverifiable_jobs ?? 0;
  return count > 0 ? `${plural(count, "job")} unverifiable` : null;
}

/** Whether a worker's spool is full: it takes no new job. */
export function spoolFull(spool: Worker["spool"]): boolean {
  return spool !== null && spool.bytes >= spool.cap_bytes;
}

export const SPOOL_FULL = "Spool full: the worker takes no new job";

/** The marks of a row, the most pressing first: what needs a look that the state chip does not say. The list draws the
 * first beside the name; the worker's page says them all. The word is the meaning, never the colour alone. */
export function rowFlags(worker: Worker): { label: string; tone: "warning" | "danger" | "info" }[] {
  const flags: { label: string; tone: "warning" | "danger" | "info" }[] = [];
  if (worker.spool && spoolFull(worker.spool)) {
    flags.push({ label: "Spool full", tone: "warning" });
  }
  const stops = worker.unconfirmed_stops ?? 0;
  if (stops > 0) {
    flags.push({ label: stops === 1 ? "1 stop not confirmed" : `${stops} stops not confirmed`, tone: "warning" });
  }
  if (worker.spool && !spoolFull(worker.spool)) {
    flags.push({ label: `${plural(worker.spool.results, "result")} waiting`, tone: "info" });
  }
  return flags;
}

/** The command that updates a side, run at its own console. */
export const UPDATE_COMMAND = "vth update install";

/** The command that gives a cloned machine its own node id, at its own console. */
export const RESET_ID_COMMAND = "vth nodes reset-id";

// ---- facts as of the last check ----

/** "as of 2 min ago": when the facts shown came, or null when they are current or never came. */
export function factsAsOf(worker: Worker, now: Date): string | null {
  if (factsKnown(worker) || worker.state === "revoked") {
    return null;
  }
  const at = worker.facts_at ?? worker.last_verified;
  return at ? `as of ${formatAgo(at, now)}` : null;
}

/** The state chip's words for a reconnect: "Reconnecting (try 2 of 5)". */
export function reconnectText(worker: Worker): string | null {
  return worker.state === "reconnecting" && worker.reconnect ? `try ${worker.reconnect.attempt} of ${worker.reconnect.of}` : null;
}
