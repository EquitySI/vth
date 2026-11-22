import http from "http";
import {
  pair,
  me,
  unpair,
  normalizePairCode,
  type Target,
} from "../pairing";
import { RemoteError } from "../errors";
import type { Pairing } from "../../connection/store";

describe("Pairing API", () => {
  let server: http.Server;
  let serverPort: number;
  let serverHandler: (
    req: http.IncomingMessage,
    res: http.ServerResponse
  ) => void;
  let lastRequestBody: any = null;

  beforeAll((done) => {
    server = http.createServer((req, res) => {
      let data = "";
      req.on("data", (chunk) => {
        data += chunk;
      });
      req.on("end", () => {
        lastRequestBody = data ? JSON.parse(data) : null;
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
    lastRequestBody = null;
  });

  describe("Code normalization", () => {
    it("normalizes uppercase, spaces, and dashes", () => {
      expect(normalizePairCode("abcd-efgh")).toBe("ABCDEFGH");
      expect(normalizePairCode("abcd efgh")).toBe("ABCDEFGH");
      expect(normalizePairCode("abcdefgh")).toBe("ABCDEFGH");
      expect(normalizePairCode("  ABCD - efgh  ")).toBe("ABCDEFGH");
    });
  });

  describe("pair()", () => {
    it("successfully pairs and returns PairResponse", async () => {
      serverHandler = (_req, res) => {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            device_id: "d_12345",
            token: "pGZ0b3cnN1Tq2c5m3K8xQyVvD1rA7sEo9LhJ4uWfB6k",
            scope: "mobile",
            server: {
              name: "workstation",
              version: "0.1.0",
              home_label: "trading",
            },
          })
        );
      };

      const target: Target = {
        scheme: "http",
        host: "127.0.0.1",
        port: serverPort,
      };

      const res = await pair(target, "abcd-efgh", "Kim's Phone", "ios", {
        fetchFn: globalThis.fetch,
      });

      expect(res.device_id).toBe("d_12345");
      expect(res.token).toBe("pGZ0b3cnN1Tq2c5m3K8xQyVvD1rA7sEo9LhJ4uWfB6k");
      expect(res.scope).toBe("mobile");
      expect(res.server.name).toBe("workstation");
      expect(lastRequestBody).toEqual({
        code: "ABCDEFGH",
        device_name: "Kim's Phone",
        platform: "ios",
      });
    });

    it("throws PAIR_CODE_INVALID on 401 response", async () => {
      serverHandler = (_req, res) => {
        res.writeHead(401, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            error: {
              kind: "PAIR_CODE_INVALID",
              message: "Invalid pairing code",
            },
          })
        );
      };

      const target: Target = {
        scheme: "http",
        host: "127.0.0.1",
        port: serverPort,
      };

      await expect(
        pair(target, "wrong-code", "Device", "android", {
          fetchFn: globalThis.fetch,
        })
      ).rejects.toMatchObject({
        kind: "PAIR_CODE_INVALID",
        status: 401,
      });
    });

    it("throws PAIR_RATE_LIMITED with retryAfterS on 429 response", async () => {
      serverHandler = (_req, res) => {
        res.writeHead(429, {
          "Content-Type": "application/json",
          "Retry-After": "60",
        });
        res.end(
          JSON.stringify({
            error: {
              kind: "PAIR_RATE_LIMITED",
              message: "Too many failed attempts",
            },
          })
        );
      };

      const target: Target = {
        scheme: "http",
        host: "127.0.0.1",
        port: serverPort,
      };

      const err = await pair(target, "code", "Device", "android", {
        fetchFn: globalThis.fetch,
      }).catch((e) => e);

      expect(err).toBeInstanceOf(RemoteError);
      expect(err.kind).toBe("PAIR_RATE_LIMITED");
      expect(err.retryAfterS).toBe(60);
    });

    it("throws INVALID_REQUEST on 422 response", async () => {
      serverHandler = (_req, res) => {
        res.writeHead(422, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            error: { message: "Invalid device_name" },
          })
        );
      };

      const target: Target = {
        scheme: "http",
        host: "127.0.0.1",
        port: serverPort,
      };

      await expect(
        pair(target, "code", "", "ios", {
          fetchFn: globalThis.fetch,
        })
      ).rejects.toMatchObject({
        kind: "INVALID_REQUEST",
        status: 422,
      });
    });

    it("throws NETWORK error when server is unreachable", async () => {
      const target: Target = {
        scheme: "http",
        host: "127.0.0.1",
        port: 59999,
      };

      await expect(
        pair(target, "code", "Device", "ios", {
          timeoutMs: 500,
          fetchFn: globalThis.fetch,
        })
      ).rejects.toMatchObject({
        kind: "NETWORK",
      });
    });
  });

  describe("me()", () => {
    const mockPairing: Pairing = {
      scheme: "http",
      host: "127.0.0.1",
      port: 0,
      token: "valid-token",
      deviceId: "d_12345",
      deviceName: "Phone",
      serverName: "workstation",
      serverVersion: "0.1.0",
      homeLabel: "trading",
      pairedAt: "2026-11-22T04:30:00Z",
    };

    it("successfully fetches me info", async () => {
      serverHandler = (_req, res) => {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            device_id: "d_12345",
            name: "Phone",
            platform: "ios",
            scope: "mobile",
            created: "2026-11-22T04:30:00Z",
            last_seen: "2026-11-22T04:45:10Z",
            server: {
              name: "workstation",
              version: "0.1.0",
              home_label: "trading",
            },
          })
        );
      };

      const res = await me(
        { ...mockPairing, port: serverPort },
        { fetchFn: globalThis.fetch }
      );
      expect(res.device_id).toBe("d_12345");
      expect(res.name).toBe("Phone");
      expect(res.server.name).toBe("workstation");
    });

    it("throws UNAUTHORIZED on 401 response", async () => {
      serverHandler = (_req, res) => {
        res.writeHead(401, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ error: { message: "Revoked" } }));
      };

      await expect(
        me(
          { ...mockPairing, port: serverPort },
          { fetchFn: globalThis.fetch }
        )
      ).rejects.toMatchObject({
        kind: "UNAUTHORIZED",
        status: 401,
      });
    });
  });

  describe("unpair()", () => {
    it("successfully calls unpair and ignores network error", async () => {
      let unpairCalled = false;
      serverHandler = (_req, res) => {
        unpairCalled = true;
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ device_id: "d_123", revoked: true }));
      };

      const mockPairing: Pairing = {
        scheme: "http",
        host: "127.0.0.1",
        port: serverPort,
        token: "token",
        deviceId: "d_123",
        deviceName: "Phone",
        serverName: "ws",
        serverVersion: "0.1.0",
        homeLabel: "trading",
        pairedAt: "2026-11-22T00:00:00Z",
      };

      await expect(
        unpair(mockPairing, { fetchFn: globalThis.fetch })
      ).resolves.toBeUndefined();
      expect(unpairCalled).toBe(true);

      // Verify unpair does not throw even on a closed port
      await expect(
        unpair(
          { ...mockPairing, port: 59998 },
          { fetchFn: globalThis.fetch, timeoutMs: 300 }
        )
      ).resolves.toBeUndefined();
    });
  });
});
