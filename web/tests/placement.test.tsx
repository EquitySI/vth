import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { downloadArgv } from "../src/api/datasets";
import { workerOf } from "../src/api/nodes-map";
import { optimizeJobArgv } from "../src/api/runs";
import { apiError } from "../src/design/contract/common";
import type { JobAsk, PlacementOptions, WorkerFit } from "../src/design/contract/workers";
import { dispatchedOf } from "../src/screens/workers/placement/model";
import { asideText, decide, lackText, onWords, placeOptions, reasonText } from "../src/screens/workers/placement/placement";
import { PlacedLine, PlacementBlock } from "../src/screens/workers/placement/PlacementBlock";
import { usePlacement } from "../src/screens/workers/placement/usePlacement";
import { GPU, LAPTOP } from "./fixtures/workers";

// "Run on" (DIST-06): the placement rules the form draws, the `--on` words the form adds to its command, and the line
// the command's answer turns into. The main places the job itself by the same rules.

vi.setConfig({ testTimeout: 30_000 });

const NEEDS = { kind: "optimize" as const, datasets: [], plugins: [], needs_login: false };
const SECOND = { ...GPU, id: "n_gpu0000000002", name: "gpu-two" };

function options(workers = [GPU, LAPTOP], partial: Partial<PlacementOptions> = {}): PlacementOptions {
  const rows = workers.map((node) => workerOf(node, []));
  return {
    main_name: "workstation",
    needs: NEEDS,
    workers: rows,
    fits: rows.map((one) => ({ worker_id: one.id, checked: one.state === "connected", missing_dataset: null, missing_plugin: null })),
    refused: false,
    ...partial,
  };
}

describe("the rules and the --on words", () => {
  it("no worker: no flag, it runs here as before", () => {
    const decision = decide(options([]), NEEDS, "auto");
    expect(decision.verdict.kind).toBe("no_workers");
    expect(onWords(decision, "auto", null)).toEqual([]);
  });

  it("Auto with one ready worker: --on auto, and the main says why", () => {
    const decision = decide(options(), NEEDS, "auto");
    expect(decision.verdict).toMatchObject({ kind: "only_ready", name: "gpu-box" });
    expect(decision.unchecked).toEqual(["old-laptop"]);
    expect(onWords(decision, "auto", null)).toEqual(["--on", "auto"]);
  });

  it("several ready: ask once, then name the one chosen", () => {
    const asked = decide(options([GPU, SECOND]), NEEDS, "auto");
    expect(asked.verdict.kind).toBe("ask");
    const chosen = decide(options([GPU, SECOND]), NEEDS, "auto", SECOND.id);
    expect(onWords(chosen, "auto", SECOND.id)).toEqual(["--on", SECOND.id]);
  });

  it("this main or a named worker", () => {
    expect(onWords(decide(options(), NEEDS, "main"), "main", null)).toEqual(["--on", "main"]);
    expect(onWords(decide(options(), NEEDS, GPU.id), GPU.id, null)).toEqual(["--on", GPU.id]);
  });

  it("a named worker that is offline is never swapped", () => {
    const decision = decide(options(), NEEDS, LAPTOP.id);
    expect(decision.verdict.kind).toBe("named_down");
    expect(decision.target).toBeNull();
  });

  it("a download that needs a login stays on the main with no flag", () => {
    const needs = { ...NEEDS, kind: "data_download" as const, needs_login: true };
    const decision = decide(options(), needs, "auto");
    expect(decision.verdict.kind).toBe("main_only");
    expect(onWords(decision, "auto", null)).toEqual([]);
  });
});

describe("what a worker lacks", () => {
  const DATASET = { id: "vnx-1d", hash: "abababababab", size_bytes: 2_400_000 };
  const PLUGIN = { id: "vth-ta-extra", version: "1.2.0", has: null, install: "vth plugins install vth-ta-extra" };
  const NONE = { checked: true, missing_dataset: null, missing_plugin: null };
  const lacking = (lack: Partial<WorkerFit>, workers = [GPU]) =>
    options(workers, { fits: workers.map((one, at) => ({ worker_id: one.id, ...NONE, ...(at === 0 ? lack : {}) })) });
  const SENT = { missing_dataset: { ...DATASET, sent: true } };
  const LINE = "gpu-box has no dataset vnx-1d: the main sends it when the job starts.";

  it("a dataset the main sends: Auto counts the worker as ready, it may be named, and the line says so", () => {
    const auto = decide(lacking(SENT), NEEDS, "auto");
    expect(auto.verdict.kind).toBe("only_ready");
    expect(asideText(auto)).toBe(LINE);
    const named = decide(lacking(SENT), NEEDS, GPU.id);
    expect(named).toMatchObject({ verdict: { kind: "named" }, target: GPU.id, lacking: [] });
    expect(asideText(named)).toBe(LINE);
    expect(placeOptions(lacking(SENT))[2]).toMatchObject({ detail: expect.stringMatching(/^Ready/), disabled: false });
    // Several ready: the line is said before one is chosen, and only for the chosen one after.
    const two = lacking(SENT, [GPU, SECOND]);
    expect(asideText(decide(two, NEEDS, "auto"))).toBe(LINE);
    expect(asideText(decide(two, NEEDS, "auto", SECOND.id))).toBeNull();
    expect(asideText(decide(two, NEEDS, "main"))).toBeNull();
  });

  it("a dataset over the limit, a missing plugin and another version of it refuse the worker", () => {
    const large = decide(lacking({ missing_dataset: { ...DATASET, sent: false } }), NEEDS, GPU.id);
    expect(large).toMatchObject({ verdict: { kind: "refused", lack: { what: "dataset", id: "vnx-1d" } }, target: null, sending: [] });
    // The plugin refuses also when the main would send the dataset.
    const plugin = decide(lacking({ ...SENT, missing_plugin: PLUGIN }), NEEDS, GPU.id);
    expect(plugin).toMatchObject({ verdict: { kind: "refused", lack: { what: "plugin" } }, target: null, sending: [] });
    expect(lackText("gpu-box", { what: "plugin", ...PLUGIN })).toBe("gpu-box lacks plugin vth-ta-extra 1.2.0.");
    expect(lackText("gpu-box", { what: "plugin", ...PLUGIN, has: "1.1.0" })).toBe("gpu-box has plugin vth-ta-extra 1.1.0; this job needs 1.2.0.");
    const auto = decide(lacking({ missing_plugin: PLUGIN }), NEEDS, "auto");
    expect(auto.verdict.kind).toBe("main_fallback");
    expect(asideText(auto)).toBe("gpu-box: lacks plugin vth-ta-extra.");
  });

  it("a worker that does not answer is unchecked, never missing something", () => {
    const answer = options([GPU, LAPTOP]);
    expect(asideText(decide(answer, NEEDS, "auto"))).toBe("old-laptop: unchecked, not asked.");
    expect(placeOptions(answer).at(-1)).toMatchObject({ label: "old-laptop", detail: "Unchecked: not asked", disabled: true });
    expect(reasonText(decide(answer, NEEDS, LAPTOP.id), "workstation")).toMatch(/A named worker is never swapped/);
  });
});

describe("the commands", () => {
  it("an optimization and a download carry the --on words", () => {
    expect(optimizeJobArgv({ alpha: "momentum", dataset: "vnx-1d", on: ["--on", "auto"] })).toEqual(expect.arrayContaining(["--on", "auto"]));
    expect(downloadArgv({ dataset_id: "btc", source: "binance", market: "spot", symbols: ["BTCUSDT"], on: ["--on", GPU.id] }).slice(-2)).toEqual(["--on", GPU.id]);
    expect(downloadArgv({ dataset_id: "btc", source: "binance", market: "spot", symbols: ["BTCUSDT"] })).not.toContain("--on");
  });

  it("the answer's dispatch block and the placement notice say where the job went", () => {
    expect(dispatchedOf({ job_id: "job_1", where: "gpu-box (n_gpu)", placement: "only ready worker: gpu-box", worker_id: "n_gpu" })).toEqual({
      job_id: "job_1",
      where: "gpu-box",
      reason: "only ready worker: gpu-box",
      ended: true,
    });
    expect(dispatchedOf("placement: only ready worker: gpu-box (job job_3)")).toEqual({ job_id: "job_3", where: "gpu-box", reason: "only ready worker: gpu-box", ended: false });
    expect(dispatchedOf("placement: main: no worker added (job job_2)")).toEqual({ job_id: "job_2", where: "the main", reason: "main: no worker added", ended: false });
    expect(dispatchedOf("downloaded 3 symbols")).toBeNull();
  });
});

describe("the block on a form", () => {
  afterEach(cleanup);
  const ASK: JobAsk = { kind: "optimize", alpha: "momentum", dataset: "vnx-1d" };

  function Form({ ask, read, onArgs }: { ask: JobAsk; read: () => Promise<PlacementOptions>; onArgs: (args: string[]) => void }) {
    // A page's wiring is one object for its life: a new `api` each render would read the workers again.
    const [wiring] = useState(() => ({ api: { options: read }, onOpenJob: vi.fn(), copy: vi.fn() }));
    const place = usePlacement(wiring, ask);
    if (!place) {
      return null;
    }
    onArgs(place.args);
    return (
      <>
        <PlacementBlock model={place.model} view={place.view} on={place.on} />
        <button type="button" onClick={() => place.placed("placement: only ready worker: gpu-box (job job_9)")}>
          started
        </button>
        <button type="button" onClick={() => place.placed({ job_id: "job_9", where: "gpu-box (n_gpu)", placement: "only ready worker: gpu-box" })}>
          answered
        </button>
        <PlacedLine model={place.model} on={place.on} />
      </>
    );
  }

  it("reads the workers, says the reason, gives the --on words, and the line where the job went", async () => {
    const seen: string[][] = [];
    render(<Form ask={ASK} read={async () => options()} onArgs={(args) => seen.push(args)} />);
    await act(async () => {
      await Promise.resolve();
    });
    expect(screen.getByText("Auto: only ready worker, gpu-box.")).toBeInTheDocument();
    expect(seen.at(-1)).toEqual(["--on", "auto"]);
    fireEvent.click(screen.getByRole("button", { name: "started" }));
    expect(screen.getByText("Running on gpu-box.")).toBeInTheDocument();
    // The command answers when the job is over.
    fireEvent.click(screen.getByRole("button", { name: "answered" }));
    expect(screen.getByText("Ran on gpu-box.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Open job/ })).toBeInTheDocument();
  });

  it("workers that could not be read: the job runs on this main, with no flag", async () => {
    const seen: string[][] = [];
    render(<Form ask={ASK} read={() => Promise.reject(new Error("x"))} onArgs={(args) => seen.push(args)} />);
    await act(async () => {
      await Promise.resolve();
    });
    expect(screen.getByText(/It runs on this main\./)).toBeInTheDocument();
    expect(seen.at(-1)).toEqual([]);
  });

  it("a read that fails after a change drops the answer of the job before: no flag", async () => {
    const seen: string[][] = [];
    const read = vi.fn(async (ask: JobAsk) => (ask.dataset === "vnx-1d" ? options() : Promise.reject(apiError("CONFIG_ERROR", "no such dataset."))));
    const page = (ask: JobAsk) => <Form ask={ask} read={read as unknown as () => Promise<PlacementOptions>} onArgs={(args) => seen.push(args)} />;
    const { rerender } = render(page(ASK));
    await waitFor(() => expect(seen.at(-1)).toEqual(["--on", "auto"]));
    rerender(page({ ...ASK, dataset: "other" }));
    expect(await screen.findByText("The workers could not be read: no such dataset. It runs on this main.")).toBeInTheDocument();
    expect(seen.at(-1)).toEqual([]);
    expect(read).toHaveBeenCalledTimes(2);
  });

  it("a plugin a worker lacks: the refusal with the install command to copy, and back to Auto", async () => {
    const plugin = { id: "vth-ta-extra", version: "1.2.0", has: "1.1.0", install: "vth plugins install vth-ta-extra" };
    const answer = options([GPU], { fits: [{ worker_id: GPU.id, checked: true, missing_dataset: null, missing_plugin: plugin }] });
    render(<Form ask={ASK} read={async () => answer} onArgs={vi.fn()} />);
    fireEvent.click(await screen.findByRole("combobox", { name: /Run on/ }));
    fireEvent.click(await screen.findByRole("option", { name: /gpu-box/ }));
    expect(await screen.findByText(/gpu-box has plugin vth-ta-extra 1\.1\.0; this job needs 1\.2\.0\. Install it at gpu-box's own console:/)).toBeInTheDocument();
    expect(screen.getByText("vth plugins install vth-ta-extra")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Choose another" }));
    expect(await screen.findByText("Main: no worker ready.")).toBeInTheDocument();
  });

  it("a seat that may not ask: no control, it runs on the main", async () => {
    render(<Form ask={ASK} read={async () => options([], { refused: true })} onArgs={vi.fn()} />);
    await act(async () => {
      await Promise.resolve();
    });
    expect(screen.getByText(/From a remote it runs on workstation, the main/)).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Run on" })).toBeNull();
  });
});
