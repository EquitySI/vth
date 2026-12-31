import type { ChangeOffers } from "../../api/plugins";
import type { ErrorView } from "../../design/contract/common";
import { changeFlow, type ChangeFlow, type FlowAction, type Job, type JobCancel } from "./change";

// The state of the Plugins pages that is not the catalog's: the change modal's flow, the changes that run, a pin on
// its way, a problem to show, what was copied, whether Check for updates reads, and what a read found installed.

const PAIRED_KINDS = ["python", "profile", "dataset", "execution-profile"] as const;

/** The offers once the page is paired (`paired`) or no longer is: what the server will say on its next read. */
export function withPairing(offers: ChangeOffers, paired: boolean, expiresAt: string | null): ChangeOffers {
  const kinds = { ...offers.kinds };
  for (const family of PAIRED_KINDS) {
    const offer = kinds[family];
    if (offer === undefined) {
      continue;
    }
    if (paired && offer.changes === "pair") {
      kinds[family] = { changes: "click", reason: null, message: null };
    } else if (!paired && offer.changes === "click") {
      kinds[family] = { changes: "pair", reason: "not_ui_session", message: null };
    }
  }
  return { ...offers, kinds, ui_session: { ...offers.ui_session, paired, expires_at: paired ? expiresAt : null } };
}

export interface Ui {
  flow: ChangeFlow | null;
  jobs: Readonly<Record<string, Job>>;
  pinning: string | null;
  problem: ErrorView | null;
  copied: string | null;
  /** Check for updates is reading the repository. */
  checking: boolean;
  /** The JS plugins a read found installed that the read before did not have (installed in a terminal). */
  refreshed: string[];
}

export type UiAction =
  | { type: "flow"; action: FlowAction }
  | { type: "close" }
  | { type: "job"; job: Job }
  /** What a cancel of the running job `id` (a plugin id) came to; a job that ended keeps how it ended. */
  | { type: "job-cancel"; id: string; cancel: JobCancel }
  | { type: "dismiss-job"; id: string }
  | { type: "pinning"; id: string | null }
  | { type: "problem"; error: ErrorView | null }
  | { type: "copied"; text: string }
  | { type: "checking"; on: boolean }
  | { type: "refreshed"; titles: string[] };

export const INITIAL: Ui = { flow: null, jobs: {}, pinning: null, problem: null, copied: null, checking: false, refreshed: [] };

export function pluginsUi(ui: Ui, action: UiAction): Ui {
  switch (action.type) {
    case "flow":
      return { ...ui, flow: changeFlow(ui.flow, action.action) };
    case "close":
      return { ...ui, flow: null };
    case "job": {
      const flow = ui.flow ? changeFlow(ui.flow, { type: "job", job: action.job }) : null;
      return { ...ui, flow, jobs: { ...ui.jobs, [action.job.request.id]: action.job } };
    }
    case "job-cancel": {
      const job = ui.jobs[action.id];
      return job && job.state === "running" ? pluginsUi(ui, { type: "job", job: { ...job, cancel: action.cancel } }) : ui;
    }
    case "dismiss-job": {
      const { [action.id]: _gone, ...rest } = ui.jobs;
      return { ...ui, jobs: rest };
    }
    case "pinning":
      return { ...ui, pinning: action.id };
    case "problem":
      return { ...ui, problem: action.error };
    case "copied":
      return { ...ui, copied: action.text };
    case "checking":
      return { ...ui, checking: action.on };
    case "refreshed":
      return { ...ui, refreshed: action.titles };
  }
}

