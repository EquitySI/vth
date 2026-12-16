import { describe, expect, it } from "vitest";
import { PRELUDE } from "./prelude";

type Listener = (event: { data: unknown; stopImmediatePropagation: () => void }) => void;

/** A worker global as the prelude sees it: names on the global and on a prototype, `postMessage` and the
 *  `message` listeners in the order they were added. */
function fakeWorker(names: Record<string, unknown>, inherited: Record<string, unknown> = {}) {
  const listeners: Listener[] = [];
  const posted: unknown[] = [];
  const proto = Object.assign(Object.create(null) as object, inherited);
  const scope = Object.assign(Object.create(proto) as Record<string, unknown>, names, {
    postMessage: (data: unknown) => posted.push(data),
    addEventListener: (type: string, listener: Listener) => {
      if (type === "message") listeners.push(listener);
    },
  });
  /** Delivers one message as the event loop does: each listener in order until one stops the rest. */
  const deliver = (data: unknown) => {
    let stopped = false;
    const event = { data, stopImmediatePropagation: () => (stopped = true) };
    for (const listener of listeners) {
      if (stopped) break;
      listener(event);
    }
  };
  return { scope, proto, posted, listeners, deliver };
}

const run = (scope: object) => new Function("self", PRELUDE)(scope);

describe("PRELUDE", () => {
  it("is one statement that ends in a new line, so the plugin's text starts on a line of its own", () => {
    expect(PRELUDE.startsWith("(function(g){")).toBe(true);
    expect(PRELUDE.endsWith("})(self);\n")).toBe(true);
  });

  it("deletes every WebRTC name from the global and its prototypes", () => {
    const worker = fakeWorker(
      { RTCPeerConnection: class {}, webkitRTCPeerConnection: class {}, mozRTCPeerConnection: class {}, RTCDataChannel: class {}, fetch: () => 1 },
      { RTCRtpScriptTransformer: class {}, RTCEncodedVideoFrame: class {} },
    );
    run(worker.scope);
    const left = [...Object.getOwnPropertyNames(worker.scope), ...Object.getOwnPropertyNames(worker.proto)].filter((name) => /RTC/.test(name));
    expect(left).toEqual([]);
    expect(typeof worker.scope.fetch).toBe("function");
  });

  it("throws when a WebRTC name cannot be deleted, so nothing after it runs", () => {
    const worker = fakeWorker({});
    Object.defineProperty(worker.scope, "RTCPeerConnection", { value: class {}, configurable: false });
    expect(() => run(worker.scope)).toThrow("WebRTC is not available to a plugin");
    expect(worker.listeners).toHaveLength(0);
  });

  it("answers the host's ping before the plugin's own listener, which never sees it", () => {
    const worker = fakeWorker({});
    run(worker.scope);
    const seen: unknown[] = [];
    worker.listeners.push((event) => seen.push(event.data));
    worker.deliver('{"vth":"ping","n":7}');
    expect(worker.posted).toEqual(['{"vth":"pong","n":7}']);
    expect(seen).toEqual([]);
  });

  it("passes every other message to the plugin and answers none of them", () => {
    const worker = fakeWorker({});
    run(worker.scope);
    const seen: unknown[] = [];
    worker.listeners.push((event) => seen.push(event.data));
    const others = ['{"vth":"ping"}', '{"vth":"ping","n":"7"}', '{"vth":"pong","n":1}', "not json", '{"id":1,"result":{}}', { vth: "ping", n: 1 }, "null"];
    for (const data of others) worker.deliver(data);
    expect(worker.posted).toEqual([]);
    expect(seen).toEqual(others);
  });

  it("keeps its own postMessage and JSON when the plugin replaces them", () => {
    const worker = fakeWorker({});
    const posted = worker.posted;
    run(worker.scope);
    worker.scope.postMessage = () => {
      throw new Error("replaced");
    };
    const parse = JSON.parse;
    JSON.parse = () => ({ vth: "nothing" });
    try {
      worker.deliver('{"vth":"ping","n":2}');
    } finally {
      JSON.parse = parse;
    }
    expect(posted).toEqual(['{"vth":"pong","n":2}']);
  });
});
