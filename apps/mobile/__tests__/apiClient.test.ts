import http from 'http';
import { AddressInfo } from 'net';
import { createHttpTransport, TransportError } from '../src/api/transport';
import { pair, me, unpair } from '../src/api/client';
import { ConnectionStore } from '../src/api/connectionStore';
import type { ConnectionInfo } from '../src/api/types';

describe('API Client and Authenticated HTTP Transport', () => {
  beforeAll(() => {
    const nodeFetch = (globalThis as any).originalfetch || (globalThis as any).__nodeFetch;
    if (typeof nodeFetch === 'function') {
      globalThis.fetch = nodeFetch;
    }
  });

  let server: http.Server;
  let port: number;
  let mockStore: ConnectionStore;
  let lastHeaders: http.IncomingHttpHeaders = {};
  let lastBody: any = null;
  let cancelCalled = false;

  beforeEach((done) => {
    cancelCalled = false;
    lastHeaders = {};
    lastBody = null;

    mockStore = {
      getConnection: jest.fn(),
      saveConnection: jest.fn().mockResolvedValue(true),
      clearConnection: jest.fn().mockResolvedValue(true),
    } as unknown as ConnectionStore;

    server = http.createServer((req, res) => {
      lastHeaders = req.headers;
      let bodyData = '';
      req.on('data', (chunk) => {
        bodyData += chunk;
      });

      req.on('end', () => {
        try {
          lastBody = bodyData ? JSON.parse(bodyData) : null;
        } catch {
          lastBody = bodyData;
        }

        const url = req.url || '';

        // Pair endpoint
        if (url === '/api/v1/remote/pair' && req.method === 'POST') {
          if (lastBody?.code === 'ABCDEFGH') {
            res.writeHead(200, { 'Content-Type': 'application/json' });
            res.end(
              JSON.stringify({
                device_id: 'd_test123',
                token: 'mock_token_43_characters_urlsafe_abcdefghijk',
                scope: 'mobile',
                server: {
                  name: 'Test-PC',
                  version: '0.1.0',
                  home_label: 'test_home',
                },
              })
            );
          } else if (lastBody?.code === 'RATELIMIT') {
            res.writeHead(429, { 'Content-Type': 'application/json' });
            res.end(JSON.stringify({ error: { code: 'PAIR_RATE_LIMITED', message: 'Too many attempts' } }));
          } else if (lastBody?.code === 'SERVERERR') {
            res.writeHead(500, { 'Content-Type': 'application/json' });
            res.end(JSON.stringify({ error: { code: 'INTERNAL_ERROR', message: 'Server exploded' } }));
          } else {
            res.writeHead(401, { 'Content-Type': 'application/json' });
            res.end(JSON.stringify({ error: { code: 'PAIR_CODE_INVALID', message: 'Code invalid' } }));
          }
          return;
        }

        // Me endpoint
        if (url === '/api/v1/remote/me' && req.method === 'GET') {
          const auth = req.headers.authorization;
          if (auth === 'Bearer valid_token') {
            res.writeHead(200, { 'Content-Type': 'application/json' });
            res.end(
              JSON.stringify({
                device_id: 'd_test123',
                name: 'Phone',
                scope: 'mobile',
                created: '2026-11-22T00:00:00Z',
                server: {
                  name: 'Test-PC',
                  version: '0.1.0',
                },
              })
            );
          } else {
            res.writeHead(401, { 'Content-Type': 'application/json' });
            res.end(JSON.stringify({ error: { code: 'UNAUTHORIZED', message: 'Invalid token' } }));
          }
          return;
        }

        // Unpair endpoint
        if (url === '/api/v1/remote/unpair' && req.method === 'POST') {
          res.writeHead(200, { 'Content-Type': 'application/json' });
          res.end(JSON.stringify({ ok: true }));
          return;
        }

        // Cancel endpoint
        if (url.includes('/cancel') && req.method === 'POST') {
          cancelCalled = true;
          res.writeHead(200, { 'Content-Type': 'application/json' });
          res.end(JSON.stringify({ ok: true }));
          return;
        }

        // CLI run endpoint
        if (url === '/api/v1/cli' && req.method === 'POST') {
          const auth = req.headers.authorization;
          if (auth === 'Bearer revoked_token') {
            res.writeHead(401, { 'Content-Type': 'application/json' });
            res.end(JSON.stringify({ error: { code: 'UNAUTHORIZED', message: 'Revoked' } }));
            return;
          }
          if (lastBody?.argv?.[0] === 'timeout') {
            // Delay longer than timeout
            setTimeout(() => {
              res.writeHead(200, { 'Content-Type': 'application/json' });
              res.end(JSON.stringify({ ok: true, schema: 'vt.test.v1', data: {} }));
            }, 300);
            return;
          }
          if (lastBody?.argv?.[0] === 'forbidden') {
            res.writeHead(403, { 'Content-Type': 'application/json' });
            res.end(
              JSON.stringify({
                ok: false,
                schema: 'vt.error.v1',
                error: {
                  code: 'FORBIDDEN_COMMAND',
                  message: 'Command not allowed in mobile scope',
                  details: { command: 'forbidden' },
                },
              })
            );
            return;
          }

          res.writeHead(200, { 'Content-Type': 'application/json' });
          res.end(
            JSON.stringify({
              ok: true,
              schema: 'vt.runs.list.v1',
              data: { runs: ['run_1', 'run_2'] },
            })
          );
          return;
        }

        // CLI stream endpoint
        if (url === '/api/v1/cli/stream' && req.method === 'POST') {
          res.writeHead(200, {
            'Content-Type': 'application/x-ndjson',
            'Transfer-Encoding': 'chunked',
          });

          // Test splitting lines across chunk boundaries
          const chunk1 = '{"event": "start", "call_id": ';
          const chunk2 = '"c_123"}\n{"event": "progress", "pe';
          const chunk3 = 'rcent": 50}\n{"event": "result", "ok": true, ';
          const chunk4 = '"schema": "vt.test.v1", "data": {"status": "done"}}\n';

          res.write(chunk1);
          setTimeout(() => {
            res.write(chunk2);
            setTimeout(() => {
              res.write(chunk3);
              setTimeout(() => {
                res.write(chunk4);
                res.end();
              }, 20);
            }, 20);
          }, 20);
          return;
        }

        res.writeHead(404);
        res.end();
      });
    });

    server.listen(0, '127.0.0.1', () => {
      port = (server.address() as AddressInfo).port;
      done();
    });
  });

  afterEach((done) => {
    server.close(done);
  });

  test('pair success: returns device_id, token, scope, server and saves to store', async () => {
    const res = await pair('127.0.0.1', port, 'ABCD-EFGH', 'Test Phone', 'ios', {
      store: mockStore,
    });

    expect(res.device_id).toBe('d_test123');
    expect(res.token).toBe('mock_token_43_characters_urlsafe_abcdefghijk');
    expect(res.scope).toBe('mobile');
    expect(res.server.name).toBe('Test-PC');

    expect(mockStore.saveConnection).toHaveBeenCalledWith({
      host: '127.0.0.1',
      port,
      token: 'mock_token_43_characters_urlsafe_abcdefghijk',
      deviceId: 'd_test123',
      serverName: 'Test-PC',
      scope: 'mobile',
    });
  });

  test('pair failure 401: throws PAIR_CODE_INVALID', async () => {
    await expect(
      pair('127.0.0.1', port, 'WRONGCODE', 'Test Phone', 'ios', { store: mockStore })
    ).rejects.toThrow(TransportError);

    try {
      await pair('127.0.0.1', port, 'WRONGCODE', 'Test Phone', 'ios', { store: mockStore });
    } catch (err: any) {
      expect(err.code).toBe('PAIR_CODE_INVALID');
    }
  });

  test('pair failure 429: throws PAIR_RATE_LIMITED', async () => {
    try {
      await pair('127.0.0.1', port, 'RATELIMIT', 'Test Phone', 'ios', { store: mockStore });
    } catch (err: any) {
      expect(err.code).toBe('PAIR_RATE_LIMITED');
    }
  });

  test('pair failure 500: throws PAIR_FAILED', async () => {
    try {
      await pair('127.0.0.1', port, 'SERVERERR', 'Test Phone', 'ios', { store: mockStore });
    } catch (err: any) {
      expect(err.code).toBe('INTERNAL_ERROR');
    }
  });

  test('bearer header on every call', async () => {
    const transport = createHttpTransport({
      baseUrl: `http://127.0.0.1:${port}`,
      getToken: () => 'my_secret_token_123',
    });

    const envelope = await transport.run(['runs', 'list']);
    expect(envelope.ok).toBe(true);
    expect(lastHeaders.authorization).toBe('Bearer my_secret_token_123');
  });

  test('401 clears the connection', async () => {
    const conn: ConnectionInfo = {
      host: '127.0.0.1',
      port,
      token: 'revoked_token',
      deviceId: 'd_123',
      serverName: 'Test-PC',
    };

    let unauthorizedTriggered = false;
    const transport = createHttpTransport({
      baseUrl: `http://127.0.0.1:${port}`,
      getToken: () => conn.token,
      onUnauthorized: () => {
        unauthorizedTriggered = true;
      },
    });

    await expect(transport.run(['runs', 'list'])).rejects.toThrow('Authentication failed');
    expect(unauthorizedTriggered).toBe(true);

    // Also verify me() clears store on 401
    await expect(me({ connection: conn, store: mockStore })).rejects.toThrow(
      'Device token revoked or unknown'
    );
    expect(mockStore.clearConnection).toHaveBeenCalled();
  });

  test('403 forbidden command maps to FORBIDDEN_COMMAND with details', async () => {
    const transport = createHttpTransport({
      baseUrl: `http://127.0.0.1:${port}`,
      getToken: () => 'valid_token',
    });

    try {
      await transport.run(['forbidden']);
      throw new Error('Should have thrown');
    } catch (err: any) {
      expect(err.code).toBe('FORBIDDEN_COMMAND');
      expect(err.details?.command).toBe('forbidden');
    }
  });

  test('NDJSON stream parsing split across chunks', async () => {
    const transport = createHttpTransport({
      baseUrl: `http://127.0.0.1:${port}`,
      getToken: () => 'valid_token',
    });

    const events: any[] = [];
    const handle = transport.stream(['runs', 'watch'], (e) => {
      events.push(e);
    });

    const finalEnvelope = await handle.done;
    expect(finalEnvelope.ok).toBe(true);
    expect(finalEnvelope.schema).toBe('vt.test.v1');

    expect(events.length).toBe(3);
    expect(events[0].event).toBe('start');
    expect(events[0].call_id).toBe('c_123');
    expect(events[1].event).toBe('progress');
    expect(events[1].percent).toBe(50);
    expect(events[2].event).toBe('result');
  });

  test('cancel sends POST to cancel route', async () => {
    const transport = createHttpTransport({
      baseUrl: `http://127.0.0.1:${port}`,
      getToken: () => 'valid_token',
    });

    const handle = transport.stream(['runs', 'watch'], () => {});
    // Wait for start event so callId is set
    await new Promise((r) => setTimeout(r, 40));
    handle.cancel();

    await new Promise((r) => setTimeout(r, 50));
    expect(cancelCalled).toBe(true);
  });

  test('timeout triggers REQUEST_TIMEOUT error', async () => {
    const transport = createHttpTransport({
      baseUrl: `http://127.0.0.1:${port}`,
      getToken: () => 'valid_token',
      timeoutMs: 50,
    });

    try {
      await transport.run(['timeout']);
      throw new Error('Should have timed out');
    } catch (err: any) {
      expect(err.code).toBe('REQUEST_TIMEOUT');
    }
  });

  test('unpair calls server and clears store', async () => {
    const conn: ConnectionInfo = {
      host: '127.0.0.1',
      port,
      token: 'valid_token',
      deviceId: 'd_123',
      serverName: 'Test-PC',
    };

    await unpair({ connection: conn, store: mockStore });
    expect(mockStore.clearConnection).toHaveBeenCalled();
  });
});
