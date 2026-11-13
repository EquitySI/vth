import { describe, it, expect, beforeAll } from "vitest";
import path from "path";
import { jobs } from "../src/lib/jobs";

describe("Job Registry (Spec 16 §6)", () => {
  beforeAll(() => {
    const stubScript = path.resolve(__dirname, "../scripts/pbt-stub.js");
    process.env.PBT_BIN = `node ${stubScript}`;
  });

  it("creates and tracks backtest jobs", async () => {
    const job = jobs.createJob("backtest", {
      alpha: "sample_momentum",
      profile: "binance_spot",
    });

    expect(job).toBeDefined();
    expect(job.id).toBeDefined();
    expect(job.kind).toBe("backtest");

    const fetched = jobs.getJob(job.id);
    expect(fetched).toBeDefined();
    expect(fetched?.id).toBe(job.id);
  });

  it("enforces single active job per dataset name rule", () => {
    jobs.createJob("data_fetch", {
      name: "unique_dataset_test",
      symbols: ["BTCUSDT"],
      interval: "1h",
      from: "2025-01-01T00:00:00Z",
      to: "2025-02-01T00:00:00Z",
    });

    // Trying to create another job with the exact same dataset name should throw
    expect(() =>
      jobs.createJob("data_fetch", {
        name: "unique_dataset_test",
        symbols: ["ETHUSDT"],
        interval: "1h",
        from: "2025-01-01T00:00:00Z",
        to: "2025-02-01T00:00:00Z",
      })
    ).toThrow();
  });

  it("cancels running jobs", async () => {
    const job = jobs.createJob("optimize", {
      alpha: "trend_atr",
      profile: "binance_spot",
    });

    const success = jobs.cancelJob(job.id);
    expect(success).toBe(true);

    const updated = jobs.getJob(job.id);
    expect(updated?.status).toBe("cancelled");
  });
});
