import { describe, expect, it } from "vitest";
import { PRELUDE } from "./prelude";
import { WORKER_SHIM } from "./shim";

type Listener = (event: { data: unknown; stopImmediatePropagation: () => void }) => void;

/** A worker global as the shim sees it: its own `postMessage` and the listeners in order. */
function fakeWorker() {
  const listeners: Record<string, Listener[]> = {};
  const posted: string[] = [];
  const scope: Record<string, unknown> = {
    postMessage: (data: string) => posted.push(data),
    addEventListener: (type: string, listener: Listener) => (listeners[type] ??= []).push(listener),
  };
  const deliver = (data: unknown) => {
    let stopped = false;
    for (const listener of listeners.message ?? []) {
      if (stopped) break;
      listener({ data, stopImmediatePropagation: () => (stopped = true) });
    }
  };
  return { scope, posted, deliver, listeners };
}

const start = (text = "") => {
  const worker = fakeWorker();
  new Function("self", `${PRELUDE}${WORKER_SHIM}${text}`)(worker.scope);
  return worker;
};
const sent = (worker: ReturnType<typeof fakeWorker>) => worker.posted.map((data) => JSON.parse(data) as Record<string, any>);
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
type Vth = { [group: string]: { [method: string]: (...args: unknown[]) => Promise<unknown> } } & { hello: () => Promise<unknown> };

describe("vth in a worker", () => {
  it("is one statement after the prelude, and holds no address and no DOM name", () => {
    expect(WORKER_SHIM.endsWith("})(self);\n")).toBe(true);
    for (const word of ["http", "//", "document", "window", "location", "fetch", "importScripts", "XMLHttpRequest", "WebSocket", "eval", "Function"]) {
      expect(WORKER_SHIM, word).not.toContain(word);
    }
  });

  it("sends each call as one JSON string of vth.plugin.v1 and settles it with the host's answer", async () => {
    const worker = start();
    const vth = worker.scope.vth as Vth;
    const hello = vth.hello();
    const render = vth.view!.render!({ t: "Text", props: { text: "x" } });
    const query = vth.ui!.getQuery!();
    expect(worker.posted.every((data) => typeof data === "string")).toBe(true);
    expect(sent(worker)).toEqual([
      { protocol: "vth.plugin.v1", id: 1, method: "hello" },
      { protocol: "vth.plugin.v1", id: 2, method: "view.render", params: { tree: { t: "Text", props: { text: "x" } } } },
      { protocol: "vth.plugin.v1", id: 3, method: "ui.getQuery" },
    ]);
    worker.deliver(JSON.stringify({ protocol: "vth.plugin.v1", id: 1, result: { host_api: 4, runtime: "worker" } }));
    worker.deliver(JSON.stringify({ protocol: "vth.plugin.v1", id: 2, error: { code: "INVALID", message: "view.render: url-prop at /props/href" } }));
    worker.deliver(JSON.stringify({ protocol: "vth.plugin.v1", id: 3, result: { symbol: "AAA" } }));
    await expect(hello).resolves.toEqual({ host_api: 4, runtime: "worker" });
    await expect(render).rejects.toMatchObject({ code: "INVALID", message: "view.render: url-prop at /props/href" });
    await expect(query).resolves.toEqual({ symbol: "AAA" });
  });

  it("has the reads of host API 1 to 3 and the view, and no method that sends, changes or removes an order", () => {
    const vth = start().scope.vth as Record<string, Record<string, unknown>>;
    const names = Object.entries(vth).flatMap(([group, value]) => (typeof value === "function" ? [group] : Object.keys(value).map((name) => `${group}.${name}`)));
    expect(names.sort()).toEqual(
      [
        "hello",
        "market.datasets", "market.history", "market.subscribe", "market.unsubscribe",
        "system.sample", "system.subscribe", "system.unsubscribe",
        "usage.summary", "usage.subscribe", "usage.unsubscribe",
        "broker.accounts", "broker.snapshot", "broker.quote", "broker.subscribe", "broker.unsubscribe",
        "ui.setTitle", "ui.setStatus", "ui.setQuery", "ui.getQuery", "ui.onTheme", "ui.onRetry",
        "view.render", "view.onEvent",
      ].sort(),
    );
  });

  it("hands view.event, subscription data, theme and retry to the plugin's callbacks", async () => {
    const worker = start();
    const vth = worker.scope.vth as any;
    const events: unknown[] = [];
    vth.view.onEvent((data: unknown) => events.push(["view", data]));
    vth.ui.onTheme((data: unknown) => events.push(["theme", data]));
    vth.ui.onRetry(() => events.push(["retry"]));
    const subscribed = vth.system.subscribe({ metrics: ["cpu"] }, (data: unknown) => events.push(["system", data]));
    worker.deliver(JSON.stringify({ protocol: "vth.plugin.v1", id: 1, result: "sub-1" }));
    await subscribed;
    for (const message of [
      { event: "view.event", data: { key: "go", value: true } },
      { event: "theme", data: "light" },
      { event: "retry" },
      { event: "system", subscription: "sub-1", data: { at: "t" } },
      { event: "system", subscription: "sub-9", data: { at: "other" } },
    ]) {
      worker.deliver(JSON.stringify({ protocol: "vth.plugin.v1", ...message }));
    }
    // Not a string, another protocol, not JSON: nothing.
    worker.deliver({ protocol: "vth.plugin.v1", event: "retry" });
    worker.deliver(JSON.stringify({ protocol: "other", event: "retry" }));
    worker.deliver("{");
    expect(events).toEqual([["view", { key: "go", value: true }], ["theme", "light"], ["retry"], ["system", { at: "t" }]]);
  });

  it("the prelude still answers the host's ping before the shim and the plugin", async () => {
    const worker = start();
    worker.deliver('{"vth":"ping","n":3}');
    expect(worker.posted).toEqual(['{"vth":"pong","n":3}']);
  });

  it("keeps its own postMessage and JSON when the plugin replaces them", async () => {
    const worker = start("self.postMessage = function () { throw new Error('replaced'); };");
    const vth = worker.scope.vth as Vth;
    const parse = JSON.parse;
    const stringify = JSON.stringify;
    void vth.hello();
    JSON.stringify = () => "{}";
    try {
      void vth.ui!.getQuery!();
    } finally {
      JSON.stringify = stringify;
    }
    expect(worker.posted.map((data) => parse(data).method)).toEqual(["hello", "ui.getQuery"]);
    await settle();
  });

  it("reports an unhandled rejection as an error event", () => {
    const worker = start();
    for (const listener of worker.listeners.unhandledrejection ?? []) listener({ data: undefined, stopImmediatePropagation: () => undefined, ...{ reason: new Error("boom") } } as never);
    expect(sent(worker)).toEqual([{ protocol: "vth.plugin.v1", event: "error", data: "boom" }]);
  });
});
