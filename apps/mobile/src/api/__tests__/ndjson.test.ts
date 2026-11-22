import http from "http";
import { NdjsonParser } from "../ndjson";
import { createHttpTransport } from "../http";
import { RemoteError } from "../errors";
import type { CliEvent } from "../transport";

describe("NDJSON Parser and Streaming", () => {
  it("decodes NDJSON lines properly across chunks", () => {
    const events: CliEvent[] = [];
    let callId: string | null = null;

    const parser = new NdjsonParser({
      onEvent: (e) => events.push(e),
      onCallId: (id) => {
        callId = id;
      },
    });

    const chunk1 = Buffer.from('{"event":"start","call_id":"c_999","command":"chat send"}\n{"event":"delta","text":"Hel');
    const chunk2 = Buffer.from('lo "}\n{"event":"delta","text":"World"}\n{"event":"result","ok":true,"schema":"vt.chat.v1","data":{"text":"Done"}}\n');

    parser.feed(new Uint8Array(chunk1));
    expect(callId).toBe("c_999");
    expect(events.length).toBe(1);

    const finalEnv = parser.feed(new Uint8Array(chunk2));
    expect(finalEnv).not.toBeNull();
    expect(finalEnv?.ok).toBe(true);
    expect(finalEnv?.data).toEqual({ text: "Done" });
    expect(events.length).toBe(4);
  });

  it("handles multi-byte UTF-8 character split across chunks without corruption", () => {
    const events: CliEvent[] = [];
    const parser = new NdjsonParser({
      onEvent: (e) => events.push(e),
    });

    // 🚀 is 4 bytes: 0xf0 0x9f 0x9a 0x80 in UTF-8
    const linePrefix = Buffer.from('{"event":"delta","text":"Rocket: ');
    const rocketByte1 = Buffer.from([0xf0, 0x9f]);
    const rocketByte2 = Buffer.from([0x9a, 0x80]);
    const lineSuffix = Buffer.from('"}\n{"event":"result","ok":true,"schema":"test","data":{}}\n');

    const chunk1 = Buffer.concat([linePrefix, rocketByte1]);
    const chunk2 = Buffer.concat([rocketByte2, lineSuffix]);

    parser.feed(new Uint8Array(chunk1));
    const finalEnv = parser.feed(new Uint8Array(chunk2));

    expect(finalEnv?.ok).toBe(true);
    expect(events[0]).toEqual({ event: "delta", text: "Rocket: 🚀" });
  });

  it("fails with BAD_RESPONSE when a line is not valid JSON", () => {
    const parser = new NdjsonParser({
      onEvent: () => {},
    });

    const chunk = Buffer.from('{"event":"start"}\nTHIS IS NOT JSON\n{"event":"result","ok":true}\n');
    expect(() => parser.feed(new Uint8Array(chunk))).toThrow(RemoteError);
    try {
      parser.feed(new Uint8Array(chunk));
    } catch (err: any) {
      expect(err.kind).toBe("BAD_RESPONSE");
    }
  });

  it("fails with BAD_RESPONSE when stream closes before result or error event", () => {
    const parser = new NdjsonParser({
      onEvent: () => {},
    });

    const chunk = Buffer.from('{"event":"start","call_id":"c_123"}\n{"event":"delta","text":"partial"}\n');
    parser.feed(new Uint8Array(chunk));

    expect(() => parser.finish()).toThrow(RemoteError);
    try {
      parser.finish();
    } catch (err: any) {
      expect(err.kind).toBe("BAD_RESPONSE");
      expect(err.message).toBe("the connection closed before the command finished");
    }
  });

  describe("Stream handle cancel behaviour", () => {
    let server: http.Server;
    let serverPort: number;
    let cancelCalledWithId: string | null = null;

    beforeAll((done) => {
      server = http.createServer((req, res) => {
        if (req.url?.startsWith("/api/v1/cli/") && req.url.endsWith("/cancel")) {
          const parts = req.url.split("/");
          cancelCalledWithId = parts[parts.length - 2];
          res.writeHead(200, { "Content-Type": "application/json" });
          res.end(JSON.stringify({ ok: true }));
          return;
        }

        if (req.url === "/api/v1/cli/stream") {
          res.writeHead(200, {
            "Content-Type": "application/x-ndjson",
            "Transfer-Encoding": "chunked",
          });
          res.write('{"event":"start","call_id":"c_cancel_test"}\n');
          res.write('{"event":"delta","text":"streaming..."}\n');
          // Intentionally do not close yet
        }
      });
      server.listen(0, "127.0.0.1", () => {
        const addr = server.address() as any;
        serverPort = addr.port;
        done();
      });
    });

    afterAll((done) => {
      server.close(done);
    });

    beforeEach(() => {
      cancelCalledWithId = null;
    });

    it("cancels using call id once call id is received", async () => {
      const transport = createHttpTransport({
        baseUrl: `http://127.0.0.1:${serverPort}`,
        fetchFn: globalThis.fetch,
      });

      const handle = transport.stream(["chat", "send"], () => {});
      const callId = await handle.callId;
      expect(callId).toBe("c_cancel_test");

      await handle.cancel();
      expect(cancelCalledWithId).toBe("c_cancel_test");
      await expect(handle.done).rejects.toMatchObject({ kind: "ABORTED" });
    });

    it("aborts when cancel is called before call id is known", async () => {
      const slowServer = http.createServer((_req, _res) => {
        // Deliberately delay sending anything
      });

      await new Promise<void>((resolve) => {
        slowServer.listen(0, "127.0.0.1", () => resolve());
      });
      const slowPort = (slowServer.address() as any).port;

      const transport = createHttpTransport({
        baseUrl: `http://127.0.0.1:${slowPort}`,
        fetchFn: globalThis.fetch,
      });

      const handle = transport.stream(["chat", "send"], () => {});
      await handle.cancel();

      await expect(handle.done).rejects.toMatchObject({
        kind: "ABORTED",
      });

      await new Promise<void>((resolve) => slowServer.close(() => resolve()));
    });
  });
});
