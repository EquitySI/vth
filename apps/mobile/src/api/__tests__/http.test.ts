import http from "http";
import { createHttpTransport } from "../http";
import { CERTIFICATE_MESSAGE, RemoteError } from "../errors";
import { createPinnedFetch, type PinnedHttpNative } from "../tls";

describe("HttpTransport", () => {
  let server: http.Server;
  let serverPort: number;
  let lastRequest: {
    method?: string;
    url?: string;
    headers?: http.IncomingHttpHeaders;
    body?: any;
  } = {};
  let serverHandler: (
    req: http.IncomingMessage,
    res: http.ServerResponse
  ) => void;

  beforeAll((done) => {
    server = http.createServer((req, res) => {
      let data = "";
      req.on("data", (chunk) => {
        data += chunk;
      });
      req.on("end", () => {
        lastRequest = {
          method: req.method,
          url: req.url,
          headers: req.headers,
          body: data ? JSON.parse(data) : null,
        };
        serverHandler(req, res);
      });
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
    lastRequest = {};
    serverHandler = (_req, res) => {
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(JSON.stringify({ ok: true, schema: "vt.test.v1", data: { hello: "world" } }));
    };
  });

  it("sends Bearer token and JSON content-type on every call", async () => {
    const transport = createHttpTransport({
      baseUrl: `http://127.0.0.1:${serverPort}`,
      getToken: () => "secret-token-123",
      fetchFn: globalThis.fetch,
    });

    const res = await transport.run(["runs", "list"]);
    expect(res.ok).toBe(true);
    expect(lastRequest.method).toBe("POST");
    expect(lastRequest.url).toBe("/api/v1/cli");
    expect(lastRequest.headers?.authorization).toBe("Bearer secret-token-123");
    expect(lastRequest.headers?.["content-type"]).toBe("application/json");
  });

  it("sends the argv alone when no text and no request id are given", async () => {
    const transport = createHttpTransport({
      baseUrl: `http://127.0.0.1:${serverPort}`,
      getToken: () => "token",
      fetchFn: globalThis.fetch,
    });

    await transport.run(["runs", "show", "--", "r_123"]);
    expect(lastRequest.body).toEqual({ argv: ["runs", "show", "--", "r_123"] });
  });

  it("sends stdin and request_id on both routes when they are given", async () => {
    const transport = createHttpTransport({
      baseUrl: `http://127.0.0.1:${serverPort}`,
      getToken: () => "token",
      fetchFn: globalThis.fetch,
    });
    const argv = ["bots", "soul", "set", "--", "scout", "-"];
    const body = { argv, stdin: "- first line\n", request_id: "tap-0001" };

    await transport.run(argv, { stdin: body.stdin, requestId: "tap-0001" });
    expect(lastRequest.body).toEqual(body);
    // An empty text is a text: the person cleared the field.
    await transport.run(argv, { stdin: "" });
    expect(lastRequest.body).toEqual({ argv, stdin: "" });

    serverHandler = (_req, res) => {
      res.writeHead(200, { "Content-Type": "application/x-ndjson" });
      const envelope = { ok: true, schema: "vt.test.v1", data: {} };
      res.end(`${JSON.stringify({ event: "result", schema: "vt.test.v1", envelope })}\n`);
    };
    await transport.stream(argv, () => undefined, { stdin: body.stdin, requestId: "tap-0001" }).done;
    expect(lastRequest.url).toBe("/api/v1/cli/stream");
    expect(lastRequest.body).toEqual(body);
  });

  it("refuses redirects with redirect: error", async () => {
    serverHandler = (_req, res) => {
      res.writeHead(302, { Location: "/redirected" });
      res.end();
    };

    const transport = createHttpTransport({
      baseUrl: `http://127.0.0.1:${serverPort}`,
      fetchFn: globalThis.fetch,
    });

    await expect(transport.run(["version"])).rejects.toThrow();
  });

  describe("Error mapping table", () => {
    it("maps 401 to UNAUTHORIZED and triggers onUnauthorized callback", async () => {
      let unauthorizedCalled = false;
      serverHandler = (_req, res) => {
        res.writeHead(401, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ error: { kind: "UNAUTHORIZED", message: "Token revoked" } }));
      };

      const transport = createHttpTransport({
        baseUrl: `http://127.0.0.1:${serverPort}`,
        onUnauthorized: () => {
          unauthorizedCalled = true;
        },
        fetchFn: globalThis.fetch,
      });

      await expect(transport.run(["runs", "list"])).rejects.toMatchObject({
        kind: "UNAUTHORIZED",
        status: 401,
      });
      expect(unauthorizedCalled).toBe(true);
    });

    it("maps 403 to FORBIDDEN_COMMAND", async () => {
      serverHandler = (_req, res) => {
        res.writeHead(403, { "Content-Type": "application/json" });
        res.end(JSON.stringify({
          error: {
            kind: "FORBIDDEN_COMMAND",
            message: "'backtest' is forbidden from mobile",
            details: { command: "backtest" },
          },
        }));
      };

      const transport = createHttpTransport({
        baseUrl: `http://127.0.0.1:${serverPort}`,
        fetchFn: globalThis.fetch,
      });

      const err = await transport.run(["backtest"]).catch((e) => e);
      expect(err).toBeInstanceOf(RemoteError);
      expect(err.kind).toBe("FORBIDDEN_COMMAND");
      expect(err.status).toBe(403);
      expect(err.details).toEqual({ command: "backtest" });
    });

    it("maps 422 to INVALID_REQUEST", async () => {
      serverHandler = (_req, res) => {
        res.writeHead(422, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ error: { message: "Invalid argument" } }));
      };

      const transport = createHttpTransport({
        baseUrl: `http://127.0.0.1:${serverPort}`,
        fetchFn: globalThis.fetch,
      });

      await expect(transport.run(["bad-cmd"])).rejects.toMatchObject({
        kind: "INVALID_REQUEST",
        status: 422,
      });
    });

    it("maps 429 with Retry-After header to PAIR_RATE_LIMITED / TOO_MANY_CALLS", async () => {
      serverHandler = (_req, res) => {
        res.writeHead(429, {
          "Content-Type": "application/json",
          "Retry-After": "45",
        });
        res.end(JSON.stringify({
          error: { kind: "PAIR_RATE_LIMITED", message: "Rate limit exceeded" },
        }));
      };

      const transport = createHttpTransport({
        baseUrl: `http://127.0.0.1:${serverPort}`,
        fetchFn: globalThis.fetch,
      });

      const err = await transport.run(["runs", "list"]).catch((e) => e);
      expect(err.kind).toBe("PAIR_RATE_LIMITED");
      expect(err.status).toBe(429);
      expect(err.retryAfterS).toBe(45);
    });

    it("maps 404 to NOT_FOUND", async () => {
      serverHandler = (_req, res) => {
        res.writeHead(404, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ error: { message: "Route not found" } }));
      };

      const transport = createHttpTransport({
        baseUrl: `http://127.0.0.1:${serverPort}`,
        fetchFn: globalThis.fetch,
      });

      await expect(transport.run(["unknown"])).rejects.toMatchObject({
        kind: "NOT_FOUND",
        status: 404,
      });
    });

    it("maps 500 to SERVER error", async () => {
      serverHandler = (_req, res) => {
        res.writeHead(500, { "Content-Type": "text/plain" });
        res.end("Internal Server Error");
      };

      const transport = createHttpTransport({
        baseUrl: `http://127.0.0.1:${serverPort}`,
        fetchFn: globalThis.fetch,
      });

      await expect(transport.run(["version"])).rejects.toMatchObject({
        kind: "SERVER",
        status: 500,
      });
    });

    it("maps 200 with invalid JSON to BAD_RESPONSE", async () => {
      serverHandler = (_req, res) => {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end("NOT_JSON{{{");
      };

      const transport = createHttpTransport({
        baseUrl: `http://127.0.0.1:${serverPort}`,
        fetchFn: globalThis.fetch,
      });

      await expect(transport.run(["version"])).rejects.toMatchObject({
        kind: "BAD_RESPONSE",
      });
    });

    it("maps request timeout to TIMEOUT", async () => {
      serverHandler = (_req, _res) => {
        // Intentionally never respond
      };

      const transport = createHttpTransport({
        baseUrl: `http://127.0.0.1:${serverPort}`,
        timeoutMs: 50,
        fetchFn: globalThis.fetch,
      });

      // In words for a person, for a read and for a change alike: no number and no name of a request.
      for (const args of [["version"], ["connectors", "halt", "fake:main"]]) {
        await expect(transport.run(args)).rejects.toMatchObject({ kind: "TIMEOUT", message: "The PC did not answer in time." });
      }
      await expect(transport.stream!(["chat", "send"], () => undefined).done).rejects.toMatchObject({ kind: "TIMEOUT", message: "The PC did not answer in time." });
    });

    it("maps caller abort signal to ABORTED", async () => {
      serverHandler = (_req, _res) => {
        // Never respond
      };

      const transport = createHttpTransport({
        baseUrl: `http://127.0.0.1:${serverPort}`,
        timeoutMs: 5000,
        fetchFn: globalThis.fetch,
      });

      const controller = new AbortController();
      const runPromise = transport.run(["version"], { signal: controller.signal });
      controller.abort();

      await expect(runPromise).rejects.toMatchObject({
        kind: "ABORTED",
      });
    });

    it("maps connection failure to NETWORK", async () => {
      // Port that is closed
      const transport = createHttpTransport({
        baseUrl: "http://127.0.0.1:54321",
        timeoutMs: 500,
        fetchFn: globalThis.fetch,
      });

      await expect(transport.run(["version"])).rejects.toMatchObject({
        kind: "NETWORK",
      });
    });
  });
});

describe("HttpTransport over TLS (Spec 30 Section 5.9.4)", () => {
  const FP = "0123456789abcdef".repeat(4);
  const OTHER = "fedcba9876543210".repeat(4);
  const b64 = (text: string) => Buffer.from(text, "utf8").toString("base64");

  /** The fake module's "server" presents `serverFp` and answers every request with `chunks`. */
  function fakeModule(serverFp: string, chunks: string[]) {
    const sent: { url: string; headers: Record<string, string>; body: string | null }[] = [];
    const native: jest.Mocked<PinnedHttpNative> = {
      request: jest.fn(async (request) => {
        if (request.fingerprint !== serverFp) {
          throw Object.assign(new Error("no match"), { code: "ERR_CERTIFICATE_MISMATCH" });
        }
        sent.push({ url: request.url, headers: request.headers, body: request.body });
        return { status: 200, statusText: "OK", headers: {} };
      }),
      readChunk: jest.fn(),
      cancel: jest.fn(async (_id: string) => undefined),
    };
    const queue = [...chunks];
    native.readChunk.mockImplementation(async () => {
      const next = queue.shift();
      return next === undefined ? null : b64(next);
    });
    return { native, sent };
  }

  const envelope = JSON.stringify({ ok: true, schema: "vt.test.v1", data: { hello: "pinned" } });

  it("sends an https target through the module and an http target through fetch", async () => {
    const { native, sent } = fakeModule(FP, [envelope]);
    const httpFetch = jest.fn(
      async () => new Response(envelope, { status: 200, headers: { "content-type": "application/json" } })
    );

    const secure = createHttpTransport({
      baseUrl: "https://10.0.0.5:8765",
      getToken: () => "tok",
      fp: FP,
      pinnedFetchFn: createPinnedFetch(native, FP),
      fetchFn: httpFetch as unknown as typeof fetch,
    });
    const plain = createHttpTransport({
      baseUrl: "http://10.0.0.5:8765",
      getToken: () => "tok",
      fp: FP,
      pinnedFetchFn: createPinnedFetch(native, FP),
      fetchFn: httpFetch as unknown as typeof fetch,
    });

    await expect(secure.run(["version"])).resolves.toMatchObject({ data: { hello: "pinned" } });
    expect(httpFetch).not.toHaveBeenCalled();
    expect(sent).toEqual([
      {
        url: "https://10.0.0.5:8765/api/v1/cli",
        headers: { "content-type": "application/json", authorization: "Bearer tok" },
        body: '{"argv":["version"]}',
      },
    ]);

    await plain.run(["version"]);
    expect(httpFetch).toHaveBeenCalledTimes(1);
    expect(native.request).toHaveBeenCalledTimes(1);
  });

  it("gives CERTIFICATE with its text for another certificate, sends nothing and does not retry", async () => {
    const { native, sent } = fakeModule(OTHER, [envelope]);
    const failures: RemoteError[] = [];
    const transport = createHttpTransport({
      baseUrl: "https://10.0.0.5:8765",
      getToken: () => "secret-token",
      fp: FP,
      pinnedFetchFn: createPinnedFetch(native, FP),
      onTransportFailure: (err) => failures.push(err),
    });

    await expect(transport.run(["version"])).rejects.toMatchObject({
      kind: "CERTIFICATE",
      message: CERTIFICATE_MESSAGE,
    });

    expect(native.request).toHaveBeenCalledTimes(1);
    expect(sent).toEqual([]);
    expect(native.readChunk).not.toHaveBeenCalled();
    expect(failures.map((f) => f.kind)).toEqual(["CERTIFICATE"]);
  });

  it("fails a stream with CERTIFICATE before any event", async () => {
    const { native } = fakeModule(OTHER, []);
    const transport = createHttpTransport({
      baseUrl: "https://10.0.0.5:8765",
      getToken: () => "tok",
      fp: FP,
      pinnedFetchFn: createPinnedFetch(native, FP),
    });
    const events: unknown[] = [];

    const handle = transport.stream(["chat", "send", "--", "hi"], (event) => events.push(event));

    await expect(handle.done).rejects.toMatchObject({ kind: "CERTIFICATE" });
    await expect(handle.callId).resolves.toBeNull();
    expect(events).toEqual([]);
  });

  it("streams NDJSON of a detached chat send through the module", async () => {
    const lines = [
      { event: "start", call_id: "c_1" },
      { event: "delta", text: "Hel" },
      { event: "result", ok: true, schema: "vt.chat.send.v1", data: { text: "Hello" } },
    ].map((event) => JSON.stringify(event) + "\n");
    const { native, sent } = fakeModule(FP, [lines[0], lines[1].slice(0, 10), lines[1].slice(10) + lines[2]]);
    const transport = createHttpTransport({
      baseUrl: "https://10.0.0.5:8765",
      getToken: () => "tok",
      fp: FP,
      pinnedFetchFn: createPinnedFetch(native, FP),
    });
    const events: { event: string }[] = [];

    const handle = transport.stream(["chat", "send", "--ndjson", "--", "hi"], (event) => events.push(event));
    const done = await handle.done;

    expect(await handle.callId).toBe("c_1");
    expect(events.map((e) => e.event)).toEqual(["start", "delta", "result"]);
    expect(done.data).toEqual({ text: "Hello" });
    expect(sent[0].url).toBe("https://10.0.0.5:8765/api/v1/cli/stream");
    expect(JSON.parse(sent[0].body ?? "{}")).toEqual({ argv: ["chat", "send", "--ndjson", "--", "hi"], detach: true });
  });

  it("maps a 3xx from the PC to a SERVER error and does not follow it", async () => {
    const native: PinnedHttpNative = {
      request: jest.fn(async () => ({ status: 302, statusText: "Found", headers: { location: "https://elsewhere.invalid/" } })),
      readChunk: jest.fn(async () => null),
      cancel: jest.fn(async (_id: string) => undefined),
    };
    const transport = createHttpTransport({
      baseUrl: "https://10.0.0.5:8765",
      fp: FP,
      pinnedFetchFn: createPinnedFetch(native, FP),
    });

    await expect(transport.run(["version"])).rejects.toMatchObject({ kind: "SERVER", status: 302 });
    expect(native.request).toHaveBeenCalledTimes(1);
  });

  it("refuses an https target in a build without the module, before any request", async () => {
    const httpFetch = jest.fn();
    const transport = createHttpTransport({ baseUrl: "https://10.0.0.5:8765", fp: FP });

    await expect(transport.run(["version"])).rejects.toMatchObject({ kind: "NETWORK" });
    expect(httpFetch).not.toHaveBeenCalled();
  });

  it("sends the timeout of a request that the module never answers as TIMEOUT", async () => {
    const native: PinnedHttpNative = {
      request: jest.fn(() => new Promise(() => undefined)),
      readChunk: jest.fn(),
      cancel: jest.fn(async (_id: string) => undefined),
    };
    const transport = createHttpTransport({
      baseUrl: "https://10.0.0.5:8765",
      fp: FP,
      pinnedFetchFn: createPinnedFetch(native, FP),
      timeoutMs: 20,
    });

    await expect(transport.run(["version"])).rejects.toMatchObject({ kind: "TIMEOUT" });
    expect(native.cancel).toHaveBeenCalledTimes(1);
  });
});
