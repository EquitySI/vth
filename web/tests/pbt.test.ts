import { describe, it, expect, beforeAll } from "vitest";
import path from "path";
import { pbtJson, pbtStream, PbtError } from "../src/lib/pbt";
import type { VtRunsListV1 } from "../src/lib/types.gen";

describe("Pbt Bridge Module (Spec 16 §5)", () => {
  beforeAll(() => {
    // Pin to pbt-stub script for deterministic tests
    const stubScript = path.resolve(__dirname, "../scripts/pbt-stub.js");
    process.env.PBT_BIN = `node ${stubScript}`;
  });

  it("successfully parses JSON output from pbtJson", async () => {
    const data = await pbtJson<VtRunsListV1["data"]>(["runs", "list"]);
    expect(data).toBeDefined();
    expect(data.items).toBeDefined();
    expect(Array.isArray(data.items)).toBe(true);
    expect(data.total).toBeGreaterThan(0);
  });

  it("throws PbtError on invalid command or non-zero exit", async () => {
    await expect(pbtJson(["invalid_non_existent_command"])).rejects.toThrow(PbtError);
    try {
      await pbtJson(["invalid_non_existent_command"]);
    } catch (err: any) {
      expect(err).toBeInstanceOf(PbtError);
      expect(err.code).toBeDefined();
    }
  });

  it("streams NDJSON events via pbtStream", async () => {
    const { events } = pbtStream(["backtest", "-a", "sample_momentum"]);
    const collected: any[] = [];

    for await (const evt of events) {
      collected.push(evt);
    }

    expect(collected.length).toBeGreaterThan(1);
    expect(collected[0].event).toBe("start");
    expect(collected[collected.length - 1].event).toBe("result");
    expect(collected[collected.length - 1].ok).toBe(true);
  });

  it("cancels running stream properly", async () => {
    const { events, cancel } = pbtStream(["optimize", "-a", "trend_atr"]);
    const collected: any[] = [];

    let count = 0;
    for await (const evt of events) {
      collected.push(evt);
      count++;
      if (count === 2) {
        cancel();
      }
    }

    const hasCancelled = collected.some((e) => e.event === "cancelled" || e.event === "error");
    expect(hasCancelled).toBe(true);
  });
});
