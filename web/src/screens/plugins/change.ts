import { pluginKindOf, reasonOf as refusalReason, type CatalogItem, type CatalogKind, type CatalogTier, type ChangeAction, type ChangeJobState, type ChangeKind, type ChangePrepared, type ChangeStage, type EntryRecipe, type HarnessFacts, type JobDownload, type StoppedItem } from "../../api/plugins";
import type { ErrorView } from "../../design/contract/common";
import { shownName } from "../../design/contract/pluginIds";
import { formatCount, plural } from "../shared/format";
import { compareVersions, familyOf, KIND_LABEL, shortCommit, shownKind } from "./model";
import { pairingStep, type Pairing, type PairingAction } from "./pairing";

// The change modal's data (PLG-15, the PLG-05 design): the title and the main button, what must be ticked before the
// button works, how long a review is good for, the stages of the job, and the modal's reducer. Two steps like the API:
// `prepare` shows the review, and only the main button calls `apply`. A package, a profile or a dataset on a page that
// is not paired yet starts with the pairing box (PLG-45), then goes on to the same review.

/** What the address asks the modal to review: `install:equitysi/system-monitor@1.0.0`, `remove:kimnt93/demo`. */
export interface ChangeAddress {
  action: ChangeAction;
  id: string;
  /** Null for a remove. */
  version: string | null;
}

export function parseChange(text: string | null): ChangeAddress | null {
  const found = /^(install|update|use|remove):([^@]+)(?:@(.+))?$/.exec(text ?? "");
  const action = found?.[1] as ChangeAction | undefined;
  const id = found?.[2];
  const version = found?.[3] ?? null;
  if (!action || !id || (action === "remove") !== (version === null)) {
    return null;
  }
  return { action, id, version };
}

const idPart = (id: string): string => encodeURIComponent(id).replaceAll("%2F", "/");

export const changeText = (change: ChangeAddress): string =>
  `${change.action}:${idPart(change.id)}${change.version === null ? "" : `@${encodeURIComponent(change.version)}`}`;

// ---- the review as the modal reads it ----

/** What may be asked for, in words. */
export const PERMISSION_TEXT: Readonly<Record<string, string>> = {
  "market.read": "Read market data: the datasets you have and their bars",
  "system.read": "Read the numbers of this server: CPU, memory, disks, network and the vth process",
  "usage.read": "Read the token counts and costs of your agent sessions, never the messages",
  "broker.read": "Read your connected broker account, read only: positions, open orders, fills and quotes",
};

export const permissionText = (permission: string): string => PERMISSION_TEXT[permission] ?? permission;

export const CANNOT_DO: readonly string[] = ["Place or cancel orders", "See your accounts or balances", "Read tokens or keys", "Read or write files", "Use the clipboard"];

export const CANNOT_DO_BROKER: readonly string[] = ["Place, cancel or change orders; read passwords, keys or tokens", "Read or write files", "Use the clipboard"];

export const cannotDoOf = (permissions: readonly string[]): readonly string[] => (permissions.includes("broker.read") ? CANNOT_DO_BROKER : CANNOT_DO);

/** Under what a page with `broker.read` cannot do. */
export const BROKER_NOTE = "The account is read through vth, read only. The plugin has no way out: connects to nothing.";

/** A profile: the one file its install writes, and its removal deletes. */
export const WRITES_NOTE = "This is the only file that is written. Nothing else on this computer changes.";
export const REMOVES_NOTE = "Remove deletes only this file. A file you made yourself, or one from another source, is never touched.";

/** The label of a worker plugin's review (Spec 41 section 8.8): it runs in a worker with no page, so it can hold
 *  `system.read` and `usage.read` whatever its owner, and with no `connect` it has no way out. A worker that lists
 *  `connect` may hold neither permission, so it gets no label. Account data is named only when the manifest grants
 *  `broker.read` (an official plugin only, section 8.7). */
export const WORKER_LABEL = "Runs without a page: can read system and usage data and cannot send it anywhere";

export const WORKER_ACCOUNT_LABEL =
  "Runs without a page: can read system and usage data and your connected account, read only, and cannot send it anywhere";

export function workerLabelOf(review: Review): string | null {
  if (review.kind !== "js" || review.runtime !== "worker" || review.connect.length > 0) return null;
  return review.permissions.includes("broker.read") ? WORKER_ACCOUNT_LABEL : WORKER_LABEL;
}

export const OWNER_NOTE = "The owner is the author's GitHub login, checked when the item was merged. It is not a signature.";

const STOPS: Readonly<Record<StoppedItem["kind"], (name: string) => string>> = {
  tab: (name) => `Its tab ${name} in the left bar`,
  connector: (name) => `The connector ${name}`,
  source: (name) => `The data source ${name}`,
  execution: (name) => `The execution algorithm ${name}`,
  harness: (name) => `The chat harness ${name}`,
  market: (name) => `The market profile ${name}: a backtest that names it no longer runs`,
  dataset: (name) => `The dataset ${name} and its bars: a backtest that reads it no longer runs`,
  account: (name) => `The account ${name}: it becomes unavailable`,
  profile: (name) => `The market profile ${name}, which extends it`,
  download: (name) => `New bars of the dataset ${name}, which was downloaded from it`,
  follow: (name) => `The updates of the followed dataset ${name}`,
  alpha: (name) => `The alpha ${name}, which names it`,
  strategy: (name) => `The saved strategy ${name}, which names it`,
  agent: (name) => `The agent ${name}, which chats with it`,
  chat: (name) => `The chat ${name}, which it answers: its messages stay`,
  default: (name) => `The saved chat default, which is ${name}`,
  bot: (name) => `The agent command ${name}, which uses it`,
  schedule: (name) => `The schedule ${name}, which uses it`,
  unread: (name) => `Could not be checked: ${name}`,
};

/** What follows an execution profile: it is not worked in another way when the profile goes. */
const FOLLOWS: Partial<typeof STOPS> = {
  account: (name) => `The account ${name}, which follows it: its next order is refused`,
  strategy: (name) => `The saved strategy ${name}, which follows it: its next order is refused`,
};

/** The most things that the server names in one removal (docs/api/plugins-changes.md). */
export const STOPS_LIMIT = 50;

/** What a remove takes away: a sentence for each thing the server names, else what the kind says in general. A thing of a
 *  kind that this page has no sentence for is named with the server's own word: nothing it names is left out. An account
 *  that the review lists in `accounts` has its own notice below and is not said twice. */
export function stopsOf(review: Pick<Review, "kind"> & Partial<Pick<Review, "stops" | "accounts">>): readonly string[] {
  const said = review.kind === "execution-profile" ? { ...STOPS, ...FOLLOWS } : STOPS;
  const named = (review.stops ?? []).flatMap(({ kind, name }) =>
    kind === "account" && review.accounts?.includes(name) ? [] : [Object.hasOwn(said, kind) ? said[kind](name) : `Also affected: ${kind} ${name}`],
  );
  if (named.length > 0) {
    return named;
  }
  switch (review.kind) {
    case "js":
      return ["Its own tab, and every place that opens it", "Its files in the plugin folder of this PC, every version"];
    case "profile":
      return ["Its market profile in your profiles folder: a backtest that names its market no longer runs"];
    case "dataset":
      return ["The dataset it made, and its bars: a backtest that reads it no longer runs"];
    case "execution-profile":
      return ["Its execution profile on this PC: an order that follows it is refused"];
    default:
      return ["What it adds to vth: its connector, dataset source, execution algorithms or chat harness", "The package in the Python environment of vth"];
  }
}

/** The kind of a review, in words: the item's own when the page knows the item. A package the page does not know (the
 * review names only `python`) is a connector, a dataset, an execution algorithm or a chat harness. */
export function kindText(kind: string, item?: Pick<CatalogItem, "kind"> & Partial<Pick<CatalogItem, "plugin_kind">> | null): string {
  if (item) {
    return KIND_LABEL[pluginKindOf(item)];
  }
  if (kind === "harness" || kind === "execution" || kind === "connector" || kind === "source" || kind === "execution-profile") {
    return KIND_LABEL[shownKind(kind)];
  }
  switch (kind) {
    case "js":
      return KIND_LABEL.page;
    case "profile":
      return KIND_LABEL.profile;
    case "dataset":
      return KIND_LABEL.dataset;
    default:
      return "Connector, dataset, execution algorithm or chat harness";
  }
}

export const RUNS_CODE_BANNER = "This runs code on this computer with your rights";

/** The review of one change, flattened for the modal. */
export interface Review {
  confirm_id: string;
  expires_at: string;
  action: ChangeAction;
  id: string;
  kind: string;
  from: string | null;
  to: string | null;
  commit: string | null;
  repo: string | null;
  yanked: boolean;
  runs_code: boolean;
  files: number;
  bytes: number;
  host_api: number | null;
  /** A JS plugin's runtime from its manifest: `iframe` unless the manifest says `worker`. */
  runtime: "iframe" | "worker";
  permissions: string[];
  connect: string[];
  sends: string;
  credentials: string[];
  /** What the installed version does not have; null when nothing is new. With `compared` false it is all that the version
   * asks for, because the manifest of the installed one is not known. */
  widened: { permissions: string[]; hosts: string[]; credentials: string[]; compared: boolean } | null;
  /** A profile: the market it holds the rules of, and the file it is in the profiles folder. */
  market: string | null;
  file: string | null;
  /** A profile: the whole path of that file, and the text that is written. Null from a server that does not say. */
  path: string | null;
  text: string | null;
  /** A dataset: what it downloads, and how many symbols it lists; null when a request names a group. */
  recipe: EntryRecipe | null;
  symbols: number | null;
  /** A package: the name pip knows it by, the module it imports as, and the contract revision it was built for. */
  distribution: string | null;
  imports_as: string | null;
  contract_revision: number | null;
  /** A chat harness: the programs it starts, the variables it sets for them and the settings it reads. */
  harness: HarnessFacts | null;
  /** A removal: the accounts it makes unavailable, or why the server cannot name them. */
  accounts: string[];
  accounts_error: string | null;
  /** A removal: what stops working, by name; empty when the server names nothing. */
  stops: StoppedItem[];
}

export function reviewOf(prepared: ChangePrepared, action: ChangeAction, id: string): Review {
  const { review } = prepared;
  const manifest: NonNullable<ChangePrepared["review"]["manifest"]> & { runtime?: unknown } = review.manifest ?? {};
  const widened = review.widened;
  const added = widened ? { permissions: [...widened.permissions], hosts: [...widened.hosts], credentials: [...(widened.credentials ?? [])], compared: review.compared !== false } : null;
  const asks = added !== null && added.permissions.length + added.hosts.length + added.credentials.length > 0;
  return {
    confirm_id: prepared.confirm_id,
    expires_at: prepared.expires_at,
    action,
    id: review.name || id,
    kind: review.kind,
    from: review.from_version,
    to: review.to_version,
    commit: review.commit,
    repo: review.source_url,
    yanked: review.yanked,
    runs_code: review.runs_code,
    files: review.files,
    bytes: review.size_bytes,
    host_api: typeof manifest.host_api === "number" ? manifest.host_api : null,
    runtime: manifest.runtime === "worker" ? "worker" : "iframe",
    permissions: manifest.permissions ?? [],
    connect: manifest.connect ?? manifest.hosts ?? [],
    sends: manifest.sends ?? "",
    credentials: manifest.credentials ?? [],
    // What an update adds over the installed version; a first install has nothing to widen.
    widened: review.from_version !== null && asks ? added : null,
    market: typeof manifest.market_id === "string" ? manifest.market_id : null,
    file: typeof manifest.file === "string" ? manifest.file : null,
    path: manifest.path ?? null,
    text: manifest.text ?? null,
    recipe: manifest.recipe ?? null,
    symbols: manifest.symbols ?? null,
    distribution: review.distribution ?? null,
    imports_as: review.imports_as ?? null,
    contract_revision: review.contract_revision ?? null,
    harness: manifest.harness ?? null,
    accounts: review.accounts ?? [],
    accounts_error: review.accounts_error ?? null,
    stops: review.stops ?? [],
  };
}

/** Bytes as a person reads them. */
export function sizeText(bytes: number): string {
  if (bytes >= 1024 * 1024) {
    const mb = bytes / (1024 * 1024);
    return `${Number.isInteger(mb) ? mb : mb.toFixed(1)} MB`;
  }
  return `${formatCount(Math.max(1, Math.round(bytes / 1024)))} KB`;
}

export function versionText(review: Review): string {
  if (review.action === "remove") {
    return review.from ?? "";
  }
  return review.from !== null && review.from !== review.to ? `${review.from} to ${review.to ?? ""}` : (review.to ?? "");
}

/** `tier` names the plugin (`shownName`): the catalog item's, or null while the item is not known. */
type Subject = { action: ChangeAction; id: string; /** A dataset is downloaded, not installed. */ kind?: string | null | undefined; tier: CatalogTier | null; from?: string | null | undefined; version?: string | null | undefined };

/** Whether the change goes to an older version than the installed one, whichever call makes it. */
const isBack = (action: ChangeAction, from: string | null | undefined, to: string | null | undefined): boolean =>
  action !== "remove" && Boolean(from) && Boolean(to) && compareVersions(to!, from!) < 0;

export function titleOf({ action, id, kind, tier, from, version }: Subject): string {
  const name = shownName(id, tier);
  if (isBack(action, from, version)) {
    return `Roll back ${name} ${from} to ${version}`;
  }
  switch (action) {
    case "install":
      return `${kind === "dataset" ? "Download" : "Install"} ${name} ${version ?? ""}`.trim();
    case "update":
      return from ? `Update ${name} ${from} to ${version ?? ""}`.trim() : `Update ${name} to ${version ?? ""}`.trim();
    case "use":
      return `Use ${name} ${version ?? ""}`.trim();
    case "remove":
      return `Remove ${name}`;
  }
}

export const reviewTitle = (review: Review, tier: CatalogTier | null): string =>
  titleOf({ action: review.action, id: review.id, kind: review.kind, tier, from: review.from, version: review.to });

/** The main button: `Install system-monitor 1.0.0 (3f9a7c1)`. A remove names no commit. */
export function mainLabel(review: Review, tier: CatalogTier | null): string {
  const name = shownName(review.id, tier);
  const commit = review.commit === null ? "" : ` (${shortCommit(review.commit)})`;
  if (isBack(review.action, review.from, review.to)) {
    return `Roll back ${name} to ${review.to}${commit}`;
  }
  switch (review.action) {
    case "install":
      return `${review.kind === "dataset" ? "Download" : "Install"} ${name} ${review.to ?? ""}${commit}`;
    case "update":
      return `Update ${name} to ${review.to ?? ""}${commit}`;
    case "use":
      return `Use ${name} ${review.to ?? ""}${commit}`;
    case "remove":
      return `Remove ${name}`;
  }
}

export function doneTitle({ action, id, kind, tier, version }: Subject): string {
  const name = shownName(id, tier);
  switch (action) {
    case "install":
      return `${kind === "dataset" ? "Downloaded" : "Installed"} ${name} ${version ?? ""}`.trim();
    case "update":
      return `Updated ${name} to ${version ?? ""}`.trim();
    case "use":
      return `Now using ${name} ${version ?? ""}`.trim();
    case "remove":
      return `Removed ${name}`;
  }
}

// ---- what must be ticked ----

/** `runs_code`: a package runs code with the person's rights. `yanked`: a withdrawn version chosen on purpose.
 * `widened`: a permission, a host or a credential that the installed version does not have, or that cannot be compared (its
 * own second box, the terminal's `--accept-changes`). */
export type Need = "runs_code" | "yanked" | "widened";

export type Ticks = Readonly<Record<Need, boolean>>;

export const NO_TICKS: Ticks = { runs_code: false, yanked: false, widened: false };

export function needsOf(review: Review): Need[] {
  return [
    ...(review.runs_code && review.action !== "remove" ? (["runs_code"] as const) : []),
    ...(review.yanked && review.action !== "remove" ? (["yanked"] as const) : []),
    ...(review.widened ? (["widened"] as const) : []),
  ];
}

export const canApply = (review: Review, ticks: Ticks): boolean => needsOf(review).every((need) => ticks[need]);

export const NEED_TEXT: Record<Need, string> = {
  runs_code: "I understand this package runs code on this computer with my rights",
  yanked: "I chose this withdrawn version on purpose",
  widened: "I accept the added permissions and hosts",
};

/** The words of a box for this review: what is new, or all of it when nothing could be compared. */
export function needText(need: Need, review: Review): string {
  if (need !== "widened" || review.widened === null) {
    return NEED_TEXT[need];
  }
  if (!review.widened.compared) {
    return "I accept all that this version asks for";
  }
  return review.widened.credentials.length > 0 ? "I accept the added permissions, hosts and credentials" : NEED_TEXT.widened;
}

export const WAITING_NOTE = "Tick every box above to turn the button on.";

export function addedText({ permissions, hosts, credentials }: NonNullable<Review["widened"]>): string {
  const parts = ([[permissions, "permission"], [hosts, "host"], [credentials, "credential"]] as const).flatMap(([names, word]) => (names.length > 0 ? [plural(names.length, word)] : []));
  return [parts.slice(0, -1).join(", "), parts.at(-1)].filter(Boolean).join(" and ");
}

// ---- what it reaches ----

/** The sentence about the host list of a package: it is what the author wrote. */
export const LIST_NOTE = "The list is the author's statement; vth does not enforce it.";

/** "Connects to" with no host. Only a page is kept from the network by its sandbox. */
const NO_HOST = {
  js: "Nothing: it cannot reach the internet.",
  python: `It names no host. ${LIST_NOTE}`,
  dataset: "It names no host.",
  profile: "Nothing: it is a file of settings.",
  "execution-profile": "Nothing: it is a file of settings.",
} as const;

/** What to say of the hosts of a kind: `none` in place of an empty list, and `note` under a list. */
export function reachOf(kind: string): { none: string; note: string | null } {
  const family = familyOf(kind as CatalogKind);
  return { none: NO_HOST[family], note: family === "python" ? LIST_NOTE : null };
}

// ---- how long a review is good for ----

export function secondsLeft(review: Pick<Review, "expires_at">, now: Date): number {
  return Math.max(0, Math.ceil((new Date(review.expires_at).getTime() - now.getTime()) / 1000));
}

export const isExpired = (review: Pick<Review, "expires_at">, now: Date): boolean => secondsLeft(review, now) === 0;

export const clockText = (seconds: number): string => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;

// ---- the job ----

export const STAGE_TEXT: Record<ChangeStage, string> = {
  resolve: "Resolve the version and its commit",
  inspect: "Inspect the files and the manifest",
  stage: "Stage the files",
  check: "Check that the package loads",
  install: "Install",
  verify: "Verify what was installed",
};

/** The stages of a JS change: a plugin has no check child. */
export const JS_STAGES: readonly ChangeStage[] = ["resolve", "inspect", "stage", "install", "verify"];

/** The stages of a package install or update: the check child loads the staged package. */
export const PACKAGE_STAGES: readonly ChangeStage[] = ["resolve", "inspect", "stage", "check", "install", "verify"];

const stagesOfKind = (kind: ChangeKind | undefined, action: ChangeAction | undefined): readonly ChangeStage[] =>
  kind === "python" && action !== "remove" ? PACKAGE_STAGES : JS_STAGES;

export type StageState = "waiting" | "running" | "done" | "failed";

/** Whether a cancel can still stop the job: `requested` waits for its next stage, `too_late` once it installs. */
export type JobCancel = "open" | "requested" | "too_late";

/** A change that was applied, as the page follows it. */
export interface Job {
  id: string;
  /** What changes: the stages differ for a package. */
  kind: ChangeKind;
  request: ChangeAddress;
  state: ChangeJobState["state"];
  stage: ChangeStage | null;
  error: string | null;
  /** 0 to 100, and the last lines of its log, as the server reads them. */
  percent?: number | null | undefined;
  log?: readonly string[] | undefined;
  cancel?: JobCancel | undefined;
  /** How far the download of a dataset is, and what it made. */
  download?: JobDownload | null | undefined;
  /** A package that changed: it loads after a restart. */
  restart?: boolean | undefined;
}

export function stagesOf(job: Pick<Job, "state" | "stage"> & Partial<Pick<Job, "kind" | "request">>): { id: ChangeStage; state: StageState }[] {
  const all = stagesOfKind(job.kind, job.request?.action);
  const at = job.stage === null ? -1 : all.indexOf(job.stage);
  return all.map((id, index) => {
    if (job.state === "succeeded") {
      return { id, state: "done" as const };
    }
    if (index < at) {
      return { id, state: "done" as const };
    }
    if (index === at) {
      return { id, state: job.state === "failed" ? ("failed" as const) : ("running" as const) };
    }
    return { id, state: job.state === "running" && at < 0 && index === 0 ? ("running" as const) : ("waiting" as const) };
  });
}

export function stepText(job: Parameters<typeof stagesOf>[0]): string {
  const stages = stagesOf(job);
  const at = stages.findIndex((stage) => stage.state === "running" || stage.state === "failed");
  return `Step ${at >= 0 ? at + 1 : stages.length} of ${stages.length}`;
}

export function stripText(job: Job): string {
  const step = stepText(job).replace("Step", "step");
  const to = job.request.version ?? "";
  switch (job.request.action) {
    case "install":
      return `${job.kind === "dataset" ? "Downloading" : "Installing"} ${to}, ${step}`;
    case "update":
      return `Updating to ${to}, ${step}`;
    case "use":
      return `Switching to ${to}, ${step}`;
    case "remove":
      return `Removing, ${step}`;
  }
}

// ---- a call that did nothing ----

/** Why `apply` did nothing. `expired` and `stale` are fixed by reading the review again, `unpaired` (the 15 minutes
 * of the pairing ended) by pairing again; `forbidden` is not. */
export type RefusalKind = "expired" | "stale" | "unpaired" | "forbidden";

export interface Refusal {
  kind: RefusalKind;
  message: string;
}

const STALE = ["commit_moved", "state_moved", "yanked_not_allowed"];

export function refusalOf(error: ErrorView): Refusal | null {
  if (error.code !== "FORBIDDEN") {
    return null;
  }
  const reason = refusalReason(error);
  const kind: RefusalKind =
    reason === "confirm_expired" ? "expired" : reason === "not_ui_session" ? "unpaired" : reason !== null && STALE.includes(reason) ? "stale" : "forbidden";
  return { kind, message: error.message };
}

/** Why `prepare` will not make this change, however often it is asked (`check_failed`): a title of its own, and only
 * Cancel. Null for a call that failed and may work the next time. */
export function refusedTitle(error: ErrorView, kind: string): string | null {
  if (error.code !== "INVALID" || refusalReason(error) !== "check_failed") {
    return null;
  }
  const word = kind === "js" ? "page" : kind === "profile" ? "profile" : kind === "dataset" ? "dataset" : kind === "execution-profile" ? "execution profile" : "package";
  if (kind === "profile" && error.message.includes("is the id of a built-in profile")) {
    return "This profile cannot be installed: its id is a built-in one";
  }
  if (kind === "profile" && error.message.includes("belongs to the official profile")) {
    return "This profile cannot be installed: its id belongs to an official profile";
  }
  if (kind === "profile" && error.message.includes("the profiles folder already holds")) {
    return "This profile cannot be installed: a file with its id is there already";
  }
  return `This ${word} cannot be changed`;
}

// ---- the modal's state ----

export type ChangePhase =
  | { step: "pairing"; pairing: Pairing }
  | { step: "preparing" }
  | { step: "review"; review: Review; ticks: Ticks }
  | { step: "applying"; review: Review; ticks: Ticks }
  | { step: "job"; review: Review; job: Job }
  | { step: "refused"; review: Review; refusal: Refusal }
  | { step: "error"; error: ErrorView };

export interface ChangeFlow {
  /** The address's change this flow is for (and the attempt): a new one starts a new flow. */
  key: string;
  slow: boolean;
  phase: ChangePhase;
}

export type FlowAction =
  | { type: "start"; key: string }
  /** Start with the pairing box: the page is not paired for this kind. */
  | { type: "pair"; key: string }
  /** A step of the pairing box of the flow `key` (an answer that comes after the flow moved on is dropped). */
  | { type: "pairing"; key: string; action: PairingAction }
  | { type: "slow" }
  | { type: "prepared"; review: Review }
  | { type: "tick"; need: Need; on: boolean }
  | { type: "apply" }
  | { type: "applied"; job: Job }
  | { type: "job"; job: Job }
  | { type: "refused"; refusal: Refusal }
  | { type: "failed"; error: ErrorView };

/** The modal can close unless `apply` is on its way; a running job keeps running in its row. */
export const isDismissible = (flow: ChangeFlow): boolean => flow.phase.step !== "applying";

export function changeFlow(flow: ChangeFlow | null, action: FlowAction): ChangeFlow | null {
  if (action.type === "start") {
    return { key: action.key, slow: false, phase: { step: "preparing" } };
  }
  if (action.type === "pair") {
    return { key: action.key, slow: false, phase: { step: "pairing", pairing: { state: "asking" } } };
  }
  if (flow === null) {
    return null;
  }
  const { phase } = flow;
  switch (action.type) {
    case "pairing":
      return phase.step === "pairing" && flow.key === action.key ? { ...flow, phase: { step: "pairing", pairing: pairingStep(phase.pairing, action.action) } } : flow;
    case "slow":
      return phase.step === "preparing" ? { ...flow, slow: true } : flow;
    case "prepared":
      return phase.step === "preparing" ? { ...flow, slow: false, phase: { step: "review", review: action.review, ticks: NO_TICKS } } : flow;
    case "tick":
      return phase.step === "review" ? { ...flow, phase: { ...phase, ticks: { ...phase.ticks, [action.need]: action.on } } } : flow;
    case "apply":
      return phase.step === "review" && canApply(phase.review, phase.ticks) ? { ...flow, phase: { ...phase, step: "applying" } } : flow;
    case "applied":
      return phase.step === "applying" ? { ...flow, phase: { step: "job", review: phase.review, job: action.job } } : flow;
    case "job":
      return phase.step === "job" && phase.job.id === action.job.id ? { ...flow, phase: { ...phase, job: action.job } } : flow;
    case "refused":
      return phase.step === "applying" ? { ...flow, phase: { step: "refused", review: phase.review, refusal: action.refusal } } : flow;
    case "failed":
      return { ...flow, slow: false, phase: { step: "error", error: action.error } };
  }
}
