import { act, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { examplesApi, generateExamples, resultOf, stepOf, viewOfStatus } from "../src/api/examples";
import { dismissJob, startJob, useJobs } from "../src/api/jobs";
import { setTransport, type CliEvent, type Envelope, type Transport } from "../src/api/transport";
import { apiError } from "../src/design/contract/common";
import { EXAMPLE_STEPS, type ExamplesApi, type ExamplesResult, type ExamplesStep } from "../src/design/contract/overview";
import { Examples } from "../src/pages/Examples";
import { GenerateExamples } from "../src/screens/generate-examples/GenerateExamples";
import { createFlowStore, examplesFlow, type ExamplesFlowStore } from "../src/screens/generate-examples/flow";
import { startGenerate } from "../src/screens/generate-examples/useExamples";

// ---- the answers of the commands, as a fixture ----------------------------------------------------------------------

const status = (over: Partial<ExamplesStatusShape> = {}) =>
  viewOfStatus({ generated: false, at: null, done: 0, failed: 0, running: false, guide: null, ...over });
type ExamplesStatusShape = Parameters<typeof viewOfStatus>[0];

const RESULT_DONE: ExamplesResult = {
  already: false,
  started: "2026-12-10T10:00:00Z",
  finished: "2026-12-10T10:03:00Z",
  done: 15,
  failed: 0,
  skipped: 0,
  steps: Array.from({ length: 15 }, (_, at) => ({ index: at + 1, label: `step ${at + 1}`, state: "ok" as const, error: null })),
  created: { alphas: ["demo_momentum"], datasets: ["example_sim"], runs: ["r_1"], optimizations: ["o_1"], departments: ["research"], bots: ["demo-risk"] },
  guide: "EXAMPLES.md",
};

const RESULT_PARTIAL: ExamplesResult = {
  ...RESULT_DONE,
  done: 13,
  failed: 1,
  skipped: 1,
  steps: RESULT_DONE.steps.map((step) =>
    step.index === 12
      ? { ...step, label: "create the bot demo-backtester", state: "failed" as const, error: { code: "TEMPLATE_NOT_FOUND", message: "no bot template 'backtester'" } }
      : step.index === 14
        ? { ...step, state: "skipped" as const }
        : step,
  ),
};

function fakeExamples(over: Partial<ExamplesApi> = {}): ExamplesApi {
  return { status: async () => status(), generate: vi.fn(() => new Promise<ExamplesResult>(() => undefined)), ...over };
}

/** A promise that is settled from outside: a read the test holds back. */
function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}

// Generate examples (Spec 16 section 18.32, Spec 18 section 8): the question, the progress of each step, the result,
// and one job however often the button is pressed.

const NOW = () => "2026-12-10T12:00:00Z";
const step = (index: number, state: ExamplesStep["state"], label = `step ${index}`, error: ExamplesStep["error"] = null): ExamplesStep => ({ index, total: 15, label, state, error });

/** A screen over a fake `ExamplesApi` whose generate the test drives by hand. */
function setup(over: Partial<ExamplesApi> = {}) {
  const run = deferred<ExamplesResult>();
  let hooks!: Parameters<ExamplesApi["generate"]>[0];
  const generate = vi.fn((options: Parameters<ExamplesApi["generate"]>[0]) => {
    hooks = options;
    return run.promise;
  });
  const api = fakeExamples({ generate, ...over });
  const flow = createFlowStore();
  const calls = { open: vi.fn(), jobs: vi.fn(), guide: vi.fn() };
  const view = render(<GenerateExamples api={api} now={NOW} onOpen={calls.open} onShowJobs={calls.jobs} onOpenGuide={calls.guide} flow={flow} />);
  return { api, flow, generate, run, hooks: () => hooks, ...calls, ...view };
}

const confirmation = () => screen.findByRole("dialog", { name: "Generate examples" });

describe("the confirmation", () => {
  it("asks first, lists what it makes and says that nothing leaves the PC", async () => {
    setup();
    const dialog = within(await confirmation());
    expect(dialog.getByText("4 demo alphas: demo_momentum, demo_reversion, demo_trend, demo_blend")).toBeInTheDocument();
    expect(dialog.getByText(/a two-leg example book/)).toBeInTheDocument();
    expect(dialog.getByText(/Nothing leaves this PC; it takes a few minutes/)).toBeInTheDocument();
    expect(dialog.getByRole("button", { name: "Generate" })).toBeInTheDocument();
    expect(dialog.getByRole("button", { name: "Cancel" })).toBeInTheDocument();
  });

  it("Cancel closes it and the screen keeps its offer, which asks again", async () => {
    const { generate } = setup();
    fireEvent.click(within(await confirmation()).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(generate).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Generate examples" }));
    expect(await confirmation()).toBeInTheDocument();
  });

  it("is not asked again when the examples were generated before", async () => {
    setup({ status: async () => status({ generated: true, done: 15, at: "2026-12-10T10:03:00Z", guide: "EXAMPLES.md" }) });
    expect(await screen.findByText("Examples ready")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText(/generated on 10 Dec 2026|generated on/)).toBeInTheDocument();
    expect(screen.getByText("The guide EXAMPLES.md is in your home folder.")).toBeInTheDocument();
  });
});

describe("the press of Generate", () => {
  it("starts one generate and keeps the question open, busy, until the command has begun", async () => {
    const { generate, hooks } = setup();
    const button = within(await confirmation()).getByRole("button", { name: "Generate" });
    button.getBoundingClientRect = () => ({ width: 132 }) as DOMRect;
    fireEvent.click(button);
    expect(generate).toHaveBeenCalledTimes(1);
    expect(generate.mock.calls[0]?.[0]).toMatchObject({ force: false });
    // Working: a spinner, the same width, and no second press.
    expect(button).toHaveAttribute("aria-busy", "true");
    expect(button.style.minWidth).toBe("132px");
    expect(button).toHaveTextContent("Generate");
    fireEvent.click(button);
    expect(generate).toHaveBeenCalledTimes(1);
    // The first step arrives: the command has begun, the question goes and the steps show.
    await act(async () => {
      hooks().onStart();
      hooks().onStep(step(1, "running", "copy the demo alphas"));
    });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(await screen.findByText("Step 1 of 15: copy the demo alphas")).toBeInTheDocument();
  });

  it("starts exactly one job on a double press and on a fast second click", async () => {
    const { generate } = setup();
    const button = within(await confirmation()).getByRole("button", { name: "Generate" });
    // Two clicks in one tick, before anything has rendered, then a third after.
    fireEvent.click(button);
    fireEvent.click(button);
    await act(async () => undefined);
    fireEvent.click(button);
    expect(generate).toHaveBeenCalledTimes(1);
  });

  it("answers a second call while one is on its way with the same one", async () => {
    const flow = createFlowStore();
    const run = deferred<ExamplesResult>();
    const generate = vi.fn(() => run.promise);
    const api = fakeExamples({ generate });
    const first = startGenerate(api, flow, false, () => undefined);
    const second = startGenerate(api, flow, false, () => undefined);
    expect(second).toBe(first);
    expect(generate).toHaveBeenCalledTimes(1);
    await act(async () => run.resolve(RESULT_DONE));
    await first.catch(() => undefined);
    // It has ended: a new press starts a new generate.
    void startGenerate(api, flow, false, () => undefined);
    expect(generate).toHaveBeenCalledTimes(2);
  });

  it("does not let Cancel take the question away while the command is starting", async () => {
    const { generate } = setup();
    const dialog = within(await confirmation());
    fireEvent.click(dialog.getByRole("button", { name: "Generate" }));
    fireEvent.click(dialog.getByRole("button", { name: "Cancel" }));
    expect(screen.getByRole("dialog", { name: "Generate examples" })).toBeInTheDocument();
    expect(generate).toHaveBeenCalledTimes(1);
  });
});

describe("the progress of each step", () => {
  it("shows the step that runs, each step with its state and a progress bar", async () => {
    const { hooks, jobs } = setup();
    fireEvent.click(within(await confirmation()).getByRole("button", { name: "Generate" }));
    await act(async () => {
      hooks().onStart();
      hooks().onStep(step(1, "running", "copy the demo alphas"));
      hooks().onStep(step(1, "ok", "copy the demo alphas"));
      hooks().onStep(step(2, "running", "download the simulated dataset example_sim"));
      hooks().onStep(step(2, "ok", "download the simulated dataset example_sim"));
      hooks().onStep(step(3, "running", "backtest demo_momentum"));
    });
    expect(await screen.findByText("Step 3 of 15: backtest demo_momentum")).toBeInTheDocument();
    const bar = screen.getByRole("progressbar", { name: "Generate examples progress" });
    expect(bar).toHaveAttribute("aria-valuenow", String(Math.round((2 / 15) * 100)));
    const rows = within(screen.getByRole("list", { name: "Example steps" })).getAllByRole("listitem");
    expect(rows).toHaveLength(15);
    expect(rows[0]).toHaveTextContent("Done");
    expect(rows[1]).toHaveTextContent("Done");
    expect(rows[2]).toHaveTextContent("Running");
    expect(rows[2]).toHaveAttribute("aria-current", "step");
    // A step that has not been reported is waiting, under the name the plan gives it.
    expect(rows[3]).toHaveTextContent("Waiting");
    expect(rows[3]).toHaveTextContent("backtest demo_reversion");
    expect(rows[13]).toHaveTextContent("backtest the example book example_hedged");
    // Nothing offers a second generate while it runs, and the jobs list is one press away.
    expect(screen.queryByRole("button", { name: "Generate examples" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show jobs" }));
    expect(jobs).toHaveBeenCalledTimes(1);
  });

  it("ends with Examples ready and links to the runs and the agents", async () => {
    const { hooks, run, open, guide } = setup();
    fireEvent.click(within(await confirmation()).getByRole("button", { name: "Generate" }));
    await act(async () => {
      hooks().onStart();
      run.resolve(RESULT_DONE);
    });
    expect(await screen.findByText("Examples ready")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Open the runs" }));
    fireEvent.click(screen.getByRole("button", { name: "Open the agents" }));
    fireEvent.click(screen.getByRole("button", { name: "Open the guide" }));
    expect(open).toHaveBeenNthCalledWith(1, "/research/runs");
    expect(open).toHaveBeenNthCalledWith(2, "/agents");
    expect(guide).toHaveBeenCalledTimes(1);
    expect(screen.getByText(/All 15 steps are done: 1 alpha, 1 dataset, 1 run, 1 optimization, 1 department, 1 agent/)).toBeInTheDocument();
  });

  it("leaves out Open the guide where the app cannot show a file, and names the file", async () => {
    const run = deferred<ExamplesResult>();
    const api = fakeExamples({ generate: vi.fn(() => run.promise) });
    render(<GenerateExamples api={api} now={NOW} onOpen={vi.fn()} onShowJobs={vi.fn()} flow={createFlowStore()} />);
    fireEvent.click(within(await confirmation()).getByRole("button", { name: "Generate" }));
    await act(async () => run.resolve(RESULT_DONE));
    expect(await screen.findByText("Examples ready")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Open the guide" })).toBeNull();
    expect(screen.getByText("The guide EXAMPLES.md is in your home folder.")).toBeInTheDocument();
  });
});

describe("a partial result", () => {
  it("lists each failed step with its error and runs the failed steps again with --force", async () => {
    const { hooks, run, generate } = setup();
    fireEvent.click(within(await confirmation()).getByRole("button", { name: "Generate" }));
    await act(async () => {
      hooks().onStart();
      run.resolve(RESULT_PARTIAL);
    });
    expect(await screen.findByText("13 of 15 steps done")).toBeInTheDocument();
    const rows = within(screen.getByRole("list", { name: "Example steps" })).getAllByRole("listitem");
    expect(rows[11]).toHaveTextContent("create the bot demo-backtester");
    expect(rows[11]).toHaveTextContent("Failed");
    expect(rows[11]).toHaveTextContent("TEMPLATE_NOT_FOUND: no bot template 'backtester'");
    expect(rows[13]).toHaveTextContent("Skipped");
    expect(screen.getByText(/1 step failed/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Run the failed steps again" }));
    expect(generate).toHaveBeenCalledTimes(2);
    expect(generate.mock.calls[1]?.[0]).toMatchObject({ force: true });
  });
});

describe("an error", () => {
  it("says EXAMPLES_BUSY in its own words and offers the jobs and a new look", async () => {
    const { hooks, jobs } = setup({
      generate: vi.fn(() => Promise.reject(apiError("EXAMPLES_BUSY", "Examples are being generated already."))),
    });
    void hooks;
    fireEvent.click(within(await confirmation()).getByRole("button", { name: "Generate" }));
    expect(await screen.findByText("Examples are being generated already")).toBeInTheDocument();
    expect(screen.getByText(/is running as a job\. Wait for it to end/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show the job" }));
    expect(jobs).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("shows the command's message when it could not start, and Try again runs it again", async () => {
    const generate = vi
      .fn()
      .mockRejectedValueOnce(apiError("CONFIG_ERROR", "Cannot create the examples: the home folder is not writable.", { retryable: true }))
      .mockReturnValue(new Promise(() => undefined));
    setup({ generate });
    fireEvent.click(within(await confirmation()).getByRole("button", { name: "Generate" }));
    expect(await screen.findByText("Examples could not start")).toBeInTheDocument();
    expect(screen.getByText(/the home folder is not writable/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(generate).toHaveBeenCalledTimes(2);
  });

  it("says that examples status did not load, with Try again", async () => {
    let fail = true;
    setup({ status: async () => (fail ? Promise.reject(apiError("FORBIDDEN_COMMAND", "Not allowed here.", { retryable: true })) : status()) });
    expect(await screen.findByText("Examples did not load")).toBeInTheDocument();
    fail = false;
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await confirmation()).toBeInTheDocument();
  });
});

describe("loading and a run that is already going", () => {
  it("draws a loading part with its name while examples status answers", async () => {
    const held = deferred<ReturnType<typeof status>>();
    setup({ status: () => held.promise });
    expect(screen.getByRole("status", { name: "Loading examples" })).toBeInTheDocument();
    await act(async () => held.resolve(status()));
    expect(await confirmation()).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading examples" })).toBeNull();
  });

  it("shows a run that goes on elsewhere, with Generate off", async () => {
    setup({ status: async () => status({ running: true }) });
    expect(await screen.findByText("Generating examples")).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Generate examples progress" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("keeps the run when the screen is left and opened again", async () => {
    const flow: ExamplesFlowStore = createFlowStore();
    const run = deferred<ExamplesResult>();
    let hooks!: Parameters<ExamplesApi["generate"]>[0];
    const api = fakeExamples({ generate: vi.fn((options) => ((hooks = options), run.promise)) });
    const mount = () => render(<GenerateExamples api={api} now={NOW} onOpen={vi.fn()} onShowJobs={vi.fn()} flow={flow} />);
    const first = mount();
    fireEvent.click(within(await confirmation()).getByRole("button", { name: "Generate" }));
    await act(async () => {
      hooks.onStart();
      hooks.onStep(step(1, "ok", "copy the demo alphas"));
      hooks.onStep(step(2, "running", "download the simulated dataset example_sim"));
    });
    first.unmount();
    mount();
    expect(await screen.findByText("Step 2 of 15: download the simulated dataset example_sim")).toBeInTheDocument();
    await act(async () => run.resolve(RESULT_DONE));
    expect(await screen.findByText("Examples ready")).toBeInTheDocument();
  });
});

// ---- the command and the job ----------------------------------------------------------------------------------------

const ok = (data: unknown, schema: string): Envelope => ({ ok: true, schema, data });

/** A transport whose `examples generate` streams the given events and ends with the given envelope. */
function streaming(events: CliEvent[], end: Envelope, argvs: string[][] = []): Transport {
  return {
    async run(argv) {
      argvs.push(argv);
      if (argv[0] === "examples" && argv[1] === "status") return ok({ generated: false, at: null, done: 0, failed: 0, running: false, guide: null }, "vt.examples.status.v1");
      return { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
    },
    stream(argv, onEvent) {
      argvs.push(argv);
      const done = (async () => {
        await Promise.resolve();
        for (const event of events) onEvent(event);
        return end;
      })();
      return { cancel() {}, done };
    },
  };
}

const STEP_LINES: CliEvent[] = [
  { event: "start", call_id: "c1" },
  { event: "step", schema: "vt.examples.step.v1", index: 1, total: 15, label: "copy the demo alphas", state: "running", error: null, created: {} },
  { event: "step", schema: "vt.examples.step.v1", index: 1, total: 15, label: "copy the demo alphas", state: "ok", error: null, created: { alphas: ["demo_momentum"] } },
  { event: "step", schema: "vt.examples.step.v1", index: 12, total: 15, label: "create the bot demo-backtester", state: "failed", error: { code: "TEMPLATE_NOT_FOUND", message: "no bot template 'backtester'" }, created: {} },
];

afterEach(() => setTransport(null));
beforeEach(() => {
  examplesFlow.dispatch({ type: "reset" });
  examplesFlow.pending = null;
});

describe("examples generate through the gateway", () => {
  it("is one streaming job with the arguments of the command, listed under Jobs, that hands each step line to the screen", async () => {
    const argvs: string[][] = [];
    setTransport(streaming(STEP_LINES, ok(RESULT_PARTIAL, "vt.examples.generate.v1"), argvs));
    const seen: ExamplesStep[] = [];
    const started = vi.fn();
    const jobs = renderHook(() => useJobs());
    const result = await generateExamples({ force: false, onStart: started, onStep: (item) => seen.push(item) });
    expect(argvs).toContainEqual(["examples", "generate"]);
    expect(started).toHaveBeenCalledTimes(1);
    expect(seen.map((item) => `${item.index}:${item.state}`)).toEqual(["1:running", "1:ok", "12:failed"]);
    expect(seen[2]).toMatchObject({ total: 15, error: { code: "TEMPLATE_NOT_FOUND", message: "no bot template 'backtester'" } });
    expect(result).toMatchObject({ done: 13, failed: 1, guide: "EXAMPLES.md" });
    const job = jobs.result.current.find((item) => item.kind === "examples");
    expect(job).toMatchObject({ label: "Generate examples", state: "succeeded" });
    act(() => dismissJob(job!.id));
  });

  it("sends --force to run the failed steps again", async () => {
    const argvs: string[][] = [];
    setTransport(streaming([], ok(RESULT_DONE, "vt.examples.generate.v1"), argvs));
    await generateExamples({ force: true, onStart: vi.fn(), onStep: vi.fn() });
    expect(argvs).toContainEqual(["examples", "generate", "--force"]);
  });

  it("rejects with EXAMPLES_BUSY and never says the command began", async () => {
    setTransport(streaming([{ event: "start", call_id: "c2" }], { ok: false, schema: "vt.error.v1", error: { code: "EXAMPLES_BUSY", message: "Examples are being generated already." } }));
    const started = vi.fn();
    await expect(generateExamples({ force: false, onStart: started, onStep: vi.fn() })).rejects.toMatchObject({ view: { code: "EXAMPLES_BUSY", message: "Examples are being generated already." } });
    expect(started).not.toHaveBeenCalled();
  });

  it("starts one job for a double press through the real api", async () => {
    const argvs: string[][] = [];
    setTransport(streaming(STEP_LINES, ok(RESULT_DONE, "vt.examples.generate.v1"), argvs));
    const flow = createFlowStore();
    const first = startGenerate(examplesApi, flow, false, () => undefined);
    const second = startGenerate(examplesApi, flow, false, () => undefined);
    expect(second).toBe(first);
    await first;
    await waitFor(() => expect(flow.get()?.phase).toBe("done"));
    expect(argvs.filter((argv) => argv[0] === "examples" && argv[1] === "generate")).toHaveLength(1);
  });

  it("reads examples status as the offer, or as a run that goes on", async () => {
    setTransport(streaming([], ok({}, "x")));
    expect(await examplesApi.status()).toMatchObject({ phase: "offer", status: { generated: false, running: false } });
    setTransport({ ...streaming([], ok({}, "x")), run: async () => ok({ generated: false, at: null, done: 0, failed: 0, running: true, guide: null }, "vt.examples.status.v1") });
    expect(await examplesApi.status()).toMatchObject({ phase: "running" });
  });

  it("turns a failed status read into an error the screen can say", async () => {
    setTransport({ ...streaming([], ok({}, "x")), run: async () => ({ ok: false, schema: "vt.error.v1", error: { code: "FORBIDDEN_COMMAND", message: "Not allowed." } }) });
    await expect(examplesApi.status()).rejects.toMatchObject({ view: { code: "FORBIDDEN_COMMAND", command: "examples status" } });
  });

  it("reads a step line and a result as the contract has them", () => {
    expect(stepOf({ event: "step", index: 3, total: 15, label: "backtest demo_momentum", state: "ok", error: null })).toEqual({ index: 3, total: 15, label: "backtest demo_momentum", state: "ok", error: null });
    expect(resultOf(null)).toMatchObject({ already: false, done: 0, steps: [], created: { alphas: [], bots: [] }, guide: "EXAMPLES.md" });
  });
});

describe("startJob's onEvent hook", () => {
  it("hands every event to the option and changes nothing without it", async () => {
    setTransport(streaming([{ event: "start", call_id: "c" }, { event: "progress", stage: "x", label: "y", percent: 10 }], ok({ run_id: "r" }, "x")));
    const events: string[] = [];
    const finished = deferred<string>();
    const id = startJob("test", "a job", ["test"], { onEvent: (event) => events.push(event.event), onDone: (job) => finished.resolve(job.state) });
    expect(await finished.promise).toBe("succeeded");
    expect(events).toEqual(["start", "progress"]);
    const plain = deferred<string>();
    startJob("test", "a job", ["test"], { onDone: (job) => plain.resolve(job.state) });
    expect(await plain.promise).toBe("succeeded");
    dismissJob(id);
  });
});

describe("the page at /examples", () => {
  it("asks, then starts one `examples generate` on the PC's own server", async () => {
    const argvs: string[][] = [];
    setTransport(streaming(STEP_LINES, ok(RESULT_PARTIAL, "vt.examples.generate.v1"), argvs));
    render(
      <MemoryRouter initialEntries={["/examples"]}>
        <Examples />
      </MemoryRouter>,
    );
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Generate examples");
    fireEvent.click(within(await confirmation()).getByRole("button", { name: "Generate" }));
    expect(await screen.findByText("13 of 15 steps done")).toBeInTheDocument();
    expect(argvs.filter((argv) => argv[0] === "examples" && argv[1] === "generate")).toHaveLength(1);
    expect(argvs).toContainEqual(["examples", "status"]);
  });
});

// ---- Vietnamese -----------------------------------------------------------------------------------------------------

import { TERMS } from "../src/i18n/terms";
import { vi as catalog } from "../src/i18n/vi";
import { translate } from "../src/i18n/translate";

const NAMES = ["aria-label", "title", "placeholder", "alt", "data-label"];

/** Every text a person can read or hear in `root`: text nodes and the attributes that name things. */
function textsOf(root: ParentNode): string[] {
  const found = new Set<string>();
  const walker = document.createTreeWalker(root as Node, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = (node.textContent ?? "").replace(/\s+/g, " ").trim();
    if (text !== "" && !node.parentElement?.closest("[translate=no], script, style")) found.add(text);
  }
  for (const element of root.querySelectorAll<HTMLElement>("*")) {
    if (element.closest("[translate=no]")) continue;
    for (const name of NAMES) {
      const value = element.getAttribute(name)?.trim();
      if (value) found.add(value);
    }
  }
  return [...found];
}

const PHRASES = [...TERMS].sort((a, b) => b.length - a.length).map((term) => new RegExp(`(?<![\\p{L}\\p{N}_-])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_-])`, "giu"));

/** What is data, not words: an id, a code of the PC's errors, a file. */
const DATA = /^(?:[a-z0-9]+(?:[:_.-][a-z0-9]+)*|[A-Z_]+: .*|EXAMPLES\.md|step \d+)$/;

function missing(texts: readonly string[]): string[] {
  return texts
    .filter((text) => {
      const rest = PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text);
      return /\p{L}/u.test(rest) && !DATA.test(text) && translate(text, "vi") === text && !(text in catalog);
    })
    .sort();
}

describe("every text of Generate examples has a Vietnamese entry", () => {
  it("the question, the steps, a partial result and the result", async () => {
    const { hooks, run } = setup();
    const dialog = await confirmation();
    expect(missing(textsOf(dialog))).toEqual([]);
    fireEvent.click(within(dialog).getByRole("button", { name: "Generate" }));
    await act(async () => {
      hooks().onStart();
      hooks().onStep(step(1, "ok", "copy the demo alphas"));
      hooks().onStep(step(2, "running", "download the simulated dataset example_sim"));
    });
    await screen.findByText(/^Step 2 of 15/);
    // The step names are the command's own words: they are not asked of the catalog.
    expect(missing(textsOf(document.body)).filter((text) => !EXAMPLE_STEP_NAMES.has(text) && !text.startsWith("Step 2 of 15"))).toEqual([]);
    await act(async () => run.resolve(RESULT_PARTIAL));
    await screen.findByText("13 of 15 steps done");
    expect(missing(textsOf(document.body)).filter((text) => !EXAMPLE_STEP_NAMES.has(text))).toEqual([]);
  });

  it("the offer, the result of an earlier run, and the errors", async () => {
    const first = setup({ generate: vi.fn(() => Promise.reject(apiError("EXAMPLES_BUSY", "Examples are being generated already."))) });
    fireEvent.click(within(await confirmation()).getByRole("button", { name: "Cancel" }));
    expect(missing(textsOf(document.body))).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Generate examples" }));
    fireEvent.click(within(await confirmation()).getByRole("button", { name: "Generate" }));
    await screen.findByText("Examples are being generated already");
    expect(missing(textsOf(document.body))).toEqual([]);
    first.unmount();
    setup({ status: async () => status({ generated: true, done: 15, at: "2026-12-10T10:03:00Z", guide: "EXAMPLES.md" }) });
    await screen.findByText("Examples ready");
    expect(missing(textsOf(document.body))).toEqual([]);
  });
});

const EXAMPLE_STEP_NAMES = new Set(EXAMPLE_STEPS);
