import { createHash } from "node:crypto";
import { describe, expect, it, vi } from "vitest";
import { BRIDGE_POLICY, BRIDGE_SANDBOX, BRIDGE_SCRIPT, BRIDGE_SCRIPT_HASH, RELAY_MAX_BYTES, bridgeDocument, mountBridge, relayable } from "./bridge";
import { PRELUDE } from "./prelude";
import { MAX_MESSAGE_BYTES } from "../protocol";
import source from "./bridge.ts?raw";

describe("the bridge's source", () => {
  it("builds no element from a message and evaluates nothing", () => {
    expect(source).toContain("export function mountBridge");
    for (const word of ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval", "new Function", "createElement", "importScripts"]) {
      expect(source, word).not.toContain(word);
    }
  });
});

describe("the bridge's document", () => {
  it("allows its one script by its hash and nothing else", () => {
    expect(`sha256-${createHash("sha256").update(BRIDGE_SCRIPT, "utf8").digest("base64")}`).toBe(BRIDGE_SCRIPT_HASH);
    expect(BRIDGE_POLICY).toBe(
      `default-src 'none'; script-src '${BRIDGE_SCRIPT_HASH}'; connect-src 'none'; worker-src blob:; base-uri 'none'; form-action 'none'`,
    );
    expect(BRIDGE_SANDBOX).toBe("allow-scripts");
    expect(RELAY_MAX_BYTES).toBe(MAX_MESSAGE_BYTES);
    expect(BRIDGE_SCRIPT).toContain(`M=${RELAY_MAX_BYTES},`);
    const doc = new DOMParser().parseFromString(bridgeDocument(), "text/html");
    const metas = doc.querySelectorAll("meta[http-equiv]");
    expect(metas[0]?.getAttribute("http-equiv")).toBe("Content-Security-Policy");
    expect(metas[0]?.getAttribute("content")).toBe(BRIDGE_POLICY);
    expect(metas[1]?.getAttribute("content")).toBe("off");
    const scripts = doc.querySelectorAll("script");
    expect(scripts).toHaveLength(1);
    // The hash is of the text as the frame parses it.
    expect(scripts[0]?.textContent).toBe(BRIDGE_SCRIPT);
    expect(doc.querySelectorAll("[src],[href],link,iframe,img")).toHaveLength(0);
  });
});

describe("relayable", () => {
  it("passes a JSON object of at most 1 MB and nothing else", () => {
    expect(relayable('{"id":1,"method":"hello"}')).toBe(true);
    expect(relayable(JSON.stringify({ text: "x".repeat(RELAY_MAX_BYTES - 20) }))).toBe(true);
    for (const bad of [
      { id: 1 },
      42,
      null,
      undefined,
      "not json",
      '{"id":',
      "null",
      "[1,2]",
      '"text"',
      "7",
      JSON.stringify({ text: "x".repeat(RELAY_MAX_BYTES) }),
      // Fewer characters than the limit, more UTF-8 bytes.
      JSON.stringify({ text: "é".repeat(RELAY_MAX_BYTES / 2) }),
    ]) {
      expect(relayable(bad), String(bad).slice(0, 40)).toBe(false);
    }
  });
});

/** Runs `BRIDGE_SCRIPT` in a fake frame: its window listener, its parent, and the workers it makes. */
function fakeFrame() {
  const parent = { posted: [] as [unknown, string][], postMessage: (data: unknown, origin: string) => parent.posted.push([data, origin]) };
  let listener: ((event: object) => void) | null = null;
  const workers: { text: string; posted: unknown[]; onmessage?: (event: object) => void; onerror?: (event: object) => void }[] = [];
  const blobs = new Map<string, string>();
  class FakeBlob {
    constructor(readonly parts: string[]) {}
  }
  const scope = {
    parent,
    addEventListener: (type: string, fn: (event: object) => void) => {
      if (type === "message") listener = fn;
    },
    Blob: FakeBlob,
    URL: {
      createObjectURL: (blob: FakeBlob) => {
        const url = `blob:null/${blobs.size}`;
        blobs.set(url, blob.parts.join(""));
        return url;
      },
    },
    Worker: class {
      text: string;
      posted: unknown[] = [];
      constructor(url: string) {
        this.text = blobs.get(url) ?? "";
        workers.push(this);
      }
      postMessage(data: unknown) {
        this.posted.push(data);
      }
    },
  };
  new Function(...Object.keys(scope), BRIDGE_SCRIPT)(...Object.values(scope));
  const fromHost = (data: unknown, extra: object = {}) => listener?.({ source: parent, origin: "http://127.0.0.1:8123", data, ports: [], ...extra });
  return { parent, workers, fromHost, fromOther: (data: unknown) => listener?.({ source: {}, origin: "http://evil.test", data, ports: [] }) };
}

describe("BRIDGE_SCRIPT", () => {
  it("starts one worker from the host's text and relays only JSON objects, both ways", () => {
    const frame = fakeFrame();
    expect(frame.parent.posted).toEqual([['{"vth":"ready"}', "*"]]);
    frame.parent.posted.length = 0;
    frame.fromOther({ vthStart: "evil()" });
    expect(frame.workers).toHaveLength(0);
    frame.fromHost({ vthStart: "plugin()" });
    frame.fromHost({ vthStart: "second()" });
    expect(frame.workers.map((worker) => worker.text)).toEqual(["plugin()"]);
    const worker = frame.workers[0]!;
    frame.fromHost('{"vth":"ping","n":1}');
    frame.fromHost("not json");
    frame.fromHost({ vth: "ping" });
    frame.fromHost('{"a":1}', { origin: "http://other.test" });
    frame.fromOther('{"from":"other"}');
    expect((worker as unknown as { posted: unknown[] }).posted).toEqual(['{"vth":"ping","n":1}']);
    const send = (data: unknown, ports: unknown[] = []) => (worker as unknown as { onmessage: (event: object) => void }).onmessage({ data, ports });
    send('{"id":1,"method":"hello"}');
    for (const bad of [{ id: 2 }, "[1]", "nope", "null", 5, JSON.stringify({ x: "y".repeat(RELAY_MAX_BYTES) })]) send(bad);
    send('{"id":3}', [{}]);
    expect(frame.parent.posted).toEqual([['{"id":1,"method":"hello"}', "http://127.0.0.1:8123"]]);
  });

  it("tells the host when the worker fails", () => {
    const frame = fakeFrame();
    frame.parent.posted.length = 0;
    frame.fromHost({ vthStart: "throw 1" });
    const preventDefault = vi.fn();
    (frame.workers[0] as unknown as { onerror: (event: object) => void }).onerror({ preventDefault });
    expect(preventDefault).toHaveBeenCalled();
    expect(frame.parent.posted).toEqual([['{"vth":"crashed","message":""}', "http://127.0.0.1:8123"]]);
    // What the browser says of the error goes with it, at most 300 characters of it.
    (frame.workers[0] as unknown as { onerror: (event: object) => void }).onerror({ preventDefault, message: `Uncaught 1${"x".repeat(400)}` });
    expect(JSON.parse(frame.parent.posted[1]?.[0] as string)).toEqual({ vth: "crashed", message: `Uncaught 1${"x".repeat(290)}` });
  });
});

describe("mountBridge", () => {
  it("sandboxes the frame, starts the worker with the prelude first and passes on only the frame's JSON objects", () => {
    const frame = document.createElement("iframe");
    document.body.appendChild(frame);
    const target = frame.contentWindow!;
    const posted = vi.spyOn(target, "postMessage");
    const got: object[] = [];
    const bridge = mountBridge(frame, "plugin();", (message) => got.push(message));
    expect(frame.getAttribute("sandbox")).toBe("allow-scripts");
    expect(frame.getAttribute("referrerpolicy")).toBe("no-referrer");
    expect(frame.srcdoc).toBe(bridgeDocument());
    bridge.send({ vth: "ping", n: 1 });
    const message = (data: unknown, source: MessageEventSource | null = target) => window.dispatchEvent(new MessageEvent("message", { data, source }));
    // Nothing starts before the frame's script is ready, and only its own "ready" starts it.
    frame.dispatchEvent(new Event("load"));
    message('{"vth":"ready"}', window);
    message('{"id":0}');
    expect(posted).not.toHaveBeenCalled();
    message('{"vth":"ready"}');
    expect(posted.mock.calls).toEqual([
      [{ vthStart: `${PRELUDE}plugin();` }, "*"],
      ['{"vth":"ping","n":1}', "*"],
    ]);
    message('{"id":1}');
    message('{"id":2}', window);
    message("not json");
    message({ id: 3 });
    expect(got).toEqual([{ id: 1 }]);
    bridge.close();
    message('{"id":4}');
    expect(got).toEqual([{ id: 1 }]);
    frame.remove();
  });
});
