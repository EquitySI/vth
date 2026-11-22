import http from "http";
import { createHttpTransport } from "../http";
import { RemoteError } from "../errors";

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

  it("sends argv and never includes stdin in body", async () => {
    const transport = createHttpTransport({
      baseUrl: `http://127.0.0.1:${serverPort}`,
      getToken: () => "token",
      fetchFn: globalThis.fetch,
    });

    await transport.run(["runs", "show", "--", "r_123"]);
    expect(lastRequest.body).toEqual({ argv: ["runs", "show", "--", "r_123"] });
    expect(lastRequest.body.stdin).toBeUndefined();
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

      await expect(transport.run(["version"])).rejects.toMatchObject({
        kind: "TIMEOUT",
      });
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
