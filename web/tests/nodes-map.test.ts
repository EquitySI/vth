import { describe, expect, it } from "vitest";
import { MAX_STARTS, NOT_AVAILABLE, chainOf, colonGroups, compareVersions, detailOf, jobKindOf, jobOf, mainOf, readyOf, reconnectOf, ruleOf, startsOf, workerOf, workerState } from "../src/api/nodes-map";
import { DONE_JOB, FP, GONE, GPU, GPU_REPORT, LAPTOP, MAIN_ID, MAIN_JOB, MAIN_REPORT, RUNNING_JOB, jobRow } from "./fixtures/workers";

// The answers of `vth nodes` and `vth jobs` in the words of the Workers and Jobs screens (DIST-06): the main is the
// source of truth, a worker that did not answer is unverifiable (never "missing"), and a field no command gives yet is
// drawn as not available.

const MAIN = { from: "main" as const, remote_name: null, linked: true, as_of: null };
const REMOTE = { from: "remote" as const, remote_name: "this browser", linked: true, as_of: null };

describe("a worker", () => {
  it("maps the main's states: unverifiable is offline, an unknown state is checking, revoked wins", () => {
    expect(workerState(GPU)).toBe("connected");
    expect(workerState(LAPTOP)).toBe("offline");
    expect(workerState({ state: "incompatible", revoked: false })).toBe("incompatible");
    expect(workerState({ state: "connected", revoked: true })).toBe("revoked");
    expect(workerState({ state: "new", revoked: false })).toBe("checking");
  });

  it("counts its running jobs, shows the fingerprint in groups, and leaves the GAP fields empty", () => {
    const worker = workerOf(GPU, [RUNNING_JOB, DONE_JOB], GPU_REPORT);
    expect(worker).toMatchObject({ id: GPU.id, name: "gpu-box", url: "100.101.102.140:8765", state: "connected", facts_current: true });
    expect(worker.load).toEqual({ running: 1, capacity: null });
    expect(worker.fingerprint).toBe((FP.toUpperCase().match(/../g) ?? []).join(":"));
    expect(worker.facts).toMatchObject({ version: "0.9.4", protocol: { min: 1, max: 1 }, os: null, datasets: 1, plugins: 1 });
    expect(worker).toMatchObject({ paired_by: null, revoked_by: null, skew: null, spool: null });
  });

  it("an offline worker has no load and says why in the main's words", () => {
    const worker = workerOf(LAPTOP, [RUNNING_JOB]);
    expect(worker.load).toBeNull();
    expect(worker.reason).toBe("did not answer");
    expect(workerOf(GONE, []).state).toBe("revoked");
  });

  it("a fingerprint the main does not have is not available", () => {
    expect(colonGroups(null)).toBe(NOT_AVAILABLE);
    expect(colonGroups("ab:cd")).toBe("AB:CD");
  });
});

describe("a worker as of its last check", () => {
  const facts = { version: "0.9.3", protocol: { min: 1, max: 1 }, os: "Linux 6.8", datasets: 3, plugins: 2 };
  const kept = { ...LAPTOP, facts, facts_current: false, last_ready_at: "2026-12-19T09:58:00Z", spool: { count: 3, bytes: 41_000_000, cap: 200_000_000 } };

  it("a worker the main dials again is reconnecting, at its try", () => {
    const node = { ...GPU, state: "reconnecting", reason: "no answer to try 2 of 5: connection refused" };
    expect(workerState(node)).toBe("reconnecting");
    expect(reconnectOf(node.reason)).toEqual({ attempt: 2, of: 5 });
    expect(reconnectOf("did not answer")).toBeNull();
    expect(workerOf(node, [])).toMatchObject({ state: "reconnecting", reason: "no answer: try 2 of 5", reconnect: { attempt: 2, of: 5 } });
  });

  it("keeps the facts and the spool of the last good check, with when it was", () => {
    const worker = workerOf(kept, []);
    expect(worker).toMatchObject({ facts_current: false, facts_at: "2026-12-19T09:58:00Z" });
    expect(worker.facts).toMatchObject({ version: "0.9.3", protocol: { min: 1, max: 1 }, os: "Linux 6.8", datasets: 3, plugins: 2 });
    expect(worker.spool).toEqual({ results: 3, bytes: 41_000_000, cap_bytes: 200_000_000 });
    expect(workerOf({ ...kept, spool: { count: 0, bytes: 0, cap: 200_000_000 } }, []).spool).toBeNull();
  });

  it("an answer now wins over what the main kept", () => {
    const worker = workerOf({ ...kept, state: "connected" }, [], GPU_REPORT);
    expect(worker.facts?.version).toBe("0.9.4");
  });

  it("takes its capacity from the main's row", () => {
    expect(workerOf({ ...GPU, capacity: 2 }, [RUNNING_JOB], GPU_REPORT).load).toEqual({ running: 1, capacity: 2 });
  });
});

describe("the main", () => {
  it("is named by its own report, with its protocol range and counts", () => {
    const node = mainOf(MAIN_ID, MAIN_REPORT, [MAIN_JOB], "127.0.0.1:8765");
    expect(node).toMatchObject({ id: MAIN_ID, name: "workstation", version: "0.9.4", protocol: { min: 1, max: 1 }, os: NOT_AVAILABLE, datasets: 2, plugins: 1 });
    expect(node.accepts).toEqual({ min: "1", max: "1" });
  });
});

describe("readiness", () => {
  it("compares the worker with the main: a missing dataset, an older plugin and its install command", () => {
    const ready = readyOf(GPU.id, GPU_REPORT, MAIN_REPORT, "2026-12-19T10:00:00Z", true);
    expect(ready.datasets.map((one) => [one.id, one.match])).toEqual([
      ["vnx-1d", "matches"],
      ["btc-1h", "missing"],
    ]);
    expect(ready.plugins).toEqual([{ id: "vth-ta-extra", version: "1.1.0", main_version: "1.2.0", match: "older", install: "vth plugins install vth-ta-extra" }]);
  });

  it("keeps the id and the tier the row of a package carries, and its command by the package's name", () => {
    const package_ = { name: "vth-data-bybit", version: "1.0.0", display: "equitysi.bybit", tier: "official" };
    const read = (row: typeof package_ | (Omit<typeof package_, "tier"> & { tier?: string })) => readyOf(GPU.id, { ...GPU_REPORT, plugins: [] }, { ...MAIN_REPORT, plugins: [row] }, "2026-12-19T10:00:00Z", true).plugins[0];
    expect(read(package_)).toMatchObject({ id: "vth-data-bybit", display: "equitysi.bybit", tier: "official", install: "vth plugins install vth-data-bybit" });
    // A tier this page does not know is no tier: the row is drawn as one without it.
    expect(read({ ...package_, tier: "partner" })?.tier).toBeUndefined();
    expect(read({ name: "vth-data-bybit", version: "1.0.0", display: "equitysi.bybit" })?.tier).toBeUndefined();
  });

  it("orders versions by their numbers", () => {
    expect(compareVersions("0.10.0", "0.9.4")).toBe(1);
    expect(compareVersions("1.2", "1.2.0")).toBe(0);
    expect(compareVersions("1.1.9", "1.2.0")).toBe(-1);
  });
});

describe("a job", () => {
  it("reads the placement rule from the reason the main kept", () => {
    expect(ruleOf("only ready worker: gpu-box")).toBe("only_ready");
    expect(ruleOf("named by you: gpu-box")).toBe("named");
    expect(ruleOf("main: named by you")).toBe("named");
    expect(ruleOf("main: no worker ready (n_lap: unverifiable)")).toBe("main_fallback");
    expect(jobOf(MAIN_JOB).placement).toMatchObject({ asked: "auto", rule: "main_fallback", target: "main" });
  });

  it("names the kind of each command; others are other", () => {
    expect(["backtest", "optimize", "data download", "check", "bots command", "paper start"].map(jobKindOf)).toEqual(["backtest", "optimize", "data_download", "alpha_check", "schedule", "other"]);
  });

  it("a cancel asked and not yet seen is stop unknown", () => {
    expect(jobOf(jobRow({ id: "j1", cancel_requested: true })).stop).toBe("stop_unknown");
    expect(jobOf(jobRow({ id: "j2", cancel_requested: true, state: "cancelled" })).stop).toBeNull();
  });

  it("follows retries back to the first attempt", () => {
    const first = jobRow({ id: "j_a", state: "failed", attempts: 1 });
    const second = jobRow({ id: "j_b", retry_of: "j_a", state: "failed", attempts: 2 });
    const third = jobRow({ id: "j_c", retry_of: "j_b", attempts: 3 });
    const chain = chainOf(third, [third, second, first]);
    expect(chain.map((one) => one.id)).toEqual(["j_a", "j_b", "j_c"]);
    expect(jobOf(third, chain).attempts.map((one) => one.n)).toEqual([1, 2, 3]);
  });

  it("the page: the log, the result's hash and import time, and the starts of a worker's job", () => {
    const log = [
      { at: "2026-12-19T09:58:00Z", text: "loading btc-1h", error: false },
      { at: "2026-12-19T09:59:00Z", text: "KeyError: close", error: true },
    ];
    const row = jobRow({ id: "j_h", state: "failed", result_ref: "r_9", result_sha256: "ab".repeat(32), imported_at: "2026-12-19T10:00:00Z", starts: 2, failed_starts: 1, log, error: { code: "ALPHA_ERROR", message: "KeyError" } });
    const detail = detailOf(row, [row], null, "workstation", MAIN, {});
    expect(detail.log).toEqual(log);
    expect(detail.error?.last_lines).toEqual(["KeyError: close"]);
    expect(detail.result).toMatchObject({ hash: "ab".repeat(32), hash_ok: true, imported_at: "2026-12-19T10:00:00Z" });
    expect(detail.starts).toEqual({ count: 2, failed: 1, max: MAX_STARTS });
    expect(startsOf({ worker_id: null, starts: 1, failed_starts: 0 })).toBeNull();
  });

  it("the page: no log tail and no result hash yet, and only the main's console retries", () => {
    const detail = detailOf(DONE_JOB, [DONE_JOB], null, "workstation", MAIN, {});
    expect(detail.log).toEqual([]);
    expect(detail.result).toMatchObject({ run_id: "r_7f3a", hash: NOT_AVAILABLE });
    expect(detail.retryable).toBe(true);
    expect(detail.heartbeat_window_s).toBe(90);
    expect(detailOf(DONE_JOB, [DONE_JOB], null, "workstation", REMOTE, {}).retryable).toBe(false);
    expect(detailOf(jobRow({ id: "p", command: "paper start" }), [], null, "workstation", MAIN, {}).retryable).toBe(false);
  });
});
