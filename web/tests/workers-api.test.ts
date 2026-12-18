import { afterEach, describe, expect, it } from "vitest";
import { ApiError } from "../src/api/cli";
import { addError, jobsPagesApi, needsLogin, placementOptions, viewer, workersApi } from "../src/api/nodes";
import { setTransport } from "../src/api/transport";
import { AddWorkerError } from "../src/design/contract/workers";
import { FP, GPU, LAPTOP, MAIN_REPORT, OTHER_FP, RUNNING_JOB, installMain, jobRow, main, sentOf } from "./fixtures/workers";

// The workers and jobs calls of the web over `vth nodes` and `vth jobs` (DIST-06), on a fake transport: what each call
// sends, and how the main's refusals reach the screens.

afterEach(() => setTransport(null));

describe("who looks", () => {
  it("the web UI on the loopback address is the main's own console", async () => {
    expect((await viewer()).from).toBe("main");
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

  it("has no rename: no command renames a worker", async () => {
    await expect(workersApi.rename(GPU.id, "x")).rejects.toThrow(/no command renames/);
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
  it("a download from a source with a login stays on the main", () => {
    expect(needsLogin({ kind: "data_download", datasets: [], source: "yahoo" })).toBe(false);
    expect(needsLogin({ kind: "data_download", datasets: [], source: "yahoo,ssi" })).toBe(true);
    expect(needsLogin({ kind: "backtest", datasets: [], source: null })).toBe(false);
  });

  it("asks each worker whether it is ready; one that does not take the kind is incompatible with its reason", async () => {
    const state = main({ reports: { [GPU.id]: { ...MAIN_REPORT, node_id: GPU.id, accepts: ["backtest"], state: "connected" } } });
    installMain(state);
    const options = await placementOptions({ kind: "optimize", datasets: ["vnx-1d"], source: null });
    expect(sentOf(state, "nodes ready")).toEqual([
      ["nodes", "ready", GPU.id],
      ["nodes", "ready", LAPTOP.id],
    ]);
    const gpu = options.workers.find((one) => one.id === GPU.id);
    expect(gpu).toMatchObject({ state: "incompatible" });
    expect(gpu?.reason).toMatch(/does not run optimize jobs/);
    expect(options.fits.every((fit) => fit.missing_dataset === null && fit.missing_plugin === null)).toBe(true);
  });
});
