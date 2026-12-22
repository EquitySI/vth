import { act, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import manifest from "../../vector_trading/examples/manifest.json";
import { exampleFundApi, examplesApi, generateExamples, resultOf, stepOf, viewOfStatus } from "../src/api/examples";
import { dismissJob, startJob, useJobs } from "../src/api/jobs";
import { setTransport, type CliEvent, type Envelope, type Transport } from "../src/api/transport";
import { apiError } from "../src/design/contract/common";
import type { ExampleEvent, ExampleFund, ExampleFundApi, ExampleItem, ExampleItemKind, ExampleItemState, ExampleStatus, ExampleStep } from "../src/design/contract/settings";
import { EXAMPLE_STEPS, type ExamplesApi, type ExamplesResult, type ExamplesStep } from "../src/design/contract/overview";
import { Examples } from "../src/pages/Examples";
import { GenerateExamples } from "../src/screens/generate-examples/GenerateExamples";
import { createFlowStore, examplesFlow, type ExamplesFlowStore } from "../src/screens/generate-examples/flow";
import { startGenerate } from "../src/screens/generate-examples/useExamples";
import { countsOfItems, itemWord, offers, phaseChip, undoPlan } from "../src/screens/generate-examples/fund";
import { endFirstRun, isEmptyHome, useFirstRun } from "../src/screens/generate-examples/firstRun";
import { Welcome } from "../src/screens/generate-examples/Welcome";
import { ExamplesTab } from "../src/screens/settings/ExamplesTab";
import { missing as missingWords, textsOf as wordsOf } from "./i18n-words";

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

// ---- the example fund: the Settings Examples tab and the first-run welcome ------------------------------------------

/** What a server that leaked a credential would send: it must reach no page. */
const LEAK = "leaked-credential";

/** `examples list` as the server builds it from its manifest. `set`: the credentials of both sandboxes are on this PC. */
function listing(set = false, there = false): ExampleFund {
  const field = (name: string, label: string) => ({ name, label, set, value: LEAK });
  const pick = { "fake:demo": [], "binance-sandbox:demo": [field("api_key", "API key"), field("api_secret", "API secret")], "dnse-sandbox:demo": [field("api_key", "API key")] } as Record<string, ReturnType<typeof field>[]>;
  return {
    ...manifest,
    datasets: manifest.datasets.map((row) => row.id),
    runs: manifest.runs.map((row) => row.id),
    accounts: manifest.accounts.map((row) => ({
      ...row,
      kind: row.kind as "fake" | "sandbox",
      fields: pick[row.key] ?? [],
      command: row.kind === "fake" ? null : there ? `vth connectors auth ${row.key}` : `vth connectors add ${row.venue} --account demo`,
    })),
  };
}

const FUND = listing();
const item = (kind: ExampleItemKind, id: string, name: string, over: Partial<ExampleItem> = {}): ExampleItem => ({ kind, id, name, state: "waiting", reason: null, error: null, step: 1, owned: false, ref: null, ...over });

/** The items of the manifest, each made by the setup when `made`. */
function itemsOf(made: boolean): ExampleItem[] {
  const own = { state: made ? "done" : "waiting", owned: made } as const;
  return [
    ...manifest.alphas.map((id) => item("alpha", id, id, own)),
    ...manifest.datasets.map(({ id }) => item("dataset", id, id, own)),
    item("strategy", manifest.strategy.name, manifest.strategy.name, own),
    ...manifest.runs.map(({ id, name }) => item("run", id, name, { ...own, ref: made ? `r_${id}` : null })),
    ...manifest.departments.map(({ id, name }) => item("department", id, name, own)),
    ...manifest.agents.map(({ id, name, available, reason }) => item("agent", id, name, available ? own : { state: "not_available", reason })),
    ...manifest.schedules.map(({ id, name }) => item("schedule", id, name, own)),
    ...manifest.accounts.map(({ key }) => item("account", key, key, own)),
    item("guide", manifest.guide, `${manifest.guide} in your home folder`, own),
  ];
}

const withItem = (items: ExampleItem[], id: string, over: Partial<ExampleItem>) => items.map((one) => (one.id === id ? { ...one, ...over } : one));

/** A status whose steps before `at` are done and step `at` runs; `at` 16 is a job that ended. */
function fundStatus(phase: ExampleStatus["phase"], at: number, over: Partial<ExampleStatus> = {}): ExampleStatus {
  const undo = phase === "undoing" || phase === "undone";
  return {
    phase,
    job: phase === "not_set_up" ? null : { id: "ex_42", kind: undo ? "undo" : "setup", started_at: NOW() },
    steps: (undo ? manifest.undo_steps : manifest.steps).map((label, index): ExampleStep => ({ index: index + 1, label, state: index + 1 < at ? "done" : index + 1 === at ? "running" : "waiting", reason: null, error: null })),
    items: itemsOf(phase === "set_up"),
    total: 15,
    busy: false,
    finished_at: at > 15 ? NOW() : null,
    ...over,
  };
}

const EMPTY = fundStatus("not_set_up", 0);
const SET_UP = fundStatus("set_up", 16);
const NEEDS = {
  ...SET_UP,
  items: withItem(withItem(SET_UP.items, "binance-sandbox:demo", { state: "needs_secret", reason: "credentials not set on this PC", owned: false }), "dnse-sandbox:demo", { state: "needs_otp", reason: "asks for a one-time code: vth connectors auth dnse-sandbox:demo" }),
};

interface World {
  status: ExampleStatus;
  fund: ExampleFund;
}

/** The api over a world the test changes; a setup and an undo are driven by hand. */
function fundApi(world: World) {
  const job = deferred<ExampleStatus>();
  let emit: (event: ExampleEvent) => void = () => undefined;
  const start = () =>
    vi.fn((onEvent: (event: ExampleEvent) => void) => {
      emit = onEvent;
      return job.promise;
    });
  const api = { status: vi.fn(async () => world.status), list: vi.fn(async () => world.fund), setup: start(), undo: start() } satisfies ExampleFundApi;
  return { api, job, emit: (event: ExampleEvent) => act(async () => emit(event)) };
}

const event = (index: number, state: ExampleStep["state"], labels: readonly string[], items: ExampleItem[] = []): ExampleEvent => ({
  job_id: "ex_42",
  step: { index, label: labels[index - 1] ?? "", state, reason: null, error: null },
  items,
});

const settle = () => act(async () => undefined);

async function drawTab(status: ExampleStatus, fund = FUND) {
  const world: World = { status, fund };
  const driven = fundApi(world);
  const calls = { copy: vi.fn(), onOpen: vi.fn(), onEnded: vi.fn() };
  const view = render(<ExamplesTab api={driven.api} now={NOW} {...calls} />);
  await settle();
  return { world, ...driven, ...calls, ...view };
}

const press = (name: string | RegExp, root: HTMLElement = document.body) => fireEvent.click(within(root).getByRole("button", { name }));
const bar = () => screen.getByRole("progressbar");
const rowOf = (name: string) => screen.getByText(name, { exact: true }).closest("li") as HTMLElement;
const openResearch = () => press(/^Alphas, data and runs/);

describe("the rules of the example fund", () => {
  it("names each phase, with what needs the person and the step that failed", () => {
    const failed = { ...fundStatus("partial", 16), steps: SET_UP.steps.map((one) => (one.index === 9 ? { ...one, state: "failed" as const } : one)) };
    expect([EMPTY, fundStatus("running", 7), SET_UP, NEEDS, failed, fundStatus("partial", 5), fundStatus("undoing", 3), fundStatus("undone", 16)].map((one) => phaseChip(one).label)).toEqual([
      "Not set up", "Setting up: 7 of 15", "Set up", "Set up: 2 items need you", "Failed at step 9", "Stopped at step 5", "Removing: 3 of 15", "Removed",
    ]);
  });

  it("offers the setup first, again while something is missing, and Undo only for what the setup made", () => {
    expect(offers(EMPTY)).toEqual({ setup: "first", undo: false });
    expect(offers(SET_UP)).toEqual({ setup: null, undo: true });
    expect(offers(NEEDS)).toEqual({ setup: "again", undo: true });
    expect(offers(fundStatus("undone", 16))).toEqual({ setup: "first", undo: false });
    const counts = ["12 agents", "5 departments", "3 paused schedules", "1 strategy", "2 demo accounts", "4 alphas", "1 dataset", "8 runs"];
    expect(countsOfItems(undoPlan(NEEDS.items))).toEqual(counts);
    expect(missingWords([...counts, "1 paused schedule", "1 department", "1 demo account"])).toEqual([]);
  });
});

describe("the Examples tab: the items", () => {
  const STATES: [ExampleItemState, Partial<ExampleItem>, string][] = [
    ["waiting", {}, "Not set up"],
    ["done", {}, "Done"],
    ["skipped", { reason: "already there" }, "Skipped: already there"],
    ["skipped", { reason: "changed since the setup; left as it is" }, "Skipped"],
    ["needs_secret", { reason: "credentials not set on this PC" }, "Needs secret"],
    ["needs_otp", {}, "Needs OTP"],
    ["not_available", { reason: "Not available in the example: orders stay with you." }, "Not available"],
    ["failed", { error: { code: "TEMPLATE_NOT_FOUND", message: "no template" } }, "Failed"],
  ];

  it.each(STATES)("writes the state %s (%o) as %s", async (state, over, word) => {
    await drawTab({ ...SET_UP, items: withItem(SET_UP.items, "demo-risk", { state, ...over }) });
    expect(within(rowOf("Risk Officer")).getByText(word, { exact: true })).toBeInTheDocument();
    if (state === "failed") {
      press(/^Failed/, rowOf("Risk Officer"));
      expect(await screen.findByText("TEMPLATE_NOT_FOUND: no template")).toBeInTheDocument();
    }
    if (word === "Skipped") {
      expect(within(rowOf("Risk Officer")).getByText("changed since the setup; left as it is")).toBeInTheDocument();
    }
  });

  it("says why the two agents it never hires are not available, and that a waiting item waits during a setup", async () => {
    const view = await drawTab(SET_UP);
    expect(within(rowOf("Execution Trader")).getByText("Not available in the example: orders stay with you.")).toBeInTheDocument();
    expect(within(rowOf("Compliance")).getByText("Not available")).toBeInTheDocument();
    view.unmount();
    expect(itemWord(item("agent", "demo-cio", "x"), fundStatus("running", 2))).toBe("Waiting");
    expect(itemWord(item("agent", "demo-cio", "x"), fundStatus("undone", 16))).toBe("Removed");
  });

  it("opens a run by the id it got, and links none that was not made", async () => {
    const { onOpen } = await drawTab({ ...SET_UP, items: withItem(SET_UP.items, "backtest-demo_trend", { state: "failed", error: { code: "X", message: "y" }, ref: null }) });
    // A failed run opens the fold.
    press(/^Backtest of demo_momentum/);
    expect(onOpen).toHaveBeenCalledWith("/research/runs/r_backtest-demo_momentum");
    expect(screen.queryByRole("button", { name: /^Backtest of demo_trend/ })).toBeNull();
  });
});

describe("the Examples tab: secrets", () => {
  it("shows a set credential as the same mask and never a value the server sent, and offers no field for one", async () => {
    setTransport({
      ...streaming([], ok(SET_UP, "vt.examples.fund.v1")),
      run: async (argv) => (argv[1] === "list" ? ok(listing(true, true), "vt.examples.manifest.v1") : ok({ generated: false, fund: NEEDS }, "vt.examples.status.v1")),
    });
    render(<ExamplesTab api={exampleFundApi} now={NOW} copy={vi.fn()} onOpen={vi.fn()} onEnded={vi.fn()} />);
    await waitFor(() => expect(screen.getAllByText("••••••••")).toHaveLength(3));
    expect(screen.getAllByText("Set", { exact: true })).toHaveLength(3);
    expect(document.documentElement.outerHTML).not.toContain(LEAK);
    expect(JSON.stringify(await exampleFundApi.list())).not.toContain(LEAK);
    expect(document.querySelectorAll("input, textarea")).toHaveLength(0);
  });

  it("shows a credential that is not set without a mask, and the terminal command to copy", async () => {
    const { copy } = await drawTab(NEEDS);
    expect(screen.queryByText("••••••••")).toBeNull();
    const row = rowOf("binance-sandbox:demo");
    expect(within(row).getAllByText("Not set")).toHaveLength(2);
    press(/^Copy/, row);
    expect(copy).toHaveBeenCalledWith("vth connectors add binance-sandbox --account demo");
    expect(within(row).getByRole("button", { name: /^Copied/ })).toBeInTheDocument();
    expect(within(rowOf("dnse-sandbox:demo")).getByText("The terminal asks for the one-time code: it is never entered here.")).toBeInTheDocument();
    expect(rowOf("fake:demo")).not.toHaveTextContent("terminal");
  });
});

describe("the Examples tab: a job", () => {
  it.each(manifest.steps.map((label, at) => [at + 1, label] as const))("shows the bar at step %i: %s", async (at, label) => {
    await drawTab(fundStatus("running", at));
    expect(bar()).toHaveAccessibleName("Setup progress");
    expect(bar()).toHaveAttribute("aria-valuenow", String(Math.round(((at - 1) / 15) * 100)));
    expect(screen.getByText(`Step ${at} of 15: ${label}`)).toBeInTheDocument();
    expect(screen.getByText(`${at - 1} of 15 steps`)).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "Steps of the setup" })).getAllByRole("listitem")).toHaveLength(15);
  });

  it("asks first, then follows the 15 steps it streams to the end and reads the accounts' commands again", async () => {
    const { api, world, job, emit, onEnded } = await drawTab(EMPTY);
    expect(screen.queryByRole("progressbar")).toBeNull();
    press("Set up full example");
    const dialog = screen.getByRole("dialog", { name: "Set up the full example?" });
    expect(dialog).toHaveTextContent("demo_book, a book of demo_momentum and demo_reversion");
    expect(dialog).toHaveTextContent("5 backtests, 1 comparison and 2 optimizations");
    expect(api.setup).not.toHaveBeenCalled();
    press("Set up full example", dialog);
    await settle();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText("Starting...")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Set up full example" })).toBeDisabled();
    // The bar stays the same element, so it is looked up once: a search by role reads the whole page.
    const drawn = bar();
    for (let at = 1; at <= 15; at += 1) {
      await emit(event(at, "running", manifest.steps));
      expect(screen.getByText(`Step ${at} of 15: ${manifest.steps[at - 1]}`)).toBeInTheDocument();
      await emit(event(at, "done", manifest.steps, at === 7 ? [item("department", "risk", "Risk", { state: "done", owned: true })] : []));
      expect(drawn).toBeInTheDocument();
      expect(drawn).toHaveAttribute("aria-valuenow", String(Math.round((at / 15) * 100)));
    }
    expect(screen.getByText("Job ex_42")).toBeInTheDocument();
    world.status = SET_UP;
    await act(async () => job.resolve(SET_UP));
    await settle();
    expect(screen.getByText("15 of 15 steps")).toBeInTheDocument();
    expect(screen.getByText("All 15 steps ended")).toBeInTheDocument();
    expect(onEnded).toHaveBeenCalledTimes(1);
    expect(api.setup).toHaveBeenCalledTimes(1);
    expect(api.list).toHaveBeenCalledTimes(2);
  }, 20_000);

  it("follows a job it finds after a reload by reading its status, and never starts it again", async () => {
    vi.useFakeTimers();
    try {
      const { api, world, onEnded, onOpen } = await drawTab(fundStatus("running", 4));
      expect(screen.getByText("Continuing this job: it does not start again.")).toBeInTheDocument();
      press("Show the job ex_42");
      expect(onOpen).toHaveBeenCalledWith("/jobs/ex_42");
      world.status = fundStatus("running", 11);
      await act(async () => void (await vi.advanceTimersByTimeAsync(2_100)));
      expect(screen.getByText("10 of 15 steps")).toBeInTheDocument();
      expect(onEnded).not.toHaveBeenCalled();
      world.status = SET_UP;
      await act(async () => void (await vi.advanceTimersByTimeAsync(2_100)));
      expect(screen.getByText("15 of 15 steps")).toBeInTheDocument();
      expect(onEnded).toHaveBeenCalledTimes(1);
      const reads = api.status.mock.calls.length;
      await act(async () => void (await vi.advanceTimersByTimeAsync(10_000)));
      expect(api.status).toHaveBeenCalledTimes(reads);
      expect(api.setup).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  it("undoes only what the setup made, says what stays, and clears the example", async () => {
    const { api, world, job, emit } = await drawTab(NEEDS);
    press("Undo");
    const dialog = screen.getByRole("dialog", { name: "Remove the example fund?" });
    expect(dialog).toHaveTextContent("2 demo accounts");
    expect(dialog).toHaveTextContent("The simulated bars stay in the shared data store");
    press("Undo the example", dialog);
    await emit(event(1, "running", manifest.undo_steps));
    expect(screen.getByText("Removing 1 of 15: remove the guide EXAMPLES.md")).toBeInTheDocument();
    expect(bar()).toHaveAccessibleName("Undo progress");
    world.status = fundStatus("undone", 16);
    await act(async () => job.resolve(world.status));
    await settle();
    expect(api.undo).toHaveBeenCalledTimes(1);
    expect(screen.getByText("Removed: all 15 steps of the undo ended")).toBeInTheDocument();
    expect(within(rowOf("Risk Officer")).getByText("Removed")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
    expect(screen.getByRole("button", { name: "Set up full example" })).toBeEnabled();
  });

  it.each([
    ["EXAMPLES_BUSY", "Another setup runs"],
    ["CANCELLED", "The setup was stopped"],
    ["INTERNAL", "The setup did not finish"],
  ])("says %s as %s, reads the status again and can be dismissed", async (code, title) => {
    const { api, job } = await drawTab(fundStatus("partial", 5));
    press("Set up again");
    press("Set up full example", screen.getByRole("dialog"));
    await act(async () => job.reject(apiError(code, "why it is so")));
    await settle();
    expect(screen.getByText(title)).toBeInTheDocument();
    expect(screen.getByText(`${code}: why it is so`)).toBeInTheDocument();
    expect(api.status).toHaveBeenCalledTimes(2);
    press("Dismiss");
    expect(screen.queryByText(title)).toBeNull();
  });

  it("follows the job when its stream breaks, without a refusal", async () => {
    const { world, job } = await drawTab(EMPTY);
    press("Set up full example");
    press("Set up full example", screen.getByRole("dialog"));
    world.status = fundStatus("running", 6);
    await act(async () => job.reject(new TypeError("network error")));
    await settle();
    expect(screen.queryByText(/did not finish/)).toBeNull();
    expect(screen.getByText("5 of 15 steps")).toBeInTheDocument();
    expect(screen.getByText("Continuing this job: it does not start again.")).toBeInTheDocument();
  });

  it("keeps both buttons off while examples are generated", async () => {
    await drawTab({ ...NEEDS, busy: true });
    expect(screen.getByRole("button", { name: "Set up again" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Undo" })).toBeDisabled();
    expect(screen.getByText(/^Examples are being generated on this PC/)).toBeInTheDocument();
  });
});

describe("the example fund through the gateway", () => {
  const lines = (...events: object[]) => new Response(events.map((one) => `${JSON.stringify(one)}\n`).join(""), { status: 200 });
  afterEach(() => vi.unstubAllGlobals());

  it("starts a durable stream, so leaving the page does not cancel the command", async () => {
    const sent: { url: string; body: unknown }[] = [];
    const first = { event: "step", schema: "vt.examples.fund_step.v1", ...event(1, "done", manifest.steps) };
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      sent.push({ url, body: JSON.parse(String(init.body)) });
      return lines({ event: "start", call_id: "c1" }, first, { event: "progress", percent: 7 }, { event: "result", ok: true, schema: "vt.examples.fund.v1", data: SET_UP });
    });
    const seen: ExampleEvent[] = [];
    expect(await exampleFundApi.setup((one) => seen.push(one))).toEqual(SET_UP);
    expect(sent).toEqual([{ url: "/api/v1/cli/stream", body: { argv: ["examples", "setup"], stdin: null, durable: true } }]);
    expect(seen.map((one) => [one.job_id, one.step.index, one.step.state])).toEqual([["ex_42", 1, "done"]]);
  });

  it("rejects with the command's own error, and with NETWORK for a stream that ends early", async () => {
    vi.stubGlobal("fetch", async () => lines({ event: "error", ok: false, schema: "vt.error.v1", error: { code: "EXAMPLES_BUSY", message: "busy" } }));
    await expect(exampleFundApi.undo(() => undefined)).rejects.toMatchObject({ view: { code: "EXAMPLES_BUSY" } });
    vi.stubGlobal("fetch", async () => lines({ event: "start", call_id: "c1" }));
    await expect(exampleFundApi.setup(() => undefined)).rejects.toMatchObject({ view: { code: "NETWORK" } });
  });

  it.each([
    ["the gateway's 403", async () => Promise.reject(new Error("the gateway failed (403)"))],
    ["a refused command", async (): Promise<Envelope> => ({ ok: false, schema: "vt.error.v1", error: { code: "FORBIDDEN_COMMAND", message: "no" } })],
  ])("tells a remote where the example runs, for %s", async (_, run) => {
    setTransport({ ...streaming([], ok({}, "x")), run });
    render(<ExamplesTab api={exampleFundApi} now={NOW} copy={vi.fn()} onOpen={vi.fn()} onEnded={vi.fn()} />);
    expect(await screen.findByText("Only at the main's own console")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });
});

// ---- the welcome ----------------------------------------------------------------------------------------------------

async function drawWelcome(status: ExampleStatus, fund = FUND) {
  const world: World = { status, fund };
  const driven = fundApi(world);
  const calls = { copy: vi.fn(), onOpen: vi.fn(), onEnded: vi.fn(), onFirstRunOver: vi.fn() };
  const view = render(<Welcome api={driven.api} now={NOW} {...calls} />);
  await settle();
  return { world, ...driven, ...calls, ...view };
}

describe("the first-run welcome", () => {
  it("offers the full example with its counts, and Start empty ends the first run", async () => {
    const { onOpen, onFirstRunOver, api } = await drawWelcome(EMPTY);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Welcome to Vector Trading");
    expect(screen.getByText("12 agents in 5 departments, hired from templates and not started.")).toBeInTheDocument();
    expect(onFirstRunOver).not.toHaveBeenCalled();
    press("Start empty");
    expect(onFirstRunOver).toHaveBeenCalledTimes(1);
    expect(onOpen).toHaveBeenCalledWith("/");
    expect(api.setup).not.toHaveBeenCalled();
  });

  it("sets up with one click, follows the bar on the page and ends with what was made", async () => {
    const { api, job, emit, world, onOpen, onFirstRunOver } = await drawWelcome(EMPTY);
    press("Set up full example");
    await emit(event(1, "running", manifest.steps));
    expect(api.setup).toHaveBeenCalledTimes(1);
    expect(screen.getByText("Step 1 of 15: copy the demo alphas")).toBeInTheDocument();
    world.status = NEEDS;
    await act(async () => job.resolve(NEEDS));
    await settle();
    expect(screen.getByRole("heading", { name: "The example is ready" })).toBeInTheDocument();
    expect(screen.getByText(/^12 agents, 5 departments, 3 paused schedules, 1 strategy, 2 demo accounts/)).toBeInTheDocument();
    expect(screen.getByText("2 accounts need a secret or a one-time code. The rest of the example works without.")).toBeInTheDocument();
    expect(onFirstRunOver).toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Set up again" })).toBeEnabled();
    press("See what was made");
    expect(onOpen).toHaveBeenCalledWith("/settings?tab=examples");
  });

  it("continues a setup it finds, and says an example that is there already", async () => {
    const running = await drawWelcome(fundStatus("running", 8));
    expect(bar()).toHaveAttribute("aria-valuenow", "47");
    expect(screen.getByText("Continuing this job: it does not start again.")).toBeInTheDocument();
    expect(running.api.setup).not.toHaveBeenCalled();
    running.unmount();
    await drawWelcome(SET_UP);
    expect(screen.getByRole("heading", { name: "The example is already set up" })).toBeInTheDocument();
  });

  it("names the failed step and sets up again only what is missing", async () => {
    const steps = SET_UP.steps.map((one) => (one.index === 9 ? { ...one, state: "failed" as const, error: { code: "TEMPLATE_NOT_FOUND", message: "no template" } } : one));
    const { api } = await drawWelcome(fundStatus("partial", 16, { steps }));
    expect(screen.getByRole("alert")).toHaveTextContent("Step 9 failed: hire the research team (4 agents)");
    expect(screen.getByText("TEMPLATE_NOT_FOUND: no template")).toBeInTheDocument();
    press("Set up again");
    await settle();
    expect(api.setup).toHaveBeenCalledTimes(1);
  });
});

function Address() {
  return <output data-testid="address">{useLocation().pathname}</output>;
}

function Home({ on = true }: { on?: boolean }) {
  useFirstRun(on);
  return <Address />;
}

/** A PC whose home has `runs` runs and the given fund. */
function homeWith(runs: number, fund: ExampleStatus, argvs: string[][] = []): Transport {
  return {
    ...streaming([], ok({}, "x")),
    run: async (argv) => {
      argvs.push(argv);
      if (argv[0] === "examples") return ok({ generated: false, at: null, done: 0, failed: 0, running: false, guide: null, fund }, "vt.examples.status.v1");
      return ok({ items: [], runs: [], total: runs }, "x");
    },
  };
}

describe("the first run", () => {
  const wide = window.innerWidth;
  const width = (value: number) => Object.defineProperty(window, "innerWidth", { configurable: true, value });
  beforeEach(() => {
    localStorage.clear();
    width(1440);
  });
  afterEach(() => width(wide));

  async function visit(on = true) {
    const view = render(
      <MemoryRouter initialEntries={["/"]}>
        <Home on={on} />
      </MemoryRouter>,
    );
    await act(async () => void (await new Promise((done) => setTimeout(done, 20))));
    const at = screen.getByTestId("address").textContent;
    view.unmount();
    return at;
  }

  it("sends an empty home to the welcome until the person chose", async () => {
    setTransport(homeWith(0, EMPTY));
    expect(await visit()).toBe("/welcome");
    expect(await visit()).toBe("/welcome");
    endFirstRun();
    expect(await visit()).toBe("/");
  });

  it("stays on Home for a home that holds something, and does not ask again", async () => {
    const argvs: string[][] = [];
    setTransport(homeWith(3, EMPTY, argvs));
    expect(await visit()).toBe("/");
    const asked = argvs.length;
    expect(await visit()).toBe("/");
    expect(argvs).toHaveLength(asked);
    setTransport(homeWith(0, fundStatus("undone", 16)));
    expect(await isEmptyHome()).toBe(false);
  });

  it("asks nothing on a narrow window, on Home's own question, or where the server refuses", async () => {
    const argvs: string[][] = [];
    setTransport(homeWith(0, EMPTY, argvs));
    expect(await visit(false)).toBe("/");
    width(800);
    expect(await visit()).toBe("/");
    expect(argvs).toHaveLength(0);
    width(1440);
    setTransport({ ...homeWith(0, EMPTY), run: async () => Promise.reject(new Error("the gateway failed (403)")) });
    expect(await visit()).toBe("/");
    expect(localStorage.length).toBe(0);
  });
});

describe("every text of the example fund has a Vietnamese entry", () => {
  const FAILED = fundStatus("partial", 16, { steps: SET_UP.steps.map((one) => (one.index === 9 ? { ...one, state: "failed" as const } : one)) });
  const words = () => missingWords(wordsOf(document.body)).filter((text) => !/^[a-z0-9_:-]+$/.test(text));

  it.each([
    ["not set up", EMPTY], ["running", fundStatus("running", 7)], ["set up", SET_UP], ["needs you", NEEDS], ["failed", FAILED], ["stopped", fundStatus("partial", 5)],
    ["undoing", fundStatus("undoing", 3)], ["undone", fundStatus("undone", 16)], ["busy", { ...NEEDS, busy: true }],
  ])("the tab and the welcome, %s", async (_, status) => {
    const tab = await drawTab(status);
    const fold = screen.getByRole("button", { name: /^Alphas, data and runs/ });
    if (fold.getAttribute("aria-expanded") === "false") openResearch();
    expect(words()).toEqual([]);
    for (const name of ["Set up full example", "Set up again", "Undo"]) {
      const button = screen.queryByRole("button", { name });
      if (button && !button.hasAttribute("disabled")) {
        fireEvent.click(button);
        expect(words()).toEqual([]);
        press("Cancel", screen.getByRole("dialog"));
      }
    }
    tab.unmount();
    await drawWelcome(status);
    const steps = screen.queryByRole("button", { name: /^All steps/ });
    if (steps?.getAttribute("aria-expanded") === "false") fireEvent.click(steps);
    expect(words()).toEqual([]);
  });

  it("the reasons the server gives", () => {
    const reasons = [
      "a step it needs did not succeed", "demo-only mode (VT_DEMO_ONLY) adds no fake account", "there before the setup; left as it is", "changed since the setup; left as it is",
      "still has agents: my-agent", "demo-cio is yours: nothing is added to it", "2 of 3 accounts need a secret: binance-sandbox:demo, dnse-sandbox:demo", ...manifest.undo_steps, ...manifest.steps,
    ];
    expect(missingWords(reasons)).toEqual([]);
  });
});
