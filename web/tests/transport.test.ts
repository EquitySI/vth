import { afterEach, describe, expect, it, vi } from "vitest";
import { NotPairedError, REQUESTED_BY, httpTransport, setNotPairedHandler, type CliEvent } from "../src/api/transport";

// The browser transport (DIST-03): every gateway call is same-origin, carries X-Requested-By and never a token a
// script holds; the laptop's pairing travels in the server's HttpOnly cookie. A 401 means the pairing is gone: the
// handler runs (the page reloads to the sign-in page) and the call fails, never answering as if open.

interface Sent {
  url: string;
  init: RequestInit;
}

const sent: Sent[] = [];

function reply(status: number, body: string, type = "application/json") {
  return new Response(body, { status, headers: { "content-type": type } });
}

function fakeFetch(answer: (url: string) => Response) {
  const spy = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    sent.push({ url, init: init ?? {} });
    return answer(url);
  });
  vi.stubGlobal("fetch", spy);
  return spy;
}

function headersOf(call: Sent): Record<string, string> {
  return Object.fromEntries(Object.entries((call.init.headers ?? {}) as Record<string, string>).map(([k, v]) => [k.toLowerCase(), v]));
}

const OK = JSON.stringify({ ok: true, schema: "vt.version.v1", data: { version: "1" } });

afterEach(() => {
  sent.length = 0;
  vi.unstubAllGlobals();
  setNotPairedHandler(null);
});

describe("httpTransport.run", () => {
  it("sends one same-origin POST with the marker header and no token", async () => {
    fakeFetch(() => reply(200, OK));
    const envelope = await httpTransport.run(["version"]);
    expect(envelope.ok).toBe(true);
    expect(sent).toHaveLength(1);
    const call = sent[0]!;
    expect(call.url).toBe("/api/v1/cli");
    expect(call.init.method).toBe("POST");
    expect(call.init.credentials).toBe("same-origin");
    const headers = headersOf(call);
    expect(headers["x-requested-by"]).toBe(REQUESTED_BY["X-Requested-By"]);
    expect(headers["content-type"]).toBe("application/json");
    expect(headers.authorization).toBeUndefined();
    expect(JSON.parse(String(call.init.body))).toEqual({ argv: ["version"], stdin: null });
  });

  it("on 401 runs the not-paired handler once and fails with NotPairedError", async () => {
    fakeFetch(() => reply(401, JSON.stringify({ error: { kind: "UNAUTHORIZED", message: "x" } })));
    const handler = vi.fn();
    setNotPairedHandler(handler);
    const failure = await httpTransport.run(["runs", "list"]).catch((error: unknown) => error);
    expect(failure).toBeInstanceOf(NotPairedError);
    expect((failure as NotPairedError).status).toBe(401);
    expect(handler).toHaveBeenCalledTimes(1);
  });

  it("on another failure throws the status and leaves the pairing alone", async () => {
    fakeFetch(() => reply(403, JSON.stringify({ error: { kind: "CROSS_SITE_REQUEST" } })));
    const handler = vi.fn();
    setNotPairedHandler(handler);
    await expect(httpTransport.run(["version"])).rejects.toThrow("the gateway failed (403)");
    expect(handler).not.toHaveBeenCalled();
  });
});

describe("httpTransport.stream", () => {
  const lines = [
    { event: "start", call_id: "c_1" },
    { event: "progress", pct: 50 },
    { event: "result", ok: true, schema: "vt.version.v1", data: {} },
  ];

  it("posts with the marker, reads the events, and cancels with the marker too", async () => {
    fakeFetch((url) =>
      url.endsWith("/cancel") ? reply(200, "{}") : reply(200, lines.map((line) => JSON.stringify(line)).join("\n") + "\n", "application/x-ndjson"),
    );
    const seen: CliEvent[] = [];
    const handle = httpTransport.stream(["backtest", "a"], (event) => seen.push(event));
    const final = await handle.done;
    expect(final.ok).toBe(true);
    expect(seen.map((event) => event.event)).toEqual(["start", "progress", "result"]);
    handle.cancel();
    await vi.waitFor(() => expect(sent).toHaveLength(2));
    expect(sent[0]!.url).toBe("/api/v1/cli/stream");
    expect(sent[1]!.url).toBe("/api/v1/cli/c_1/cancel");
    for (const call of sent) {
      expect(call.init.credentials).toBe("same-origin");
      expect(headersOf(call)["x-requested-by"]).toBe("vth-web");
      expect(headersOf(call).authorization).toBeUndefined();
    }
  });

  it("on 401 runs the not-paired handler and the stream fails", async () => {
    fakeFetch(() => reply(401, "{}"));
    const handler = vi.fn();
    setNotPairedHandler(handler);
    const events: CliEvent[] = [];
    const handle = httpTransport.stream(["backtest", "a"], (event) => events.push(event));
    await expect(handle.done).rejects.toBeInstanceOf(NotPairedError);
    expect(handler).toHaveBeenCalledTimes(1);
    expect(events).toEqual([]);
  });
});
