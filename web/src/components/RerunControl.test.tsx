import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { backtestArgv, optimizeJobArgv, startBacktest, startOptimize } from "../api/commands";
import { useJobStream } from "../api/sse";
import { setTransport, type Envelope, type Transport } from "../api/transport";
import { I18nProvider, LOCALE_KEY, type Locale } from "../lib/i18n";
import { en } from "../locales/en";
import { vi as viMessages } from "../locales/vi";
import { RerunToggle, ReusedNotice, reusedRunId } from "./RerunControl";

let streamed: string[][] = [];
let finish: (envelope: Envelope) => void = () => {};
const transport: Transport = {
  async run() {
    return { ok: true, schema: "x", data: {} };
  },
  stream(argv) {
    streamed.push(argv);
    return { cancel() {}, done: new Promise<Envelope>((resolve) => { finish = resolve; }) };
  },
};

/** The Studio wiring in small: the toggle, a run button and the notice of the job it started. */
function Harness({ optimize = false }: { optimize?: boolean }) {
  const [rerun, setRerun] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const job = useJobStream(jobId);
  const body = { alpha: "momo", dataset: "sample_panel", rerun };
  const start = () => setJobId(optimize ? startOptimize({ ...body, grid: { lookback: "10,20" } }, "optimize momo") : startBacktest(body, "backtest momo"));
  return (
    <>
      <RerunToggle checked={rerun} onChange={setRerun} disabled={job.state === "queued" || job.state === "running"} />
      <button onClick={start}>go</button>
      <span data-testid="state">{job.state}</span>
      {job.error && <span>{job.error.message}</span>}
      <ReusedNotice view={job} link={(id) => `/runs/${id}`} />
    </>
  );
}

function mount(locale: Locale = "en", optimize = false) {
  localStorage.setItem(LOCALE_KEY, locale);
  return render(<MemoryRouter><I18nProvider><Harness optimize={optimize} /></I18nProvider></MemoryRouter>);
}

/** Clicks run and waits until the job has reached the transport. */
async function go() {
  const before = streamed.length;
  fireEvent.click(screen.getByText("go"));
  await waitFor(() => expect(streamed).toHaveLength(before + 1));
}

const reusedText = (id: string, messages: Record<string, string> = en) => messages["rerun.reused"]!.replace("{id}", id);

describe("rerun control and reuse notice", () => {
  beforeEach(() => {
    streamed = [];
    setTransport(transport);
  });
  afterEach(() => {
    localStorage.clear();
    setTransport(null);
  });

  it("sends no --rerun by default and --rerun only when ticked", () => {
    expect(backtestArgv({ alpha: "a" })).not.toContain("--rerun");
    expect(backtestArgv({ alpha: "a", rerun: false })).not.toContain("--rerun");
    expect(backtestArgv({ alpha: "a", rerun: true })).toContain("--rerun");
    expect(optimizeJobArgv({ alpha: "a", grid: { n: "1,2" } })).not.toContain("--rerun");
    expect(optimizeJobArgv({ alpha: "a", grid: { n: "1,2" }, rerun: true }).at(-1)).toBe("--rerun");
  });

  it("starts unticked, and the ticked box adds --rerun to the backtest job", async () => {
    mount();
    const box = screen.getByRole("checkbox", { name: new RegExp(en["rerun.label"]) });
    expect(box).not.toBeChecked();
    await go();
    expect(streamed[0]).toEqual(["backtest", "--alpha", "momo", "--dataset", "sample_panel"]);
    await act(async () => finish({ ok: true, schema: "vt.backtest.v1", data: { run_id: "r_new" } }));
    fireEvent.click(box);
    await go();
    expect(streamed[1]).toEqual(["backtest", "--alpha", "momo", "--dataset", "sample_panel", "--rerun"]);
    await act(async () => finish({ ok: true, schema: "vt.backtest.v1", data: { run_id: "r_2" } }));
  });

  it("adds --rerun to the optimization job when ticked", async () => {
    mount("en", true);
    fireEvent.click(screen.getByRole("checkbox"));
    await go();
    expect(streamed[0]![0]).toBe("optimize");
    expect(streamed[0]).toContain("--rerun");
    await act(async () => finish({ ok: true, schema: "vt.optimize.v1", data: { run_id: "o_1" } }));
  });

  it("disables the box while the job runs and names the reused run from the result field", async () => {
    mount();
    await go();
    expect(screen.getByRole("checkbox")).toBeDisabled();
    expect(screen.queryByRole("status")).toBeNull();
    await act(async () => finish({ ok: true, schema: "vt.backtest.v1", data: { run_id: "r_old", reused: true } }));
    expect(await screen.findByRole("status")).toHaveTextContent(reusedText("r_old"));
    expect(screen.getByRole("link", { name: en["rerun.open"] })).toHaveAttribute("href", "/runs/r_old");
    expect(screen.getByRole("checkbox")).not.toBeDisabled();
  });

  it("shows no notice for a new run, a failed run or a log line that says reused", async () => {
    mount();
    await go();
    await act(async () => finish({ ok: true, schema: "vt.backtest.v1", data: { run_id: "r_new" } }));
    await waitFor(() => expect(screen.getByTestId("state")).toHaveTextContent("succeeded"));
    expect(screen.queryByRole("status")).toBeNull();
    await go();
    await act(async () => finish({ ok: false, schema: "vt.error.v1", error: { code: "ALPHA_ERROR", message: "boom" } }));
    expect(await screen.findByText("boom")).toBeInTheDocument();
    expect(screen.queryByRole("status")).toBeNull();
    expect(reusedRunId({ state: "succeeded", result: { run_id: "r_1", reused: "true" } })).toBeNull();
    expect(reusedRunId({ state: "succeeded", result: { run_id: "r_1", log: "reused run r_1" } })).toBeNull();
    expect(reusedRunId({ state: "running", result: { run_id: "r_1", reused: true } })).toBeNull();
  });

  it("speaks Vietnamese", async () => {
    mount("vi");
    expect(screen.getByRole("checkbox", { name: new RegExp(viMessages["rerun.label"]) })).not.toBeChecked();
    await go();
    await act(async () => finish({ ok: true, schema: "vt.backtest.v1", data: { run_id: "r_old", reused: true } }));
    expect(await screen.findByRole("status")).toHaveTextContent(reusedText("r_old", viMessages));
    expect(screen.getByRole("link", { name: viMessages["rerun.open"] })).toBeInTheDocument();
  });
});
