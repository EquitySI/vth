// Detached chat calls in the transport (Spec 30 section 11.2, 11.5, 11.10).
import http from "http";
import { createHttpTransport, isChatSend } from "../http";
import { RemoteError } from "../errors";
import type { CliEvent } from "../transport";

describe("detached calls in the HTTP transport", () => {
  let server: http.Server;
  let port: number;
  let bodies: any[] = [];
  let handler: (body: any, res: http.ServerResponse) => void;

  beforeAll((done) => {
    server = http.createServer((req, res) => {
      let data = "";
      req.on("data", (chunk) => {
        data += chunk;
      });
      req.on("end", () => {
        const body = data ? JSON.parse(data) : null;
        bodies.push(body);
        handler(body, res);
      });
    });
    server.listen(0, "127.0.0.1", () => {
      port = (server.address() as any).port;
      done();
    });
  });

  afterAll((done) => {
    server.close(done);
  });

  beforeEach(() => {
    bodies = [];
    handler = (_body, res) => {
      res.writeHead(200, { "Content-Type": "application/x-ndjson" });
      res.end(
        '{"event":"start","call_id":"c_0123456789","command":"chat send","detached":true,"seq":1}\n' +
          '{"event":"result","ok":true,"schema":"vt.chat.send.v1","data":{},"seq":2}\n'
      );
    };
  });

  const transport = () =>
    createHttpTransport({
      baseUrl: `http://127.0.0.1:${port}`,
      getToken: () => "t",
      fetchFn: globalThis.fetch,
    });

  it("starts only chat send detached", async () => {
    await transport().stream(["chat", "send", "--ndjson", "--", "s_1", "hi"], () => undefined).done;
    await transport().stream(["runs", "list"], () => undefined).done;
    expect(bodies[0]).toEqual({ argv: ["chat", "send", "--ndjson", "--", "s_1", "hi"], detach: true });
    expect(bodies[1]).toEqual({ argv: ["runs", "list"] });
    expect(isChatSend(["chat", "sessions", "list"])).toBe(false);
  });

  it("attaches with the call id and the last seq, and knows the call id at once", async () => {
    handler = (_body, res) => {
      res.writeHead(200, { "Content-Type": "application/x-ndjson" });
      res.end(
        '{"event":"attached","call_id":"c_0123456789","first":1,"last":3,"running":true}\n' +
          '{"event":"gap","from":4,"to":4}\n' +
          '{"event":"delta","text":"x","seq":5}\n' +
          '{"event":"result","ok":true,"schema":"vt.chat.send.v1","data":{},"seq":6}\n'
      );
    };
    const events: CliEvent[] = [];
    const handle = transport().attach!("c_0123456789", 3, (event) => events.push(event));
    expect(await handle.callId).toBe("c_0123456789");
    const envelope = await handle.done;
    expect(envelope.ok).toBe(true);
    expect(bodies[0]).toEqual({ attach: "c_0123456789", after: 3 });
    expect(events.map((e) => e.event)).toEqual(["attached", "gap", "delta", "result"]);
  });

  it("maps CALL_NOT_FOUND to its own error kind", async () => {
    handler = (_body, res) => {
      res.writeHead(404, { "Content-Type": "application/json" });
      res.end(
        JSON.stringify({
          error: {
            kind: "CALL_NOT_FOUND",
            message: "this reply is no longer on the PC; reload the chat",
            details: {},
            problems: [],
            request_id: "q_0000000000",
          },
        })
      );
    };
    const handle = transport().attach!("c_0123456789", 0, () => undefined);
    await expect(handle.done).rejects.toMatchObject({ kind: "CALL_NOT_FOUND", status: 404 });
    await expect(handle.done).rejects.toBeInstanceOf(RemoteError);
  });
});
