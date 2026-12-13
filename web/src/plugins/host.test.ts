import { afterEach, describe, expect, it, vi } from "vitest";
import { createHost, type Run } from "./host";
import { MAX_MESSAGE_BYTES, PROTOCOL, RateLimit, checkRequest } from "./protocol";

const history = { datetime: ["2024-01-02T00:00:00Z"], symbol: ["AAA"], open: [1], high: [2], low: [0.5], close: [1.5], volume: [10] };

function make(permissions: string[] = ["market.read"]) {
  const sent: Record<string, any>[] = [];
  const runs: Run[] = [];
  const queries: Record<string, string>[] = [];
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
    onRun: (run) => runs.push(run),
    setQuery: (params) => queries.push(params),
  });
  return { host, sent, titles, reads, runs, queries };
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

const last = (runs: Run[]) => runs.at(-1);
const tell = (event: string, data?: string) => ({ protocol: PROTOCOL, event, ...(data === undefined ? {} : { data }) });

describe("vth.ui.setStatus", () => {
  it("shows what the plugin reports, and refuses another state", async () => {
    const { host, sent, runs } = make();
    expect(last(runs)).toEqual({ state: "loading", detail: null });
    host.handle(call(1, "hello"));
    expect(last(runs)?.state).toBe("running");
    host.handle(call(2, "ui.setStatus", { state: "disconnected", detail: "retrying in 5 s" }));
    expect(last(runs)).toEqual({ state: "disconnected", detail: "retrying in 5 s" });
    host.handle(call(3, "ui.setStatus", { state: "running" }));
    expect(last(runs)).toEqual({ state: "running", detail: null });
    host.handle(call(4, "ui.setStatus", { state: "blocked" }));
    await settle();
    expect(sent.find((m) => m.id === 4)?.error.code).toBe("INVALID");
    expect(sent.find((m) => m.id === 2)?.result).toBeNull();
  });
  it("derives blocked from a policy violation and keeps it over the plugin's own report, until retry", async () => {
    const { host, sent, runs } = make();
    host.handle(tell("violation", "https://example.org/"));
    expect(last(runs)?.state).toBe("blocked");
    expect(last(runs)?.detail).toContain("https://example.org/");
    host.handle(call(1, "ui.setStatus", { state: "running" }));
    expect(last(runs)?.state).toBe("blocked");
    host.retry();
    expect(last(runs)?.state).toBe("running");
    await settle();
    expect(sent.at(-1)).toEqual({ protocol: PROTOCOL, event: "retry" });
  });
  it("derives crashed from an error, a dropped message and a rate overflow", () => {
    for (const bad of [tell("error", "boom"), { protocol: PROTOCOL, method: "hello" }, { protocol: PROTOCOL, id: 0, method: "hello" }]) {
      const { host, runs } = make();
      host.handle(bad);
      expect(last(runs)?.state).toBe("crashed");
    }
    const { host, runs } = make();
    for (let id = 1; id <= 51; id += 1) host.handle(call(id, "ui.setStatus", { state: "running" }));
    expect(last(runs)?.state).toBe("crashed");
  });
  it("answers a bad request with INVALID and stays running: only a message with no id is dropped", async () => {
    const { host, sent, runs } = make();
    host.handle(call(1, "hello"));
    host.handle(call(2, "orders.place"));
    await settle();
    expect(sent.find((m) => m.id === 2)?.error.code).toBe("INVALID");
    expect(last(runs)?.state).toBe("running");
  });
  it("is crashed after 30 s without a message, and an alive message keeps it running", async () => {
    vi.useFakeTimers();
    const { host, runs } = make();
    host.handle(call(1, "hello"));
    await vi.advanceTimersByTimeAsync(25_000);
    host.handle(tell("alive"));
    await vi.advanceTimersByTimeAsync(25_000);
    expect(last(runs)?.state).toBe("running");
    await vi.advanceTimersByTimeAsync(10_000);
    expect(last(runs)).toMatchObject({ state: "crashed" });
    host.dispose();
  });
});

describe("vth.ui.setQuery", () => {
  it("hands the query to the page and answers null", async () => {
    const { host, sent, queries } = make();
    host.handle(call(1, "ui.setQuery", { params: { symbol: "AAA", range: "1M" } }));
    host.handle(call(2, "ui.setQuery", { params: {} }));
    await settle();
    expect(queries).toEqual([{ symbol: "AAA", range: "1M" }, {}]);
    expect(sent.map((m) => m.result)).toEqual([null, null]);
  });
  it("refuses a bad key, a non-string value, too many keys and a long value", async () => {
    const { host, sent, queries } = make();
    host.handle(call(1, "ui.setQuery", { params: { "bad key": "x" } }));
    host.handle(call(2, "ui.setQuery", { params: { a: 1 } }));
    host.handle(call(3, "ui.setQuery", { params: Object.fromEntries(Array.from({ length: 21 }, (_, i) => [`k${i}`, "v"])) }));
    host.handle(call(4, "ui.setQuery", { params: { a: "x".repeat(201) } }));
    await settle();
    expect(queries).toEqual([]);
    expect(sent.map((m) => m.error?.code)).toEqual(["INVALID", "INVALID", "INVALID", "INVALID"]);
  });
});

describe("retry", () => {
  it("is a host event the plugin hears, with no data", async () => {
    const { host, sent } = make();
    host.handle(call(1, "ui.setStatus", { state: "disconnected" }));
    host.retry();
    await settle();
    expect(sent.at(-1)).toEqual({ protocol: PROTOCOL, event: "retry" });
  });
});

describe("RateLimit", () => {
  it("lets 50 through in a second", () => {
    const limit = new RateLimit();
    expect(Array.from({ length: 60 }, () => limit.take(5)).filter(Boolean)).toHaveLength(50);
    expect(limit.take(1005)).toBe(true);
  });
});
