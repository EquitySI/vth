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
            token: "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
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

      const res = await pair(target, "abcd-efgh", "Alex's Phone", "ios", {
        fetchFn: globalThis.fetch,
      });

      expect(res.device_id).toBe("d_12345");
      expect(res.token).toBe("AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA");
      expect(res.scope).toBe("mobile");
      expect(res.server.name).toBe("workstation");
      expect(lastRequestBody).toEqual({
        code: "ABCDEFGH",
        device_name: "Alex's Phone",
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
              details: { answer: "PAIR_CODE_USED", tries_left: 3 },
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
        details: { answer: "PAIR_CODE_USED", tries_left: 3 },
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
        res.end(JSON.stringify({ error: { kind: "DEVICE_REVOKED", message: "Revoked", details: { revoked_at: "2026-12-20T09:00:00Z" } } }));
      };

      await expect(
        me(
          { ...mockPairing, port: serverPort },
          { fetchFn: globalThis.fetch }
        )
      ).rejects.toMatchObject({
        kind: "UNAUTHORIZED",
        status: 401,
        details: { revoked_at: "2026-12-20T09:00:00Z" },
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

  describe("TLS target", () => {
    it("refuses an HTTPS target without a valid certificate fingerprint", async () => {
      const fetchFn = jest.fn();

      await expect(
        pair(
          { scheme: "https", host: "127.0.0.1", port: 8765 },
          "abcd-efgh",
          "Phone",
          "ios",
          { fetchFn: fetchFn as unknown as typeof fetch }
        )
      ).rejects.toMatchObject({ kind: "BAD_RESPONSE" });
      expect(fetchFn).not.toHaveBeenCalled();
    });

    it("sends the pairing request to the HTTPS target and never follows redirects", async () => {
      const fetchFn = jest.fn().mockResolvedValue({
        status: 200,
        ok: true,
        headers: { get: () => null },
        json: async () => ({
          device_id: "d_tls",
          token: "token",
          scope: "mobile",
          server: { name: "workstation", version: "0.1.0", home_label: "trading" },
        }),
      });
      const fp = "ab".repeat(32);

      await pair(
        { scheme: "https", host: "127.0.0.1", port: 8765, fp },
        "abcd-efgh",
        "Phone",
        "ios",
        { fetchFn: fetchFn as unknown as typeof fetch }
      );

      expect(fetchFn).toHaveBeenCalledWith(
        "https://127.0.0.1:8765/api/v1/remote/pair",
        expect.objectContaining({ method: "POST", redirect: "error" })
      );
    });
  });
  describe("https targets (Spec 30 Section 5.9.4)", () => {
    const FP = "ab".repeat(32);
    const secure: Target = { scheme: "https", host: "10.0.0.5", port: 8765, fp: FP };

    it("never lets the platform trust store decide: no module and no injected fetch means no request", async () => {
      const calls = jest.fn();
      const original = globalThis.fetch;
      globalThis.fetch = calls as unknown as typeof fetch;
      try {
        await expect(pair(secure, "ABCD-EFGH", "Phone", "android")).rejects.toMatchObject({ kind: "NETWORK" });
        await expect(
          me({ ...secure, token: "t", deviceId: "d", deviceName: "p", serverName: "s", serverVersion: "1", homeLabel: "h", pairedAt: "x" } as Pairing)
        ).rejects.toMatchObject({ kind: "NETWORK" });
      } finally {
        globalThis.fetch = original;
      }
      expect(calls).not.toHaveBeenCalled();
    });

    it("sends the code through an injected fetch only after it is given one", async () => {
      const fetchFn = jest.fn(
        async () =>
          new Response(
            JSON.stringify({ device_id: "d", token: "t", scope: "mobile", server: { name: "s", version: "1", home_label: "h" } }),
            { status: 200 }
          )
      );

      const res = await pair(secure, "abcd-efgh", "Phone", "android", { fetchFn: fetchFn as unknown as typeof fetch });

      expect(res.device_id).toBe("d");
      expect(fetchFn).toHaveBeenCalledTimes(1);
    });
  });
});
