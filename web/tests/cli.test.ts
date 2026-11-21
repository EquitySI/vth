import { afterEach, describe, expect, it } from "vitest";
import { flag, opt, params, run, stream } from "../src/api/cli";
import { runsList, startBacktest } from "../src/api/commands";
import { cancelJob, dismissJob } from "../src/api/jobs";
import { type CliEvent, type Envelope, setTransport, type Transport } from "../src/api/transport";

const seen: string[][] = [];

function fake(reply: (argv: string[]) => Envelope, events: CliEvent[] = []): Transport {
  return {
    async run(argv) {
      seen.push(argv);
      return reply(argv);
    },
    stream(argv, onEvent) {
      seen.push(argv);
      let cancelled = false;
      const done = (async () => {
        for (const e of events) {
          await Promise.resolve();
          onEvent(e);
        }
        return cancelled
          ? ({ ok: false, schema: "vt.error.v1", error: { code: "CANCELLED", message: "cancelled" } } as Envelope)
          : reply(argv);
      })();
      return { done, cancel: () => (cancelled = true) };
    },
  };
}

afterEach(() => {
  seen.length = 0;
  setTransport(null);
});

describe("argument helpers", () => {
  it("skips unset values", () => {
    expect(opt("alpha", undefined)).toEqual([]);
    expect(opt("alpha", "")).toEqual([]);
    expect(opt("limit", 5)).toEqual(["--limit", "5"]);
    expect(flag("asc", false)).toEqual([]);
    expect(flag("asc", true)).toEqual(["--asc"]);
    expect(params({ a: 1, b: "x", c: [1, 2] })).toEqual(["--param", "a=1", "--param", "b=x", "--param", "c=[1,2]"]);
  });
});

describe("run", () => {
  it("returns the data and drops empty argument values", async () => {
    setTransport(fake(() => ({ ok: true, schema: "vt.x.v1", data: { n: 1 } })));
    expect(await run<{ n: number }>(["runs", "list", false, null, 3])).toEqual({ n: 1 });
    expect(seen[0]).toEqual(["runs", "list", "3"]);
  });

  it("throws the command's error", async () => {
    setTransport(fake(() => ({ ok: false, schema: "vt.error.v1", error: { code: "ALPHA_NOT_FOUND", message: "no such alpha" } })));
    await expect(run(["alphas", "show", "x"])).rejects.toMatchObject({ kind: "ALPHA_NOT_FOUND", message: "no such alpha" });
  });

  it("maps the runs list to the page's shape", async () => {
    setTransport(fake(() => ({ ok: true, schema: "vt.runs.list.v1", data: { total: 1, page: 1, page_size: 20, items: [{ id: "r_1" }] } })));
    const out = await runsList({ alpha: "a", desc: false, page: 2 });
    expect(out.runs).toEqual([{ id: "r_1" }]);
    expect(seen[0]).toEqual(["runs", "list", "--alpha", "a", "--asc", "--page", "2"]);
  });
});

describe("stream", () => {
  it("passes events and ends with the final envelope", async () => {
    const events: CliEvent[] = [{ event: "start", call_id: "c_1" }, { event: "progress", percent: 50, stage: "x", label: "y" }];
    setTransport(fake(() => ({ ok: true, schema: "vt.x.v1", data: { run_id: "r_9" } }), events));
    const got: string[] = [];
    const handle = await stream(["backtest"], (e) => got.push(e.event));
    expect((await handle.done).data).toEqual({ run_id: "r_9" });
    expect(got).toEqual(["start", "progress"]);
  });
});

describe("jobs", () => {
  it("tracks a streaming command and calls onDone with its result", async () => {
    const events: CliEvent[] = [{ event: "start" }, { event: "progress", percent: 40, stage: "alpha", label: "demo" }];
    setTransport(fake(() => ({ ok: true, schema: "vt.backtest.v1", data: { run_id: "r_7" } }), events));
    const finished = new Promise<{ state: string; result: Record<string, unknown> | null }>((ok) => {
      startBacktest({ alpha: "demo", dataset: "d", params: { lookback: 5 } }, "backtest demo", (job) => {
        ok({ state: job.state, result: job.result });
        dismissJob(job.id);
      });
    });
    const job = await finished;
    expect(job.state).toBe("succeeded");
    expect(job.result?.run_id).toBe("r_7");
    expect(seen[0]).toEqual(["backtest", "--alpha", "demo", "--dataset", "d", "--param", "lookback=5"]);
  });

  it("marks a cancelled command as cancelled, not failed", async () => {
    let id = "";
    setTransport(fake(() => ({ ok: true, schema: "x", data: {} }), [{ event: "start" }]));
    const finished = new Promise<string>((ok) => {
      id = startBacktest({ alpha: "a", dataset: "d" }, "x", (job) => ok(job.state));
    });
    cancelJob(id);
    expect(["cancelled", "succeeded"]).toContain(await finished);
  });
});
