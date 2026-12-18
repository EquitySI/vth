// The detail page of a community entry and the two installs that PLG-05's change dialog does not have (PLG-29): a
// profile (one YAML file) and a dataset (a recipe that starts the download job). Both are two calls like PLG-05's
// `prepare` and `apply`; a JS plugin or a package keeps PLG-05's change (`ChangeReview` in `pluginCatalog.ts`).
//
// A field the accepted plan lacks is marked `GAP:` and raised in the PR text; nothing is invented silently.

import type { ErrorView, IsoTime } from "./common";
import type { CommunityDetail, DatasetRequest } from "./communityCatalog";

/** What the detail page reads of one entry: its files (`entry.json`, `DESCRIPTION.txt`, `CHANGELOG.md`, `assets/`).
 * GAP: the plan lists the entry files, not the call that reads them; this design assumes one read per entry that
 * answers `NOT_FOUND` for an id the repository does not list. */
export interface CommunityDetailApi {
  detail(id: string, signal?: AbortSignal): Promise<CommunityDetail>;
}

/** The two kinds this dialog changes: a profile writes a file, a dataset downloads data. */
export type CommunityKind = "profile" | "dataset";

export type CommunityAction = "install" | "remove";

export interface CommunityRequest {
  kind: CommunityKind;
  action: CommunityAction;
  /** The entry's id (`kimnt93/vn-stock-tight`, `equitysi/vn30-1d`). */
  id: string;
  /** The version to install; null for a remove. */
  version: string | null;
}

/** What `prepare` of a profile answers: the one file that will be written, and nothing else. No code runs. */
export interface ProfileReview {
  kind: "profile";
  action: CommunityAction;
  confirm_id: string;
  expires_at: IsoTime;
  id: string;
  title: string;
  from: string | null;
  to: string | null;
  /** The full 40-character commit; null on a remove. */
  commit: string | null;
  repo: string;
  /** The market id the file installs as: `<market_id>.yaml`. */
  market_id: string;
  /** The profiles folder of this computer and the file name inside it, as the review writes them. */
  folder: string;
  file: string;
  /** The first line of the file: `# installed from <id> <version> <commit>`. */
  first_line: string;
  /** The YAML text of the file, plain text. Null on a remove. */
  yaml: string | null;
  /** GAP: the plan says a profile install "writes one file"; the review lists every path it writes so a person can read it. */
  writes: string[];
  /** A remove deletes only this file. */
  deletes: string[];
}

/** What `prepare` of a dataset answers: the recipe as the downloads it starts, the hosts, and the limits. */
export interface DatasetReview {
  kind: "dataset";
  action: CommunityAction;
  confirm_id: string;
  expires_at: IsoTime;
  id: string;
  title: string;
  from: string | null;
  to: string | null;
  commit: string | null;
  repo: string;
  requests: DatasetRequest[];
  /** Exact `https://host` origins. */
  hosts: string[];
  /** What leaves this computer, in a sentence. */
  sends: string;
  /** At most 4 requests and 200 symbols. */
  limits: { requests: number; symbols: number };
  /** Symbols the recipe names or its groups expand to. */
  symbols: number;
  /** Live feeds are never started by a recipe. */
  live_feed: false;
  /** A remove deletes the entry's record; the downloaded data stays in the datasets. */
  keeps_data: boolean;
}

export type CommunityReview = ProfileReview | DatasetReview;

/** Why `prepare` or `apply` did nothing. GAP: the plan has `FORBIDDEN`; the others are assumed codes of the same shape. */
export type CommunityRefusalCode =
  | "FORBIDDEN"
  | "STALE_REVIEW"
  | "EXPIRED"
  /** A profile whose market id is one of vth's built-in profiles. */
  | "BUILTIN_MARKET_ID"
  /** A file with that market id exists in the profiles folder and did not come from this catalog. */
  | "OTHER_ORIGIN_FILE"
  /** A native package with no prebuilt wheel for this platform. */
  | "NO_WHEEL";

export interface CommunityRefusal {
  code: CommunityRefusalCode;
  message: string;
  reason: string;
}

export type CommunityJobState = "running" | "succeeded" | "failed";

/** The download job a dataset install starts (the existing download job: running, done with rows, failed). */
export interface CommunityJob {
  id: string;
  request: CommunityRequest;
  state: CommunityJobState;
  /** Requests done and planned (at most 4). */
  requests_done: number;
  requests_total: number;
  /** The symbol or group the job is on. */
  label: string | null;
  rows: number;
  /** Failed: the host's message and problem, verbatim. */
  error: ErrorView | null;
  /** Succeeded: what was downloaded. */
  result: { rows: number; symbols: number; files: number } | null;
}

export interface CommunityChangeApi {
  /** Reads the change and what it does; changes nothing. Rejects with a refusal error for an install that cannot work. */
  prepare(request: CommunityRequest, signal?: AbortSignal): Promise<CommunityReview>;
  apply(confirm_id: string, signal?: AbortSignal): Promise<CommunityJob>;
  job(id: string, signal?: AbortSignal): Promise<CommunityJob>;
}
