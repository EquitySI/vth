import { afterEach, describe, expect, it } from "vitest";
import { ApiError } from "../src/api/cli";
import { addError, forgetViewer, jobsPagesApi, placementOptions, viewer, workersApi } from "../src/api/nodes";
import { NotPairedError, setTransport } from "../src/api/transport";
import { AddWorkerError } from "../src/design/contract/workers";
import { DATASET, FP, GPU, LACKS_DATASET, LACKS_PLUGIN, LAPTOP, NEEDED, OTHER_FP, RUNNING_JOB, installMain, jobRow, main, placeRow, placesData, sentOf } from "./fixtures/workers";

// The workers and jobs calls of the web over `vth nodes` and `vth jobs` (DIST-06), on a fake transport: what each call
// sends, and how the main's refusals reach the screens.

afterEach(() => {
  setTransport(null);
  forgetViewer();
});

describe("who looks", () => {
  // The page is served from localhost in these tests: the host name never decides, the main's answer does.
  const answering = (run: (argv: readonly string[]) => Promise<unknown>) =>
    setTransport({ run: (argv) => run(argv.map(String)) as never, stream: () => ({ cancel() {}, done: new Promise(() => undefined) }) });

  it("is the main's own console when the main answers nodes self", async () => {
    const state = main();
    installMain(state);
    expect(location.hostname).toBe("localhost");
    expect((await viewer()).from).toBe("main");
    expect(sentOf(state, "nodes self")).toHaveLength(1);
  });

  it("is a remote when the main's gateway refuses nodes self, even on a loopback address", async () => {
    installMain(main({ remote: true }));
    expect((await viewer()).from).toBe("remote");
  });

  it("is a remote for a browser the main no longer knows", async () => {
    answering(() => Promise.reject(new NotPairedError()));
    expect((await viewer()).from).toBe("remote");
  });

  it("is the main's own console when the command ran and failed there", async () => {
    answering(() => Promise.reject(new ApiError("CONFIG_ERROR", "no node identity yet")));
    expect((await viewer()).from).toBe("main");
  });

  it("asks the main once per page, and again after a network failure", async () => {
    let calls = 0;
    answering(() => {
      calls += 1;
      return Promise.reject(new TypeError("Failed to fetch"));
    });
    expect((await viewer()).from).toBe("remote");
    installMain(main());
    expect((await viewer()).from).toBe("main");
    expect((await viewer()).from).toBe("main");
    expect(calls).toBe(1);
  });
});

describe("the workers", () => {
  it("lists this main first, then every worker the main added", async () => {
    const state = main();
    installMain(state);
    const list = await workersApi.list();
    expect(list.main).toMatchObject({ name: "workstation", datasets: 2 });
    expect(list.workers.map((one) => [one.name, one.state])).toEqual([
      ["gpu-box", "connected"],
      ["old-laptop", "offline"],
      ["spare", "revoked"],
    ]);
    expect(sentOf(state, "nodes list")).toHaveLength(1);
  });

  it("compares a worker's datasets and plugins with the main's, and an offline worker with nothing", async () => {
    installMain(main());
    const ready = await workersApi.ready(GPU.id);
    expect(ready.current).toBe(true);
    expect(ready.datasets.find((one) => one.id === "btc-1h")?.match).toBe("missing");
    const offline = await workersApi.ready(LAPTOP.id);
    expect(offline).toMatchObject({ current: false, datasets: [], plugins: [] });
  });

  it("adds a worker with its address, the code and the pinned fingerprint, in one call", async () => {
    const state = main();
    installMain(state);
    const added = await workersApi.add({ url: "100.101.102.150:8765", code: "ABCD-EFGH", fingerprint: FP, name: "" });
    expect(sentOf(state, "nodes add")).toEqual([["nodes", "add", "https://100.101.102.150:8765", "--code", "ABCD-EFGH", "--fp", FP]]);
    expect(added.name).toBe("render-node");
  });

  it("revokes a worker and says which running jobs could not be confirmed stopped", async () => {
    const state = main();
    installMain(state);
    const answer = await workersApi.revoke(GPU.id);
    expect(sentOf(state, "nodes revoke")).toEqual([["nodes", "revoke", GPU.id]]);
    expect(answer).toEqual({ worker_id: GPU.id, unverifiable: [] });
  });

  it("renames a worker with nodes rename and shows the main's answer", async () => {
    const state = main();
    installMain(state);
    const renamed = await workersApi.rename(GPU.id, "gpu-2");
    expect(sentOf(state, "nodes rename")).toEqual([["nodes", "rename", GPU.id, "--name", "gpu-2"]]);
    expect(renamed.name).toBe("gpu-2");
  });

  it("checks a worker with nodes add --check before anything is stored", async () => {
    const state = main();
    installMain(state);
    const probe = await workersApi.probe("100.101.102.150:8765", "ABCD-EFGH", FP);
    expect(sentOf(state, "nodes add")).toEqual([["nodes", "add", "https://100.101.102.150:8765", "--code", "ABCD-EFGH", "--fp", FP, "--check"]]);
    expect(probe).toMatchObject({ hostname: "render-node", code_seconds_left: expect.any(Number) });
    expect(probe.fingerprint).toMatch(/^[0-9A-F]{2}(:[0-9A-F]{2}){31}$/);
  });

  it("adds a worker under the name typed", async () => {
    const state = main();
    installMain(state);
    await workersApi.add({ url: "100.101.102.150:8765", code: "ABCD-EFGH", fingerprint: FP, name: "lab-gpu" });
    expect(sentOf(state, "nodes add")).toEqual([["nodes", "add", "https://100.101.102.150:8765", "--code", "ABCD-EFGH", "--fp", FP, "--name", "lab-gpu"]]);
  });

  it("filters jobs at the main: state, worker and kind are sent with jobs list", async () => {
    const state = main();
    installMain(state);
    await jobsPagesApi.list(undefined, { state: "failed", worker: GPU.id, kind: "backtest" });
    expect(sentOf(state, "jobs list")).toEqual([["jobs", "list", "--limit", "200", "--state", "failed", "--worker", GPU.id, "--kind", "backtest"]]);
  });
});

describe("the refusals of nodes add", () => {
  const refused = (message: string) => addError(new ApiError("ERROR", message));

  it("a certificate with another fingerprint stops the flow and shows what answered", () => {
    const error = refused(`the certificate of 100.101.102.150:8765 has fingerprint ${OTHER_FP}, not the pinned ${FP}`);
    expect(error).toBeInstanceOf(AddWorkerError);
    expect(error).toMatchObject({ kind: "FINGERPRINT_DIFFERS", detail: { seen: (OTHER_FP.toUpperCase().match(/../g) ?? []).join(":") } });
  });

  it("a wrong code, a worker that does not answer, and a remote that may not add", () => {
    expect(refused("the worker refused the code")).toMatchObject({ kind: "CODE_WRONG" });
    expect(refused("the worker at 100.101.102.150:8765 did not answer")).toMatchObject({ kind: "UNREACHABLE" });
    expect(refused("the gateway failed (403)")).toMatchObject({ kind: "NOT_AT_CONSOLE" });
  });

  it("reads the main's codes: tries left, a used code, the wait, a clash, a taken name", () => {
    const coded = (code: string, message: string) => addError(new ApiError(code, message));
    expect(coded("PAIR_CODE_WRONG", "the worker refused the code: it is wrong (2 tries left)")).toMatchObject({ kind: "CODE_WRONG", detail: { attempts_left: 2 } });
    expect(coded("PAIR_CODE_USED", "the code was already used")).toMatchObject({ kind: "CODE_USED" });
    expect(coded("PAIR_CODE_EXPIRED", "the code expired")).toMatchObject({ kind: "CODE_EXPIRED" });
    expect(coded("PAIR_RATE_LIMITED", "the worker takes no code for 42 s: too many wrong codes")).toMatchObject({ kind: "RATE_LIMITED", detail: { retry_after: 42 } });
    expect(coded("NODE_ID_CLASH", "worker n_gpu0000000001 is already added as gpu-box at https://100.101.102.140:8765; run vth nodes reset-id")).toMatchObject({ kind: "NODE_ID_CLASH", detail: { worker: "gpu-box" } });
    expect(coded("NAME_TAKEN", "the name 'spare' is taken by worker n_spare00000003; choose another")).toMatchObject({ kind: "NAME_TAKEN", detail: { worker: "n_spare00000003" } });
  });

  it("a version the other side does not speak names the side to update and both protocols", () => {
    const error = addError(new ApiError("CONFIG_ERROR", "the worker speaks node protocol 2 and this main speaks 1 to 1 (vth 0.9.4): update the main"));
    expect(error).toMatchObject({ kind: "VERSION_SKEW", detail: { side: "main", version: "protocol 2", needs: { min: "protocol 1", max: "protocol 1" } } });
  });

  it("anything else reaches the screen as it is", () => {
    const error = new ApiError("ERROR", "disk full");
    expect(addError(error)).toBe(error);
  });
});

describe("the jobs", () => {
  it("lists the jobs with the machines they ran on, the main first", async () => {
    installMain(main());
    const answer = await jobsPagesApi.list();
    expect(answer.jobs.map((one) => one.state)).toEqual(["running", "succeeded", "failed", "succeeded"]);
    expect(answer.machines.map((one) => one.id)).toEqual(["main", GPU.id, LAPTOP.id, "n_gone000000003"]);
  });

  it("cancels a job and reads it again", async () => {
    const state = main();
    installMain(state);
    const answer = await jobsPagesApi.cancel(RUNNING_JOB.id);
    expect(sentOf(state, "jobs cancel")).toEqual([["jobs", "cancel", RUNNING_JOB.id]]);
    expect(answer.answer).toBe("cancelled");
    expect(answer.detail.job.state).toBe("cancelled");
  });

  it("retries a job with jobs retry and opens the new job", async () => {
    const state = main();
    installMain(state);
    const detail = await jobsPagesApi.retry(RUNNING_JOB.id, "auto");
    expect(sentOf(state, "jobs retry")).toEqual([["jobs", "retry", RUNNING_JOB.id, "--on", "auto"]]);
    expect(detail.job.id).toBe("job_retry00005");
  });

  it("a retry of a job that runs on the main only names no placement", async () => {
    const check = jobRow({ id: "job_check00006", command: "check", argv: ["check", "--alpha", "momentum"], target: "main", worker_id: null, state: "failed" });
    const state = main({ jobs: [check] });
    installMain(state);
    await jobsPagesApi.retry(check.id, GPU.id).catch(() => undefined);
    expect(sentOf(state, "jobs retry")).toEqual([["jobs", "retry", check.id]]);
    expect(await jobsPagesApi.retryTargets(check.id)).toEqual([expect.objectContaining({ target: "main", verdict: "runs on the main only" })]);
  });

  it("offers auto, the main and each worker not revoked as retry targets (DIST-08)", async () => {
    installMain(main());
    const targets = await jobsPagesApi.retryTargets(RUNNING_JOB.id);
    expect(targets.map((one) => one.target)).toEqual(["auto", "main", GPU.id, LAPTOP.id]);
    expect(targets.find((one) => one.target === LAPTOP.id)).toMatchObject({ ready: false });
  });
});

describe("Run on", () => {
  const OPTIMIZE = { kind: "optimize" as const, alpha: "momentum", dataset: "vnx-1d" };

  it("asks the main once, with what the form starts, and no worker by itself", async () => {
    const state = main();
    installMain(state);
    await placementOptions(OPTIMIZE);
    await placementOptions({ kind: "setup", alpha: "momentum", dataset: null });
    await placementOptions({ kind: "download", alpha: null, dataset: "btc-1h" });
    expect(state.sent).toEqual([
      ["jobs", "places", "optimize", "--alpha", "momentum", "--dataset", "vnx-1d"],
      ["jobs", "places", "setup", "--alpha", "momentum"],
      ["jobs", "places", "download", "--dataset", "btc-1h"],
    ]);
  });

  it("a worker that has everything, and one that gave no answer: not checked, nothing missing", async () => {
    installMain(main());
    const options = await placementOptions(OPTIMIZE);
    expect(options).toMatchObject({ main_name: "workstation", refused: false, needs: { kind: "optimize", needs_login: false } });
    expect(options.workers).toEqual([
      { id: GPU.id, name: "gpu-box", state: "connected", reason: "answered at the last check", load: { running: 0, capacity: null } },
      { id: LAPTOP.id, name: "old-laptop", state: "offline", reason: "the worker gave no answer the main could check", load: null },
    ]);
    expect(options.fits).toEqual([
      { worker_id: GPU.id, checked: true, missing_dataset: null, missing_plugin: null },
      { worker_id: LAPTOP.id, checked: false, missing_dataset: null, missing_plugin: null },
    ]);
  });

  it("names the dataset and the plugin a worker lacks, with the hash, the size and the install command", async () => {
    const needs = { datasets: [NEEDED], plugins: [{ name: "vth-ta-extra", version: "1.2.0" }] };
    installMain(main({ places: placesData([placeRow(GPU, LACKS_DATASET), placeRow({ ...GPU, id: "n_two" }, LACKS_PLUGIN)], needs) }));
    const options = await placementOptions(OPTIMIZE);
    const dataset = { id: "vnx-1d", hash: DATASET.fingerprint, size_bytes: 2_400_000 };
    expect(options.needs).toEqual({ kind: "optimize", datasets: [dataset], plugins: [{ id: "vth-ta-extra", version: "1.2.0" }], needs_login: false });
    expect(options.fits.map((fit) => [fit.missing_dataset, fit.missing_plugin])).toEqual([
      [{ ...dataset, sent: true }, null],
      [null, { id: "vth-ta-extra", version: "1.2.0", has: null, install: "vth plugins install vth-ta-extra" }],
    ]);
    // What it lacks is said by the fit: the worker itself stays connected.
    expect(options.workers.map((one) => one.state)).toEqual(["connected", "connected"]);
  });

  it("a worker refused for another reason is incompatible, with its own reasons", async () => {
    const reasons = ["holds venue credentials", "it does not run optimize jobs: start it with vth serve --node"];
    installMain(main({ places: placesData([placeRow(GPU, { ok: false, reasons })]) }));
    expect((await placementOptions(OPTIMIZE)).workers).toMatchObject([{ state: "incompatible", reason: reasons.join("; ") }]);
  });

  it("a seat that may not ask has no control; any other failure is a failed read", async () => {
    installMain(main({ remote: true, forbidden: ["jobs places"] }));
    expect(await placementOptions(OPTIMIZE)).toMatchObject({ refused: true, workers: [], fits: [] });
    installMain(main({ refusing: { "jobs places": { code: "FORBIDDEN_COMMAND", message: "not allowed" } } }));
    expect(await placementOptions(OPTIMIZE)).toMatchObject({ refused: true });
    installMain(main({ failing: { "jobs places": "dataset 'x' not found" } }));
    await expect(placementOptions(OPTIMIZE)).rejects.toThrow("dataset 'x' not found");
  });

  it("a paired laptop that may ask gets the workers as the main's console does", async () => {
    installMain(main({ remote: true }));
    expect(await placementOptions(OPTIMIZE)).toMatchObject({ refused: false, workers: [{ id: GPU.id }, { id: LAPTOP.id }] });
  });
});
