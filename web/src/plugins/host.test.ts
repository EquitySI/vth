import { afterEach, describe, expect, it, vi } from "vitest";
import { JsPluginError } from "../api/plugins";
import { createHost, type HostOptions, type Run } from "./host";
import { MAX_MESSAGE_BYTES, PROTOCOL, RateLimit, checkRequest } from "./protocol";
import { gatewayBrokerReads, type BrokerReads, type BrokerSnapshot } from "./shim/broker";
import { clearLocalCache, gatewayReads, type LocalReads, type SystemSample, type UsageSummary } from "./shim/local";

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
    owner: "equitysi",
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
    expect(sent[0]).toEqual({ protocol: PROTOCOL, id: 1, result: { host_api: 1, theme: "dark", owner: "equitysi", name: "demo", version: "1.0.0" } });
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
      owner: "equitysi",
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

// ---- host API 2: local data (Spec 41 section 8.6) ----

const sample = (at = "2026-03-01T00:00:00Z"): SystemSample => ({
  at,
  cpu: { percent: 12.5, cores: [10, 15] },
  memory: { used: 4, total: 16, percent: 25, swap_used: 0, swap_total: 2 },
  disk: [{ mount: "/", fs: "ext4", used: 1, total: 2 }],
  network: { rx_bytes_per_s: 10, tx_bytes_per_s: 5 },
  process: { pid: 7, cpu_percent: 1, rss: 100, threads: 3, uptime_s: 60 },
});
const summary = (revision = "1:a"): UsageSummary => ({
  rows: [{ key: "claude", turns: 1, input_tokens: 5, output_tokens: 1, cache_tokens: null, cost_usd: null, cost_known: false }],
  revision,
});

function local(permissions: string[], extra: Partial<HostOptions> = {}, hostApi = 2) {
  const sent: Record<string, any>[] = [];
  let clock = 10_000;
  const reads = {
    datasets: vi.fn(async () => []),
    history: vi.fn(async () => history),
    local: {
      system: vi.fn(async () => sample()),
      usage: vi.fn(async () => summary()),
    } satisfies LocalReads,
  };
  const host = createHost({
    owner: "equitysi",
    name: "monitor",
    version: "1.0.0",
    permissions,
    hostApi,
    theme: () => "dark",
    reads,
    reply: (message) => sent.push(message),
    setTitle: () => undefined,
    now: () => clock,
    onVisible: () => () => undefined,
    ...extra,
  });
  return { host, sent, reads, tick: (ms: number) => (clock += ms) };
}

describe("checkRequest of host API 2", () => {
  it("accepts the six methods with their params", () => {
    expect(checkRequest(call(1, "system.sample")).ok).toBe(true);
    expect(checkRequest(call(1, "system.sample", {})).ok).toBe(true);
    expect(checkRequest(call(1, "system.sample", { metrics: ["cpu", "disk"] })).ok).toBe(true);
    expect(checkRequest(call(1, "system.subscribe", { metrics: ["process"] }))).toMatchObject({ ok: true, request: { params: { interval_ms: 2000 } } });
    expect(checkRequest(call(1, "system.subscribe", { metrics: ["cpu"], interval_ms: 60_000 })).ok).toBe(true);
    expect(checkRequest(call(1, "system.unsubscribe", { subscription: "sub-1" })).ok).toBe(true);
    expect(checkRequest(call(1, "usage.summary", { group_by: "day", since: "2026-03-01T00:00:00Z" })).ok).toBe(true);
    expect(checkRequest(call(1, "usage.subscribe", { group_by: "model" })).ok).toBe(true);
    expect(checkRequest(call(1, "usage.unsubscribe", { subscription: "sub-1" })).ok).toBe(true);
  });
  it("refuses a bad metric, interval, group, time or an extra field", () => {
    const bad: [string, unknown][] = [
      ["system.sample", { metrics: [] }],
      ["system.sample", { metrics: ["gpu"] }],
      ["system.sample", { metrics: ["cpu", "cpu"] }],
      ["system.sample", { metrics: ["cpu"], token: "x" }],
      ["system.subscribe", {}],
      ["system.subscribe", { metrics: ["cpu"], interval_ms: 999 }],
      ["system.subscribe", { metrics: ["cpu"], interval_ms: 60_001 }],
      ["system.subscribe", { metrics: ["cpu"], interval_ms: 1500.5 }],
      ["system.unsubscribe", { subscription: 1 }],
      ["usage.summary", {}],
      ["usage.summary", { group_by: "session" }],
      ["usage.summary", { group_by: "day", since: "yesterday" }],
      ["usage.summary", { group_by: "day", id: "m_1" }],
      ["usage.subscribe", { group_by: "day", until: "2026-03-01T00:00:00Z" }],
      ["usage.unsubscribe", {}],
    ];
    for (const [method, params] of bad) expect(checkRequest(call(1, method, params)).ok, `${method} ${JSON.stringify(params)}`).toBe(false);
  });
  it("still refuses a method of neither API", () => {
    for (const method of ["system.processes", "system.read", "usage.messages", "usage.sessions", "disk.list", "system"]) {
      expect(checkRequest(call(1, method)).ok).toBe(false);
    }
  });
});

describe("the permission of host API 2", () => {
  const calls: [string, unknown][] = [
    ["system.sample", undefined],
    ["system.subscribe", { metrics: ["cpu"] }],
    ["system.unsubscribe", { subscription: "sub-1" }],
    ["usage.summary", { group_by: "day" }],
    ["usage.subscribe", { group_by: "day" }],
    ["usage.unsubscribe", { subscription: "sub-1" }],
  ];
  it("answers PERMISSION to every call of a plugin that holds no local permission, and reads nothing", async () => {
    const { host, sent, reads } = local(["market.read"]);
    calls.forEach(([method, params], index) => host.handle(call(index + 1, method, params)));
    await settle();
    expect(sent.map((message) => message.error?.code)).toEqual(Array(6).fill("PERMISSION"));
    expect(reads.local.system).not.toHaveBeenCalled();
    expect(reads.local.usage).not.toHaveBeenCalled();
  });
  it("answers PERMISSION to vth.system.sample() of a plugin with no permission at all", async () => {
    const { host, sent } = local([]);
    host.handle(call(1, "system.sample"));
    await settle();
    expect(sent[0]).toEqual({ protocol: PROTOCOL, id: 1, error: { code: "PERMISSION", message: "the manifest does not ask for system.read" } });
  });
  it("answers PERMISSION to a plugin of another owner, even with the permission", async () => {
    const system = local(["system.read"], { owner: "kimnt93" });
    system.host.handle(call(1, "system.sample"));
    const usage = local(["usage.read"], { owner: "kimnt93" });
    usage.host.handle(call(1, "usage.subscribe", { group_by: "day" }));
    await settle();
    expect(system.sent[0]?.error).toEqual({ code: "PERMISSION", message: "system.read is granted to plugins of equitysi only" });
    expect(usage.sent[0]?.error).toEqual({ code: "PERMISSION", message: "usage.read is granted to plugins of equitysi only" });
    expect(system.reads.local.system).not.toHaveBeenCalled();
    expect(usage.reads.local.usage).not.toHaveBeenCalled();
  });
  it("keeps the two permissions apart", async () => {
    const system = local(["system.read"]);
    system.host.handle(call(1, "usage.summary", { group_by: "day" }));
    const usage = local(["usage.read"]);
    usage.host.handle(call(1, "system.sample"));
    await settle();
    expect(system.sent[0]?.error.code).toBe("PERMISSION");
    expect(usage.sent[0]?.error.code).toBe("PERMISSION");
    expect(system.reads.local.usage).not.toHaveBeenCalled();
    expect(usage.reads.local.system).not.toHaveBeenCalled();
  });
  it("shows nothing of host API 2 to a plugin that declares host API 1, even with the permission", async () => {
    const { host, sent, reads } = local(["system.read"], {}, 1);
    calls.forEach(([method, params], index) => host.handle(call(index + 1, method, params)));
    await settle();
    expect(sent.map((message) => message.error?.code)).toEqual(Array(6).fill("NOT_FOUND"));
    expect(reads.local.system).not.toHaveBeenCalled();
  });
  it("tells hello the host API the manifest declares", async () => {
    const two = local(["system.read"]);
    const one = local([], {}, 1);
    two.host.handle(call(1, "hello"));
    one.host.handle(call(1, "hello"));
    await settle();
    expect(two.sent[0]?.result.host_api).toBe(2);
    expect(one.sent[0]?.result.host_api).toBe(1);
  });
  it("infers host API 2 from a local permission when the tab does not say", async () => {
    const sent: Record<string, any>[] = [];
    const host = createHost({
      owner: "equitysi",
    name: "monitor", version: "1.0.0", permissions: ["system.read"], theme: () => "dark",
      reads: { datasets: async () => [], history: async () => history, local: { system: async () => sample(), usage: async () => summary() } },
      reply: (message) => sent.push(message), setTitle: () => undefined, onVisible: () => () => undefined,
    });
    host.handle(call(1, "system.sample"));
    await settle();
    expect(sent[0]?.result.at).toBe("2026-03-01T00:00:00Z");
  });
});

describe("vth.system.sample and vth.usage.summary", () => {
  it("answers one SystemSample, cut to the metrics asked for", async () => {
    const { host, sent } = local(["system.read"]);
    host.handle(call(1, "system.sample", { metrics: ["memory", "cpu"] }));
    await settle();
    expect(Object.keys(sent[0]?.result)).toEqual(["at", "cpu", "memory"]);
    expect(sent[0]?.result.cpu.percent).toBe(12.5);
  });
  it("answers all five metrics by default", async () => {
    const { host, sent } = local(["system.read"]);
    host.handle(call(1, "system.sample"));
    await settle();
    expect(Object.keys(sent[0]?.result)).toEqual(["at", "cpu", "memory", "disk", "network", "process"]);
  });
  it("limits system.sample to one call per second", async () => {
    const { host, sent, tick } = local(["system.read"]);
    host.handle(call(1, "system.sample"));
    host.handle(call(2, "system.sample"));
    await settle();
    expect(sent.find((message) => message.id === 1)?.result).toBeTruthy();
    expect(sent.find((message) => message.id === 2)?.error).toMatchObject({ code: "RATE_LIMITED" });
    tick(1000);
    host.handle(call(3, "system.sample"));
    await settle();
    expect(sent.find((message) => message.id === 3)?.result).toBeTruthy();
  });
  it("limits usage.summary to one call per 2 seconds", async () => {
    const { host, sent, tick, reads } = local(["usage.read"]);
    host.handle(call(1, "usage.summary", { group_by: "harness" }));
    tick(1500);
    host.handle(call(2, "usage.summary", { group_by: "harness" }));
    tick(500);
    host.handle(call(3, "usage.summary", { group_by: "harness" }));
    await settle();
    const by = (id: number) => sent.find((message) => message.id === id);
    expect([1, 2, 3].map((id) => by(id)?.error?.code ?? "ok")).toEqual(["ok", "RATE_LIMITED", "ok"]);
    expect(by(1)?.result.rows[0].cost_known).toBe(false);
    expect(reads.local.usage).toHaveBeenCalledWith({ group_by: "harness" });
  });
  it("passes since and until to the read", async () => {
    const { host, reads } = local(["usage.read"]);
    host.handle(call(1, "usage.summary", { group_by: "day", since: "2026-03-01T00:00:00Z", until: "2026-04-01T00:00:00Z" }));
    await settle();
    expect(reads.local.usage).toHaveBeenCalledWith({ group_by: "day", since: "2026-03-01T00:00:00Z", until: "2026-04-01T00:00:00Z" });
  });
  it("answers UNAVAILABLE when the build cannot sample", async () => {
    const { host, sent, reads } = local(["system.read"]);
    reads.local.system.mockRejectedValue(new JsPluginError("UNAVAILABLE", "the system sampler is not in this build"));
    host.handle(call(1, "system.sample"));
    await settle();
    expect(sent[0]?.error).toEqual({ code: "UNAVAILABLE", message: "the system sampler is not in this build" });
  });
  it("keeps the 1 MB limit for a local call", async () => {
    const { host, sent, reads } = local(["system.read"]);
    host.handle({ ...call(1, "system.sample"), pad: "y".repeat(MAX_MESSAGE_BYTES) });
    await settle();
    expect(sent[0]?.error.code).toBe("TOO_LARGE");
    expect(reads.local.system).not.toHaveBeenCalled();
  });
  it("counts a local call in the 50 messages per second of the plugin", async () => {
    const { host, sent } = local(["system.read"]);
    for (let id = 1; id <= 51; id += 1) host.handle(call(id, "system.sample"));
    await settle();
    // One sample is served (1 a second); the 49 others are over that limit and the 51st is over the plugin's 50.
    expect(sent.filter((message) => message.error?.code === "RATE_LIMITED")).toHaveLength(50);
    expect(sent.filter((message) => message.result)).toHaveLength(1);
    expect(sent.find((message) => message.id === 51)?.error.code).toBe("RATE_LIMITED");
  });
});

describe("vth.system.subscribe", () => {
  it("sends one system event per interval, cut to the metrics, and stops on unsubscribe", async () => {
    vi.useFakeTimers();
    const { host, sent, reads } = local(["system.read"]);
    host.handle(call(1, "system.subscribe", { metrics: ["cpu"], interval_ms: 1000 }));
    await vi.advanceTimersByTimeAsync(0);
    expect(sent[0]).toEqual({ protocol: PROTOCOL, id: 1, result: "sub-1" });
    await vi.advanceTimersByTimeAsync(3000);
    const events = sent.filter((message) => message.event === "system");
    expect(events).toHaveLength(3);
    expect(events[0]).toEqual({ protocol: PROTOCOL, event: "system", subscription: "sub-1", data: { at: "2026-03-01T00:00:00Z", cpu: sample().cpu } });
    host.handle(call(2, "system.unsubscribe", { subscription: "sub-1" }));
    await vi.advanceTimersByTimeAsync(0);
    const before = reads.local.system.mock.calls.length;
    await vi.advanceTimersByTimeAsync(5000);
    expect(reads.local.system.mock.calls.length).toBe(before);
    expect(sent.filter((message) => message.event === "system")).toHaveLength(3);
  });
  it("uses 2 seconds when no interval is given", async () => {
    vi.useFakeTimers();
    const { host, sent } = local(["system.read"]);
    host.handle(call(1, "system.subscribe", { metrics: ["memory"] }));
    await vi.advanceTimersByTimeAsync(1999);
    expect(sent.filter((message) => message.event === "system")).toHaveLength(0);
    await vi.advanceTimersByTimeAsync(1);
    expect(sent.filter((message) => message.event === "system")).toHaveLength(1);
  });
  it("sends nothing and reads nothing while the tab is hidden, and one event at once when it is shown", async () => {
    vi.useFakeTimers();
    let shown = true;
    let wake: () => void = () => undefined;
    const { host, sent, reads } = local(["system.read"], {
      visible: () => shown,
      onVisible: (callback) => {
        wake = callback;
        return () => undefined;
      },
    });
    host.handle(call(1, "system.subscribe", { metrics: ["cpu"], interval_ms: 1000 }));
    await vi.advanceTimersByTimeAsync(1000);
    expect(sent.filter((message) => message.event === "system")).toHaveLength(1);
    shown = false;
    const reading = reads.local.system.mock.calls.length;
    await vi.advanceTimersByTimeAsync(30_000);
    expect(sent.filter((message) => message.event === "system")).toHaveLength(1);
    expect(reads.local.system.mock.calls.length).toBe(reading);
    shown = true;
    wake();
    await vi.advanceTimersByTimeAsync(0);
    expect(sent.filter((message) => message.event === "system")).toHaveLength(2);
  });
  it("refuses a subscription at once when the build cannot sample", async () => {
    const { host, sent, reads } = local(["system.read"]);
    reads.local.system.mockRejectedValue(new JsPluginError("UNAVAILABLE", "no psutil"));
    host.handle(call(1, "system.subscribe", { metrics: ["cpu"] }));
    await settle();
    expect(sent[0]?.error.code).toBe("UNAVAILABLE");
  });
  it("allows 8 subscriptions in all, and the host stops them on dispose", async () => {
    vi.useFakeTimers();
    const { host, sent, reads } = local(["system.read"]);
    for (let id = 1; id <= 9; id += 1) host.handle(call(id, "system.subscribe", { metrics: ["cpu"] }));
    await vi.advanceTimersByTimeAsync(0);
    expect(sent.filter((message) => message.error?.code === "INVALID")).toHaveLength(1);
    host.dispose();
    const before = reads.local.system.mock.calls.length;
    await vi.advanceTimersByTimeAsync(10_000);
    expect(reads.local.system.mock.calls.length).toBe(before);
  });
  it("does not stop a market subscription with a system unsubscribe, nor the other way", async () => {
    vi.useFakeTimers();
    const { host, sent, reads } = local(["system.read", "market.read"]);
    host.handle(call(1, "system.subscribe", { metrics: ["cpu"], interval_ms: 1000 }));
    await vi.advanceTimersByTimeAsync(0);
    host.handle(call(2, "market.unsubscribe", { subscription: "sub-1" }));
    host.handle(call(3, "usage.unsubscribe", { subscription: "sub-1" }));
    await vi.advanceTimersByTimeAsync(2000);
    expect(sent.filter((message) => message.event === "system").length).toBeGreaterThan(0);
    expect(reads.local.system).toHaveBeenCalled();
  });
});

describe("vth.usage.subscribe", () => {
  it("sends a usage event only when the revision changes, and polls every 5 seconds", async () => {
    vi.useFakeTimers();
    const { host, sent, reads } = local(["usage.read"]);
    host.handle(call(1, "usage.subscribe", { group_by: "model" }));
    await vi.advanceTimersByTimeAsync(0);
    expect(sent[0]).toEqual({ protocol: PROTOCOL, id: 1, result: "sub-1" });
    await vi.advanceTimersByTimeAsync(5000);
    expect(sent.filter((message) => message.event === "usage")).toHaveLength(0);
    reads.local.usage.mockResolvedValue(summary("2:b"));
    await vi.advanceTimersByTimeAsync(4999);
    expect(sent.filter((message) => message.event === "usage")).toHaveLength(0);
    await vi.advanceTimersByTimeAsync(1);
    const events = sent.filter((message) => message.event === "usage");
    expect(events).toEqual([{ protocol: PROTOCOL, event: "usage", subscription: "sub-1", data: summary("2:b") }]);
    await vi.advanceTimersByTimeAsync(20_000);
    expect(sent.filter((message) => message.event === "usage")).toHaveLength(1);
    expect(reads.local.usage).toHaveBeenLastCalledWith({ group_by: "model" });
  });
  it("waits while the tab is hidden", async () => {
    vi.useFakeTimers();
    let shown = false;
    const { host, sent, reads } = local(["usage.read"], { visible: () => shown });
    host.handle(call(1, "usage.subscribe", { group_by: "day", since: "2026-03-01T00:00:00Z" }));
    await vi.advanceTimersByTimeAsync(0);
    reads.local.usage.mockResolvedValue(summary("2:b"));
    const before = reads.local.usage.mock.calls.length;
    await vi.advanceTimersByTimeAsync(20_000);
    expect(reads.local.usage.mock.calls.length).toBe(before);
    expect(sent.filter((message) => message.event === "usage")).toHaveLength(0);
    shown = true;
    await vi.advanceTimersByTimeAsync(5000);
    expect(sent.filter((message) => message.event === "usage")).toHaveLength(1);
  });
});

describe("the page's gateway reads and their cache", () => {
  const answer = (body: unknown, status = 200) => ({ ok: status < 400, status, json: async () => body });
  afterEach(() => {
    clearLocalCache();
    vi.unstubAllGlobals();
  });

  it("reads the system gateway route with the plugin's name and nothing else", async () => {
    const fetcher = vi.fn(async () => answer(sample()));
    vi.stubGlobal("fetch", fetcher);
    await gatewayReads("monitor").system();
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(fetcher).toHaveBeenCalledWith("/api/v1/system/sample?plugin=monitor", { headers: { "X-Requested-By": "vth-web" } });
  });
  it("sends the plugin as an id in the query, never in the path", async () => {
    const fetcher = vi.fn(async (_url: string, _init?: unknown) => answer(sample()));
    vi.stubGlobal("fetch", fetcher);
    await gatewayReads("vth/monitor").system();
    await gatewayReads("vth/cost").usage({ group_by: "model" });
    expect(fetcher.mock.calls.map((call) => call[0])).toEqual([
      "/api/v1/system/sample?plugin=vth%2Fmonitor",
      "/api/v1/usage/summary?plugin=vth%2Fcost&group_by=model",
    ]);
  });
  it("keeps two owners' plugins of one name apart in the cache", async () => {
    const fetcher = vi.fn(async () => answer(sample()));
    vi.stubGlobal("fetch", fetcher);
    await gatewayReads("vth/monitor").system();
    await gatewayReads("someone/monitor").system();
    expect(fetcher).toHaveBeenCalledTimes(2);
  });
  it("reads the usage route with the query", async () => {
    const fetcher = vi.fn(async (_url: string, _init?: unknown) => answer(summary()));
    vi.stubGlobal("fetch", fetcher);
    await gatewayReads("cost").usage({ group_by: "day", since: "2026-03-01T00:00:00Z" });
    expect(fetcher.mock.calls[0]?.[0]).toBe("/api/v1/usage/summary?plugin=cost&group_by=day&since=2026-03-01T00%3A00%3A00Z");
  });
  it("lets ten tabs of one plugin sample once a second, and again after it", async () => {
    let clock = 0;
    const fetcher = vi.fn(async () => answer(sample()));
    vi.stubGlobal("fetch", fetcher);
    const tabs = Array.from({ length: 10 }, () => gatewayReads("monitor", () => clock));
    await Promise.all(tabs.map((tab) => tab.system()));
    expect(fetcher).toHaveBeenCalledTimes(1);
    clock = 999;
    await tabs[3]?.system();
    expect(fetcher).toHaveBeenCalledTimes(1);
    clock = 1000;
    await tabs[4]?.system();
    expect(fetcher).toHaveBeenCalledTimes(2);
  });
  it("keeps a usage answer for 5 seconds, by query", async () => {
    let clock = 0;
    const fetcher = vi.fn(async () => answer(summary()));
    vi.stubGlobal("fetch", fetcher);
    const reads = gatewayReads("cost", () => clock);
    await reads.usage({ group_by: "day" });
    await reads.usage({ group_by: "day" });
    await reads.usage({ group_by: "model" });
    expect(fetcher).toHaveBeenCalledTimes(2);
    clock = 4999;
    await reads.usage({ group_by: "day" });
    expect(fetcher).toHaveBeenCalledTimes(2);
    clock = 5000;
    await reads.usage({ group_by: "day" });
    expect(fetcher).toHaveBeenCalledTimes(3);
  });
  it("does not give one plugin the answer another plugin read", async () => {
    const fetcher = vi.fn(async () => answer(sample()));
    vi.stubGlobal("fetch", fetcher);
    await gatewayReads("one").system();
    await gatewayReads("two").system();
    expect(fetcher).toHaveBeenCalledTimes(2);
  });
  it("does not keep a failed read, and turns the server's error into the code of the host API", async () => {
    const fetcher = vi.fn(async () => answer({ error: { kind: "UNAVAILABLE", message: "no psutil" } }, 503));
    vi.stubGlobal("fetch", fetcher);
    const reads = gatewayReads("monitor");
    await expect(reads.system()).rejects.toMatchObject({ code: "UNAVAILABLE", message: "no psutil" });
    await expect(reads.system()).rejects.toMatchObject({ code: "UNAVAILABLE" });
    expect(fetcher).toHaveBeenCalledTimes(2);
  });
  it("shares a read that is still running", async () => {
    let release: (value: unknown) => void = () => undefined;
    const fetcher = vi.fn(() => new Promise((resolve) => (release = resolve)));
    vi.stubGlobal("fetch", fetcher);
    const reads = gatewayReads("monitor");
    const first = reads.system();
    const second = reads.system();
    release(answer(sample()));
    expect(await first).toEqual(await second);
    expect(fetcher).toHaveBeenCalledTimes(1);
  });
});

// ---------------------------------------------------------------------------------------------- host API 3

const SANDBOX = "acct-00000000000000aa";
const LIVE = "acct-00000000000000bb";
const snapshot = (): BrokerSnapshot => ({
  at: "2026-12-01T00:00:00Z",
  cash: "100000",
  positions: [{ symbol: "BTCUSDT", qty: "0.5", avg_price: "40000" }],
  open_orders: [{ client_order_id: "c1", symbol: "BTCUSDT", side: "BUY", type: "LIMIT", qty: "0.1", filled: "0", price: "39000", status: "NEW", at: "2026-12-01T00:00:00Z" }],
  fills: [{ client_order_id: "c0", symbol: "BTCUSDT", side: "BUY", qty: "0.5", price: "40000", fee: "20", fee_currency: "USDT", at: "2026-11-30T00:00:00Z" }],
});

function broker(permissions: string[] = ["broker.read"], extra: Partial<HostOptions> = {}, hostApi = 3) {
  const sent: Record<string, any>[] = [];
  let clock = 10_000;
  let shown = true;
  const live = vi.fn();
  const reads = {
    datasets: vi.fn(async () => []),
    history: vi.fn(async () => history),
    broker: {
      accounts: vi.fn(async () => [
        { account_id: SANDBOX, connector: "fake", environment: "SANDBOX" as const, name: "paper" },
        { account_id: LIVE, connector: "fake", environment: "LIVE" as const, name: "real" },
      ]),
      snapshot: vi.fn(async () => snapshot()),
      quote: vi.fn(async () => ({ bid: "1", ask: "2", bid_size: "1", ask_size: "1", at: "2026-12-01T00:00:00Z" })),
    } satisfies BrokerReads,
  };
  const host = createHost({
    owner: "equitysi",
    name: "account",
    version: "1.0.0",
    permissions,
    hostApi,
    theme: () => "dark",
    reads,
    reply: (message) => sent.push(message),
    setTitle: () => undefined,
    now: () => clock,
    visible: () => shown,
    onVisible: () => () => undefined,
    onLive: live,
    ...extra,
  });
  return { host, sent, reads, live, tick: (ms: number) => (clock += ms), hide: (hidden: boolean) => (shown = !hidden) };
}

describe("checkRequest of host API 3", () => {
  it("accepts the five reads with their params", () => {
    expect(checkRequest(call(1, "broker.accounts")).ok).toBe(true);
    expect(checkRequest(call(1, "broker.snapshot", { account_id: SANDBOX })).ok).toBe(true);
    expect(checkRequest(call(1, "broker.quote", { account_id: SANDBOX, symbol: "VN30F1M" })).ok).toBe(true);
    expect(checkRequest(call(1, "broker.subscribe", { account_id: SANDBOX, interval_ms: 2000 })).ok).toBe(true);
    expect(checkRequest(call(1, "broker.unsubscribe", { subscription: "sub-1" })).ok).toBe(true);
  });
  it("has no method that sends, changes or removes an order, or reads a credential", () => {
    for (const method of ["broker.submit", "broker.cancel", "broker.amend", "broker.order", "broker.credentials", "broker.token", "broker.placeOrder"]) {
      expect(checkRequest(call(1, method, { account_id: SANDBOX }))).toMatchObject({ ok: false, message: "unknown method" });
    }
  });
  it("refuses an interval under 2 seconds, an id that is not an alias, a bad symbol or an extra field", () => {
    const bad: [string, unknown][] = [
      ["broker.subscribe", { account_id: SANDBOX, interval_ms: 1999 }],
      ["broker.subscribe", { account_id: SANDBOX }],
      ["broker.snapshot", { account_id: "fake:paper" }],
      ["broker.snapshot", { account_id: SANDBOX, fields: ["api_key"] }],
      ["broker.quote", { account_id: SANDBOX, symbol: "../x" }],
      ["broker.accounts", { all: true }],
    ];
    for (const [method, params] of bad) expect(checkRequest(call(1, method, params)).ok).toBe(false);
  });
});

describe("vth.broker", () => {
  it("answers the accounts, a snapshot and the touch of a plugin that holds broker.read", async () => {
    const { host, sent, tick } = broker();
    host.handle(call(1, "broker.accounts"));
    await settle();
    tick(1000);
    host.handle(call(2, "broker.snapshot", { account_id: SANDBOX }));
    await settle();
    tick(1000);
    host.handle(call(3, "broker.quote", { account_id: SANDBOX, symbol: "BTCUSDT" }));
    await settle();
    expect(sent[0]?.result).toHaveLength(2);
    expect(sent[1]?.result).toEqual(snapshot());
    expect(sent[2]?.result).toMatchObject({ bid: "1", ask: "2" });
  });
  it("answers PERMISSION without broker.read, and NOT_FOUND to a plugin of host API 1 or 2", async () => {
    const none = broker([]);
    none.host.handle(call(1, "broker.accounts"));
    await settle();
    expect(none.sent[0]?.error).toEqual({ code: "PERMISSION", message: "the manifest does not ask for broker.read" });
    expect(none.reads.broker.accounts).not.toHaveBeenCalled();
    const older = broker(["broker.read"], {}, 2);
    older.host.handle(call(1, "broker.snapshot", { account_id: SANDBOX }));
    await settle();
    expect(older.sent[0]?.error.code).toBe("NOT_FOUND");
    expect(older.reads.broker.snapshot).not.toHaveBeenCalled();
  });
  it("answers PERMISSION to a plugin of another owner, even with broker.read", async () => {
    const other = broker(["broker.read"], { owner: "kimnt93" });
    other.host.handle(call(1, "broker.accounts"));
    await settle();
    expect(other.sent[0]?.error).toEqual({ code: "PERMISSION", message: "broker.read is granted to plugins of equitysi only" });
    expect(other.reads.broker.accounts).not.toHaveBeenCalled();
  });
  it("limits the reads to one call per second", async () => {
    const { host, sent, tick } = broker();
    host.handle(call(1, "broker.accounts"));
    host.handle(call(2, "broker.snapshot", { account_id: SANDBOX }));
    await settle();
    expect(sent.find((message) => message.id === 2)?.error).toMatchObject({ code: "RATE_LIMITED" });
    tick(1000);
    host.handle(call(3, "broker.snapshot", { account_id: SANDBOX }));
    await settle();
    expect(sent.find((message) => message.id === 3)?.result).toBeTruthy();
  });
  it("tells the tab when a LIVE account is read, and not for a SANDBOX one", async () => {
    const { host, live, tick } = broker();
    host.handle(call(1, "broker.snapshot", { account_id: SANDBOX }));
    await settle();
    expect(live).not.toHaveBeenCalled();
    tick(1000);
    host.handle(call(2, "broker.quote", { account_id: LIVE, symbol: "BTCUSDT" }));
    await settle();
    expect(live).toHaveBeenCalled();
  });
  it("sends a broker event per interval, pauses while the tab is hidden, and stops on unsubscribe", async () => {
    vi.useFakeTimers();
    const { host, sent, reads, hide } = broker();
    host.handle(call(1, "broker.subscribe", { account_id: SANDBOX, interval_ms: 2000 }));
    await vi.advanceTimersByTimeAsync(0);
    expect(sent[0]).toEqual({ protocol: PROTOCOL, id: 1, result: "sub-1" });
    await vi.advanceTimersByTimeAsync(4000);
    const events = () => sent.filter((message) => message.event === "broker");
    expect(events()).toHaveLength(2);
    expect(events()[0]).toEqual({ protocol: PROTOCOL, event: "broker", subscription: "sub-1", data: snapshot() });
    hide(true);
    await vi.advanceTimersByTimeAsync(6000);
    expect(events()).toHaveLength(2);
    hide(false);
    host.handle(call(2, "broker.unsubscribe", { subscription: "sub-1" }));
    await vi.advanceTimersByTimeAsync(0);
    const before = reads.broker.snapshot.mock.calls.length;
    await vi.advanceTimersByTimeAsync(6000);
    expect(reads.broker.snapshot.mock.calls.length).toBe(before);
  });
});

describe("the gateway reads of host API 3", () => {
  afterEach(() => vi.unstubAllGlobals());
  it("ask the broker-read routes with the plugin id, and only those three", async () => {
    const asked: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      asked.push(url);
      return new Response(JSON.stringify([]), { status: 200 });
    }));
    const reads = gatewayBrokerReads("equitysi/account");
    await reads.accounts();
    await reads.snapshot(SANDBOX);
    await reads.quote(SANDBOX, "BTCUSDT");
    expect(asked).toEqual([
      "/api/v1/broker-read/accounts?plugin=equitysi%2Faccount",
      `/api/v1/broker-read/snapshot?plugin=equitysi%2Faccount&account_id=${SANDBOX}`,
      `/api/v1/broker-read/quote?plugin=equitysi%2Faccount&account_id=${SANDBOX}&symbol=BTCUSDT`,
    ]);
  });
});
