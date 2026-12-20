import { startJob } from "../../api/jobs";

// Start paper of a saved version: `paper start --strategy NAME@V --feed dataset:ID:follow --max-order-value N`, a job that
// runs the version on the simulated account until it is stopped. No order reaches a venue. The command checks the paper
// gates first and says what it found in an `evidence` event; a refused gate ends the job before it.

export function paperArgv(ref: string, dataset: string, maxOrderValue: string): string[] {
  return ["paper", "start", "--strategy", ref, "--feed", `dataset:${dataset}:follow`, "--max-order-value", maxOrderValue.trim()];
}

export interface PaperHooks {
  /** The gates passed: the session is starting. */
  started: () => void;
  /** It ended before the session started: a gate, the feed or the state file refused it. */
  refused: (message: string) => void;
}

export type StartPaper = (ref: string, dataset: string, maxOrderValue: string, hooks: PaperHooks) => void;

export const startStrategyPaper: StartPaper = (ref, dataset, maxOrderValue, hooks) => {
  let started = false;
  startJob("paper", `paper ${ref}`, paperArgv(ref, dataset, maxOrderValue), {
    meta: { dataset_id: dataset, strategy: ref },
    onEvent: (event) => {
      if (!started && event.event === "evidence") {
        started = true;
        hooks.started();
      }
    },
    onDone: (job) => {
      if (!started && job.state === "failed") {
        hooks.refused(job.error?.message ?? "The session did not start.");
      }
    },
  });
};
