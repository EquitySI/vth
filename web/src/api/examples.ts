/** The `vth examples` commands (Spec 18 section 8.3): `examples status`, and `examples generate` as a job whose step
 *  lines the screen follows. The job is the shell's too, so it is listed under Jobs while it runs. Then the example fund
 *  (Spec 18 sections 8.6 to 8.9): `list`, `setup` and `undo`, whose job goes on when the page is left or reloaded. */
import { ApiError as ViewError, type ErrorView } from "../design/contract/common";
import type { ExamplesApi, ExamplesCreated, ExamplesResult, ExamplesStep, ExamplesView } from "../design/contract/overview";
import type { ExampleEvent, ExampleFund, ExampleFundApi, ExampleStatus } from "../design/contract/settings";
import { ApiError, flag, run, unwrapEnvelope } from "./cli";
import { cancelJob, startJob } from "./jobs";
import { type CliEvent, type Envelope, httpTransport, REQUESTED_BY, transport } from "./transport";

/** `vt.examples.status.v1`. */
export interface ExamplesStatus {
  generated: boolean;
  at: string | null;
  done: number;
  failed: number;
  running: boolean;
  guide: string | null;
  /** Where the example fund is (Spec 18 section 8.8). */
  fund?: ExampleStatus;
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

// ---- the example fund -----------------------------------------------------------------------------------------------

/** What a remote is told: the gateway refuses every examples command to a paired laptop or phone (Spec 18 section 8.9). */
export const MAIN_CONSOLE_ONLY = "MAIN_CONSOLE_ONLY";

const refusedToRemote = (error: unknown): boolean =>
  (error instanceof ApiError && error.kind === "FORBIDDEN_COMMAND") || (error instanceof Error && /gateway failed \(403\)/.test(error.message));

async function fundCall<T>(call: () => Promise<T>, command: string): Promise<T> {
  return viewed(async () => {
    try {
      return await call();
    } catch (error) {
      throw refusedToRemote(error) ? new ApiError(MAIN_CONSOLE_ONLY, "The example runs only at the main's own console.") : error;
    }
  }, command);
}

/** The lines of a gateway stream, each a JSON event. */
async function* eventsOf(body: ReadableStream<Uint8Array>): AsyncGenerator<CliEvent> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let rest = "";
  for (;;) {
    const { value, done } = await reader.read();
    const lines = (rest + decoder.decode(value, { stream: !done })).split("\n");
    rest = done ? "" : (lines.pop() ?? "");
    for (const line of lines.filter((text) => text.trim() !== "")) {
      yield JSON.parse(line) as CliEvent;
    }
    if (done) {
      return;
    }
  }
}

/** Runs a setup or an undo so that it outlives the page. The gateway stops a stream's command when its client goes away,
 * unless the call is `durable` (Spec 28 section 3.1). In the desktop app the command is the app's own child process. */
async function durableStream(argv: string[], onEvent: (event: CliEvent) => void): Promise<Envelope> {
  const way = await transport();
  if (way !== httpTransport) {
    return way.stream(argv, onEvent).done;
  }
  const response = await fetch("/api/v1/cli/stream", {
    method: "POST",
    credentials: "same-origin",
    headers: { "content-type": "application/json", ...REQUESTED_BY },
    body: JSON.stringify({ argv, stdin: null, durable: true }),
  });
  if (!response.ok || !response.body) {
    throw new Error(`the gateway failed (${response.status})`);
  }
  for await (const event of eventsOf(response.body)) {
    if (event.event === "result" || event.event === "error") {
      return event as unknown as Envelope;
    }
    onEvent(event);
  }
  throw new Error("the command ended without a result");
}

const runFund = (kind: "setup" | "undo") => (onEvent: (event: ExampleEvent) => void) =>
  fundCall(async () => {
    const envelope = await durableStream(["examples", kind], (event) => {
      if (event.event === "step") {
        onEvent(event as unknown as ExampleEvent);
      }
    });
    return unwrapEnvelope(envelope as Envelope<ExampleStatus>);
  }, `examples ${kind}`);

/** `examples list` without the masks the server sends beside a credential: the screens only learn whether it is set. */
const fundOf = (fund: ExampleFund): ExampleFund => ({
  ...fund,
  accounts: fund.accounts.map((account) => ({ ...account, fields: account.fields.map(({ name, label, set }) => ({ name, label, set })) })),
});

export const exampleFundApi: ExampleFundApi = {
  status: () =>
    fundCall(async () => {
      const { fund } = await run<ExamplesStatus>(["examples", "status"]);
      if (!fund) {
        throw new ApiError("ERROR", "This vth does not report the example fund.");
      }
      return fund;
    }, "examples status"),
  list: () => fundCall(async () => fundOf(await run<ExampleFund>(["examples", "list"])), "examples list"),
  setup: runFund("setup"),
  undo: runFund("undo"),
};
