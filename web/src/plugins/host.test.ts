import { afterEach, describe, expect, it, vi } from "vitest";
import { createHost } from "./host";
import { MAX_MESSAGE_BYTES, PROTOCOL, RateLimit, checkRequest } from "./protocol";

const history = { datetime: ["2024-01-02T00:00:00Z"], symbol: ["AAA"], open: [1], high: [2], low: [0.5], close: [1.5], volume: [10] };

function make(permissions: string[] = ["market.read"]) {
  const sent: Record<string, any>[] = [];
  const titles: string[] = [];
  const reads = {
    datasets: vi.fn(async () => [{ id: "d1", source: "synthetic", market: "random-walk", interval: "1d", symbols: ["AAA"] }]),
    history: vi.fn(async () => history),
  };
  const host = createHost({
    name: "demo",
    version: "1.0.0",
    permissions,
    theme: () => "dark",
    reads,
    reply: (message) => sent.push(message),
    setTitle: (text) => titles.push(text),
  });
  return { host, sent, titles, reads };
}
const call = (id: number, method: string, params?: unknown) => ({ protocol: PROTOCOL, id, method, ...(params === undefined ? {} : { params }) });
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

afterEach(() => vi.useRealTimers());

describe("checkRequest", () => {
  it("accepts the six calls of host API 1 and nothing else", () => {
    expect(checkRequest(call(1, "hello")).ok).toBe(true);
    expect(checkRequest(call(2, "market.history", { dataset: "d1", limit: 5000 })).ok).toBe(true);
    for (const method of ["orders.place", "account.read", "fetch", "clipboard.read", "market.history2"]) {
      expect(checkRequest(call(3, method)).ok).toBe(false);
    }
  });
  it("refuses a bad limit, time or an extra field", () => {
    expect(checkRequest(call(1, "market.history", { dataset: "d1", limit: 5001 })).ok).toBe(false);
    expect(checkRequest(call(1, "market.history", { dataset: "d1", start: "yesterday" })).ok).toBe(false);
    expect(checkRequest(call(1, "market.history", { dataset: "d1", token: "x" })).ok).toBe(false);
    expect(checkRequest(call(1, "ui.setTitle", { text: "x".repeat(81) })).ok).toBe(false);
  });
});

describe("the host", () => {
  it("answers hello and market.history with columnar data", async () => {
    const { host, sent, reads } = make();
    host.handle(call(1, "hello"));
    host.handle(call(2, "market.history", { dataset: "d1", symbols: ["AAA"] }));
    await settle();
    expect(sent[0]).toEqual({ protocol: PROTOCOL, id: 1, result: { host_api: 1, theme: "dark", name: "demo", version: "1.0.0" } });
    expect(sent[1]?.result).toEqual(history);
    expect(reads.history).toHaveBeenCalledWith({ dataset: "d1", symbols: ["AAA"] });
  });
  it("refuses market calls without market.read", async () => {
    const { host, sent, reads } = make([]);
    host.handle(call(1, "market.datasets"));
    await settle();
    expect(sent[0]?.error.code).toBe("PERMISSION");
    expect(reads.datasets).not.toHaveBeenCalled();
  });
  it("answers an unknown method and a message over 1 MB with an error, and drops what has no id", async () => {
    const { host, sent } = make();
    host.handle(call(1, "orders.place"));
    host.handle({ ...call(2, "ui.setTitle", { text: "x" }), pad: "y".repeat(MAX_MESSAGE_BYTES) });
    host.handle({ hello: "world" });
    host.handle("text");
    await settle();
    expect(sent.map((message) => message.error?.code)).toEqual(["INVALID", "TOO_LARGE"]);
  });
  it("limits a plugin to 50 messages a second", async () => {
    let clock = 1000;
    const sent: Record<string, any>[] = [];
    const host = createHost({
      name: "demo",
      version: "1.0.0",
      permissions: [],
      theme: () => "light",
      reads: { datasets: async () => [], history: async () => history },
      reply: (message) => sent.push(message),
      setTitle: () => undefined,
      now: () => clock,
    });
    for (let id = 1; id <= 51; id += 1) host.handle(call(id, "hello"));
    await settle();
    expect(sent.filter((message) => message.result).length).toBe(50);
    expect(sent.at(-1)?.error?.code).toBe("RATE_LIMITED");
    clock += 1000;
    host.handle(call(99, "hello"));
    await settle();
    expect(sent.at(-1)?.result).toBeTruthy();
  });
  it("sets the title and sends theme events", async () => {
    const { host, sent, titles } = make();
    host.handle(call(1, "ui.setTitle", { text: "Chart" }));
    host.setTheme("light");
    await settle();
    expect(titles).toEqual(["Chart"]);
    expect(sent.at(-1)).toEqual({ protocol: PROTOCOL, event: "theme", data: "light" });
  });
  it("sends a bar event when a subscription sees a newer bar, and stops on unsubscribe", async () => {
    vi.useFakeTimers();
    const { host, sent, reads } = make();
    host.handle(call(1, "market.subscribe", { dataset: "d1", symbols: ["AAA"] }));
    await vi.advanceTimersByTimeAsync(0);
    expect(sent[0]?.result).toBe("sub-1");
    reads.history.mockResolvedValueOnce({ ...history, datetime: ["2024-01-03T00:00:00Z"], close: [9] });
    await vi.advanceTimersByTimeAsync(5000);
    const bar = sent.find((message) => message.event === "bar");
    expect(bar?.subscription).toBe("sub-1");
    expect(bar?.data).toMatchObject({ symbol: "AAA", interval: "1d", end: "2024-01-03T00:00:00Z", close: 9 });
    host.handle(call(2, "market.unsubscribe", { subscription: "sub-1" }));
    await vi.advanceTimersByTimeAsync(0);
    const before = sent.length;
    reads.history.mockResolvedValue({ ...history, datetime: ["2024-01-04T00:00:00Z"] });
    await vi.advanceTimersByTimeAsync(10_000);
    expect(sent.length).toBe(before);
  });
});

describe("RateLimit", () => {
  it("lets 50 through in a second", () => {
    const limit = new RateLimit();
    expect(Array.from({ length: 60 }, () => limit.take(5)).filter(Boolean)).toHaveLength(50);
    expect(limit.take(1005)).toBe(true);
  });
});
