import type { AlertKind, Severity } from "./alerts";
import type { IsoTime } from "./common";

// The data of the app's Activity (Spec 30 section 14.14): the alerts and what the agents did or ask, in one list, as the
// computer the app is on tells it.

/** What an agent did, or asks for: a yes to a command, a yes to sharing a skill, a turn that failed or ended. */
export type AgentEventKind = "confirm" | "share" | "failed" | "finished";

interface Happened {
  /** `ev_31` or `al_1047`: each series rises and is never used again. */
  id: string;
  /** One line that names who or what it is about. */
  title: string;
  at: IsoTime;
  read: boolean;
  /** How many times it happened while it was unread. */
  count: number;
}

export interface AgentEvent extends Happened {
  type: "agent";
  kind: AgentEventKind;
  agent_id: string | null;
  /** Its name now; null when the agent is gone or the names did not load. */
  agent: string | null;
  /** The chat it is in, where a question is answered. */
  session: string | null;
  schedule: string | null;
  /** The skill it asks to share, or to delete for everyone. */
  skill: { name: string; action: "add" | "delete" } | null;
  /** Its chat still waits for the answer, also when this was read. */
  asks: boolean;
}

export interface ActivityAlert extends Happened {
  type: "alert";
  kind: AlertKind;
  severity: Severity;
  message: string;
  /** The PC address that shows the object. */
  link: string;
  details: Readonly<Record<string, unknown>>;
}

export type ActivityItem = AgentEvent | ActivityAlert;

export interface ActivityList {
  /** Unread on the whole computer, also what is not listed. */
  unread: number;
  total: number;
  /** Newest first, at most 200. */
  items: ActivityItem[];
  /** The computer runs an older vth: it lists its alerts and not what the agents did. */
  alertsOnly: boolean;
}
