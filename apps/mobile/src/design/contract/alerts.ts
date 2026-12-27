import type { IsoTime } from "./common";

// The data of the alerts (Spec 30 section 14, Spec 16 section 18.34, S-37): what happened while nobody
// watched, as a list the PC records and every client reads. Field names and types are the schema's
// (`vt.alerts.list.v1`, `vt.alerts.read.v1`). There is no push in version 1 (D-118): the app asks while
// it is open. Where the design needs something the schema lacks it is marked GAP: and listed in the PR.

/** Every kind of the schema; a test holds this list against it. */
export const ALERT_KINDS = [
  "live_halted",
  "live_session_waiting",
  "live_session_back",
  "live_session_stopped",
  "paper_stopped",
  "paper_paused",
  "needs_sign_in",
  "run_finished",
  "run_failed",
  "examples_done",
] as const;

export type AlertKind = (typeof ALERT_KINDS)[number];

/** `critical` means trading stopped or a session died and a person must act. Shown as a word with an icon. */
export type Severity = "info" | "warning" | "critical";

export interface Alert {
  /** `al_` and the store's sequence number: it rises with each alert and is never reused. */
  id: string;
  kind: AlertKind;
  severity: Severity;
  /** One line, at most 80 characters, that names the object. */
  subject: string;
  /** Plain text, at most 280 characters: what happened and where to act. English, written by the PC. */
  message: string;
  time: IsoTime;
  read: boolean;
  read_at: IsoTime | null;
  /** How many events this alert stands for (1 or more); the list shows `x2` above 1. */
  count: number;
  /** The object's id: an account key, a session id, a run id, or `examples`. */
  ref: string;
  /** The PC address that shows the object; the app maps it to its route. Any other: "Open this on the PC". */
  link: string;
  /** The facts of the kind (Spec 30 section 14.3), so a client can show them as label and value lines. */
  details: Record<string, string | number | null>;
}

/** What a badge needs: `alerts list --limit 0`. */
export interface AlertsCounts {
  /** Unread alerts in the home, whatever the filter. */
  unread: number;
  /** The highest severity among the unread alerts, or null: it colours the badge. */
  worst: Severity | null;
  /** The id of the newest alert, read or not: a client compares it with the last one it saw. */
  newest: string | null;
}

/** `vt.alerts.list.v1`. */
export interface AlertsList extends AlertsCounts {
  /** Alerts that match the filter. */
  total: number;
  /** The `before` of the next page (the last item's id), or null on the last page. */
  next: string | null;
  /** Newest first. */
  items: Alert[];
}

/** `vt.alerts.read.v1`. */
export interface AlertsReadResult extends AlertsCounts {
  marked: number;
}

export interface AlertsQuery {
  /** `--unread`. */
  unread: boolean;
  /** 0 to 200, 50 by default; 0 answers the counts with no items. */
  limit: number;
  /** `--before`: the alerts older than this id. */
  before?: string | null;
}

export interface AlertsApi {
  /** `alerts list`. Rejects with FORBIDDEN_COMMAND when the PC runs a vth without alerts (the bell is hidden). */
  list(query: AlertsQuery, signal?: AbortSignal): Promise<AlertsList>;
  /** `alerts read <id> [--through]`: one alert, or that alert and every older unread one (Mark all read sends
   * the newest id shown). Rejects with ALERT_NOT_FOUND when the id was deleted or replaced by a newer alert. */
  read(id: string, options: { through: boolean }, signal?: AbortSignal): Promise<AlertsReadResult>;
  /** The counts the app learns by polling `alerts list --limit 0` (when it becomes active, every 30 s while
   * active, after every read). The mock pushes them, which stands for the poll's answer. */
  subscribe(onCounts: (counts: AlertsCounts) => void): () => void;
}
