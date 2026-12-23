import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { downloadArgv } from "../src/api/datasets";
import { workerOf } from "../src/api/nodes-map";
import { optimizeJobArgv } from "../src/api/runs";
import type { JobAsk, PlacementOptions } from "../src/design/contract/workers";
import { dispatchedOf } from "../src/screens/workers/placement/model";
import { decide, onWords } from "../src/screens/workers/placement/placement";
import { PlacedLine, PlacementBlock } from "../src/screens/workers/placement/PlacementBlock";
import { usePlacement } from "../src/screens/workers/placement/usePlacement";
import { GPU, LAPTOP } from "./fixtures/workers";

// "Run on" (DIST-06): the placement rules the form draws, the `--on` words the form adds to its command, and the line
// the command's answer turns into. The main places the job itself by the same rules.

vi.setConfig({ testTimeout: 30_000 });

const MAIN_VIEW = { from: "main" as const, remote_name: null, linked: true, as_of: null };
const NEEDS = { kind: "optimize" as const, datasets: [], plugins: [], needs_login: false };
const SECOND = { ...GPU, id: "n_gpu0000000002", name: "gpu-two" };

function options(workers = [GPU, LAPTOP], partial: Partial<PlacementOptions> = {}): PlacementOptions {
  const rows = workers.map((node) => workerOf(node, []));
  return {
    main_name: "workstation",
    needs: NEEDS,
    workers: rows,
    fits: rows.map((one) => ({ worker_id: one.id, checked: one.state !== "checking", missing_dataset: null, missing_plugin: null })),
    viewed_from: MAIN_VIEW,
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
    expect(decision.unchecked).toEqual([]);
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
    render(<Form ask={{ kind: "optimize", datasets: ["vnx-1d"], source: null }} read={async () => options()} onArgs={(args) => seen.push(args)} />);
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
    render(<Form ask={{ kind: "optimize", datasets: [], source: null }} read={() => Promise.reject(new Error("x"))} onArgs={(args) => seen.push(args)} />);
    await act(async () => {
      await Promise.resolve();
    });
    expect(screen.getByText(/It runs on this main\./)).toBeInTheDocument();
    expect(seen.at(-1)).toEqual([]);
  });

  it("from a remote: no control, it runs on the main", async () => {
    const remote = options([], { viewed_from: { from: "remote", remote_name: "this browser", linked: true, as_of: null } });
    render(<Form ask={{ kind: "optimize", datasets: [], source: null }} read={async () => remote} onArgs={vi.fn()} />);
    await act(async () => {
      await Promise.resolve();
    });
    expect(screen.getByText(/From a remote it runs on workstation, the main/)).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Run on" })).toBeNull();
  });
});
