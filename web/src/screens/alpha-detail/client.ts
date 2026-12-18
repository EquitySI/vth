import { alphaShow, alphaSetupArgv, type AlphaShown, type SetupAsk } from "../../api/alphas";
import { stream, type CliEvent } from "../../api/cli";
import { runReturns, type RunReturns } from "../../api/research";
import { runsList } from "../../api/runs";
import { guard } from "../runs/client";
import { pageRunOf, type PageRun } from "./pageModel";

// The alpha page over the commands: `alphas show` for the header, `runs list --alpha` for the runs of the alpha (newest
// first, at most RUNS_READ), `runs series ID --what returns` for the three curves of the latest backtest, and the streamed
// `alphas setup NAME --run` that Run and the Setup tab start. Nothing is computed here or made up.

/** The most runs the page reads; the Runs list has the rest. */
export const RUNS_READ = 200;

export interface AlphaPageData {
  alpha: AlphaShown;
  runs: PageRun[];
  /** How many runs the alpha has in all. */
  total: number;
}

/** What a run of the setup sends while it goes. */
export type SetupRunEvent =
  | { type: "cell"; key: string; cell: Record<string, unknown> }
  | { type: "progress"; percent: number; label: string }
  | { type: "finished" };

/** How a run of the setup ended: its answer, or the refusal with the checks and the trials it names. */
export type SetupRunEnd =
  | { ok: true; data: Record<string, unknown> }
  | { ok: false; code: string; message: string; checks: { id: string; text: string }[]; trials: number | null; needsConfirm: boolean };

/** The runs a finished run of the setup stored. */
export function runIdsOf(data: Record<string, unknown>): string[] {
  const ran = data.run as { runs?: unknown } | undefined;
  return Array.isArray(ran?.runs) ? ran.runs.filter((id): id is string => typeof id === "string") : [];
}

export interface SetupRunHandle {
  cancel: () => void;
  done: Promise<SetupRunEnd>;
}

export interface AlphaPageApi {
  show(name: string, signal?: AbortSignal): Promise<AlphaPageData>;
  returns(id: string, signal?: AbortSignal): Promise<RunReturns>;
  /** `alphas setup NAME ... --run`: the matrix, one cell after another. */
  runSetup(name: string, ask: SetupAsk, confirm: boolean, onEvent: (event: SetupRunEvent) => void): Promise<SetupRunHandle>;
}

function eventOf(event: CliEvent): SetupRunEvent | null {
  if (event.event === "cell" && typeof event.key === "string") {
    return { type: "cell", key: event.key, cell: (event.cell ?? {}) as Record<string, unknown> };
  }
  if (event.event === "progress") {
    return { type: "progress", percent: typeof event.percent === "number" ? event.percent : 0, label: String(event.label ?? "") };
  }
  return event.event === "finished" ? { type: "finished" } : null;
}

function endOf(envelope: { ok: boolean; data?: unknown; error?: { code: string; message: string; details?: Record<string, unknown> } }): SetupRunEnd {
  if (envelope.ok) {
    return { ok: true, data: (envelope.data ?? {}) as Record<string, unknown> };
  }
  const details = envelope.error?.details ?? {};
  const checks = Array.isArray(details.checks) ? (details.checks as { id: string; text: string }[]) : [];
  return {
    ok: false,
    code: envelope.error?.code ?? "ERROR",
    message: envelope.error?.message ?? "The run did not start.",
    checks,
    trials: typeof details.trials === "number" ? details.trials : null,
    needsConfirm: details.needs_confirm === true,
  };
}

export function createAlphaPageApi(): AlphaPageApi {
  return {
    show: (name, signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        const [alpha, page] = await Promise.all([alphaShow(name), runsList({ alpha: name, page_size: RUNS_READ })]);
        return { alpha, runs: page.runs.map(pageRunOf), total: page.total };
      }, "alphas show"),
    returns: (id, signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        return runReturns(id);
      }, "runs series"),
    runSetup: async (name, ask, confirm, onEvent) => {
      const handle = await stream(alphaSetupArgv(name, ask, { confirm }), (event) => {
        const found = eventOf(event);
        if (found) {
          onEvent(found);
        }
      });
      return { cancel: () => handle.cancel(), done: handle.done.then(endOf) };
    },
  };
}
