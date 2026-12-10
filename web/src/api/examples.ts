/** The `vth examples` commands (Spec 18 section 8.3): `examples status`, and `examples generate` as a job whose step
 *  lines the screen follows. The job is the shell's too, so it is listed under Jobs while it runs. */
import { ApiError as ViewError, type ErrorView } from "../design/contract/common";
import type { ExamplesApi, ExamplesCreated, ExamplesResult, ExamplesStep, ExamplesView } from "../design/contract/overview";
import { ApiError, flag, run } from "./cli";
import { cancelJob, startJob } from "./jobs";
import type { CliEvent } from "./transport";

/** `vt.examples.status.v1`. */
export interface ExamplesStatus {
  generated: boolean;
  at: string | null;
  done: number;
  failed: number;
  running: boolean;
  guide: string | null;
}

const RETRYABLE = new Set(["NETWORK", "TIMEOUT", "CONNECTOR_RATE_LIMITED"]);

/** A failed command or transport as the screens show it: the message and the problems as the server gave them. */
export function viewOf(error: unknown, command: string | null = null): ErrorView {
  if (error instanceof ApiError) {
    return {
      code: error.kind,
      message: error.message,
      problems: error.problems.map((message) => ({ field: "", message })),
      retryable: RETRYABLE.has(error.kind) || error.status >= 500,
      command,
    };
  }
  return { code: "NETWORK", message: "Cannot reach the PC.", problems: [], retryable: true, command };
}

/** Runs a read and turns what it throws into the design's error, so a card says why it did not load. */
export async function viewed<T>(read: () => Promise<T>, command: string): Promise<T> {
  try {
    return await read();
  } catch (error) {
    throw new ViewError(viewOf(error, command));
  }
}

const noneCreated = (): ExamplesCreated => ({ alphas: [], datasets: [], runs: [], optimizations: [], departments: [], bots: [] });

/** `examples status` as the screen's view: a generate that holds the home's lock is `running`, anything else is the offer. */
export function viewOfStatus(status: ExamplesStatus): ExamplesView {
  return {
    phase: status.running ? "running" : "offer",
    status: { generated: status.generated, at: status.at, done: status.done, failed: status.failed, running: status.running, guide: status.guide },
    steps: [],
    created: null,
    error: null,
    job: null,
  };
}

export const examplesStatus = (): Promise<ExamplesView> => viewed(async () => viewOfStatus(await run<ExamplesStatus>(["examples", "status"])), "examples status");

/** A `vt.examples.step.v1` line. */
export function stepOf(event: CliEvent): ExamplesStep {
  return {
    index: Number(event.index),
    total: Number(event.total),
    label: String(event.label ?? ""),
    state: event.state === "ok" || event.state === "failed" || event.state === "skipped" ? event.state : "running",
    error: event.error && typeof event.error === "object" ? { code: String(event.error.code ?? ""), message: String(event.error.message ?? "") } : null,
  };
}

/** `vt.examples.generate.v1`. */
export function resultOf(data: Record<string, unknown> | null): ExamplesResult {
  const result = (data ?? {}) as Partial<ExamplesResult>;
  return {
    already: result.already ?? false,
    started: result.started ?? "",
    finished: result.finished ?? "",
    done: result.done ?? 0,
    failed: result.failed ?? 0,
    skipped: result.skipped ?? 0,
    steps: result.steps ?? [],
    created: { ...noneCreated(), ...result.created },
    guide: result.guide ?? "EXAMPLES.md",
  };
}

/** `examples generate`, once, as a job: `onStep` gets each step line, the promise the result. It rejects with
 *  EXAMPLES_BUSY while another generate holds the home's lock. */
export const generateExamples: ExamplesApi["generate"] = ({ force, onStart, onStep, signal }) =>
  new Promise((resolve, reject) => {
    let begun = false;
    const begin = () => {
      if (!begun) {
        begun = true;
        onStart();
      }
    };
    const id = startJob("examples", "Generate examples", ["examples", "generate", ...(flag("force", force))], {
      // A refused command (EXAMPLES_BUSY) sends no step, so the screen never shows a run that did not begin.
      onEvent: (event) => {
        if (event.event === "step") {
          begin();
          onStep(stepOf(event));
        }
      },
      onDone: (job) => {
        if (job.state === "succeeded") {
          begin();
          resolve(resultOf(job.result));
        } else if (job.state === "cancelled") {
          reject(new ViewError({ code: "CANCELLED", message: "Generate examples was stopped.", problems: [], retryable: true, command: "examples generate" }));
        } else {
          reject(new ViewError({ code: job.error?.kind ?? "ERROR", message: job.error?.message ?? "The command failed.", problems: [], retryable: job.error?.kind === "TRANSPORT", command: "examples generate" }));
        }
      },
    });
    signal?.addEventListener("abort", () => cancelJob(id), { once: true });
  });

export const examplesApi: ExamplesApi = { status: () => examplesStatus(), generate: generateExamples };
