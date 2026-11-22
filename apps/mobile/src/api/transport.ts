// Ported from web/src/api/transport.ts

export interface CliError {
  code: string;
  message: string;
  details?: { problems?: string[]; command?: string } & Record<string, unknown>;
}

export interface Envelope<T = unknown> {
  ok: boolean;
  schema: string;
  data?: T;
  error?: CliError;
  warnings?: string[];
}

export type CliEvent = { event: string } & Record<string, any>;

export interface StreamHandle {
  /** Asks the command to stop; the stream then ends with a `cancelled` and an `error` event. */
  cancel(): void;
  /** The final envelope (`result` or `error` event) of the command. */
  done: Promise<Envelope>;
}

export interface Transport {
  run(argv: string[], stdin?: string): Promise<Envelope>;
  stream(argv: string[], onEvent: (e: CliEvent) => void, stdin?: string): StreamHandle;
}

export class TransportError extends Error {
  readonly code: string;
  readonly details?: Record<string, unknown>;

  constructor(code: string, message: string, details?: Record<string, unknown>) {
    super(message);
    this.name = 'TransportError';
    this.code = code;
    this.details = details;
  }
}

export interface HttpTransportOptions {
  baseUrl: string;
  getToken?: () => Promise<string | null> | string | null;
  onUnauthorized?: () => void | Promise<void>;
  timeoutMs?: number;
  fetchFn?: typeof fetch;
}

function asEnvelope(event: CliEvent): Envelope {
  const { event: _name, ...rest } = event;
  return rest as unknown as Envelope;
}

export function createHttpTransport(options: HttpTransportOptions): Transport {
  const {
    baseUrl,
    getToken,
    onUnauthorized,
    timeoutMs = 15000,
    fetchFn = globalThis.fetch,
  } = options;

  const base = baseUrl.replace(/\/+$/, '');

  const getHeaders = async (): Promise<Record<string, string>> => {
    const headers: Record<string, string> = {
      'content-type': 'application/json',
    };
    if (getToken) {
      const token = await getToken();
      if (token) {
        headers.authorization = `Bearer ${token}`;
      }
    }
    return headers;
  };

  return {
    async run(argv: string[], stdin?: string): Promise<Envelope> {
      const controller = new AbortController();
      let timedOut = false;
      const timer = setTimeout(() => {
        timedOut = true;
        controller.abort();
      }, timeoutMs);

      try {
        const headers = await getHeaders();
        const response = await fetchFn(`${base}/api/v1/cli`, {
          method: 'POST',
          headers,
          body: JSON.stringify({ argv, stdin: stdin ?? null }),
          signal: controller.signal,
        });

        clearTimeout(timer);

        if (response.status === 401) {
          if (onUnauthorized) {
            void onUnauthorized();
          }
          throw new TransportError('UNAUTHORIZED', 'Authentication failed or session expired');
        }

        if (response.status === 403) {
          let errData: any = null;
          try {
            errData = await response.json();
          } catch {
            // fallback
          }
          const code = errData?.error?.code || 'FORBIDDEN_COMMAND';
          const msg = errData?.error?.message || `Forbidden command: ${argv.join(' ')}`;
          throw new TransportError(code, msg, errData?.error?.details);
        }

        if (!response.ok) {
          let errData: any = null;
          try {
            errData = await response.json();
          } catch {
            // fallback
          }
          const code = errData?.error?.code || 'GATEWAY_ERROR';
          const msg = errData?.error?.message || `Gateway request failed (${response.status})`;
          throw new TransportError(code, msg, errData?.error?.details);
        }

        return (await response.json()) as Envelope;
      } catch (err: any) {
        clearTimeout(timer);
        if (err instanceof TransportError) {
          throw err;
        }
        if (timedOut || err.name === 'AbortError' || controller.signal.aborted) {
          throw new TransportError('REQUEST_TIMEOUT', `Request timed out after ${timeoutMs}ms`);
        }
        throw new TransportError('NETWORK_ERROR', err.message || 'Network request failed');
      }
    },

    stream(argv: string[], onEvent: (e: CliEvent) => void, stdin?: string): StreamHandle {
      const controller = new AbortController();
      let callId = '';
      let isCancelled = false;

      const done = (async (): Promise<Envelope> => {
        let response: Response;
        try {
          const headers = await getHeaders();
          response = await fetchFn(`${base}/api/v1/cli/stream`, {
            method: 'POST',
            headers,
            body: JSON.stringify({ argv, stdin: stdin ?? null }),
            signal: controller.signal,
          });
        } catch (err: any) {
          if (err.name === 'AbortError' || controller.signal.aborted) {
            throw new TransportError(
              isCancelled ? 'CANCELLED' : 'REQUEST_TIMEOUT',
              isCancelled ? 'Command was cancelled' : `Stream initial connection timed out`,
            );
          }
          throw new TransportError('NETWORK_ERROR', err.message || 'Stream connection failed');
        }

        if (response.status === 401) {
          if (onUnauthorized) {
            void onUnauthorized();
          }
          throw new TransportError('UNAUTHORIZED', 'Authentication failed or session expired');
        }

        if (response.status === 403) {
          let errData: any = null;
          try {
            errData = await response.json();
          } catch {
            // fallback
          }
          const code = errData?.error?.code || 'FORBIDDEN_COMMAND';
          const msg = errData?.error?.message || `Forbidden command: ${argv.join(' ')}`;
          throw new TransportError(code, msg, errData?.error?.details);
        }

        if (!response.ok || !response.body) {
          throw new TransportError('GATEWAY_ERROR', `Stream gateway failed (${response.status})`);
        }

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        let final: Envelope | null = null;

        try {
          for (;;) {
            const { value, done: finished } = await reader.read();
            if (finished) break;
            buffer += decoder.decode(value, { stream: true });
            let cut = buffer.indexOf('\n');
            while (cut >= 0) {
              const line = buffer.slice(0, cut).trim();
              buffer = buffer.slice(cut + 1);
              cut = buffer.indexOf('\n');
              if (!line) continue;
              try {
                const event = JSON.parse(line) as CliEvent;
                if (event.event === 'start' && typeof event.call_id === 'string') {
                  callId = event.call_id;
                }
                if (event.event === 'result' || event.event === 'error') {
                  final = asEnvelope(event);
                }
                onEvent(event);
              } catch {
                // Ignore malformed line
              }
            }
          }
        } catch (err: any) {
          if (isCancelled || controller.signal.aborted) {
            const cancelledEnvelope: Envelope = {
              ok: false,
              schema: 'vt.error.v1',
              error: {
                code: 'CANCELLED',
                message: 'Command execution cancelled',
              },
            };
            return cancelledEnvelope;
          }
          throw new TransportError('NETWORK_ERROR', err.message || 'Error reading stream');
        }

        if (!final) {
          throw new TransportError('STREAM_ENDED', 'The command ended without a result');
        }
        return final;
      })();

      return {
        done,
        cancel() {
          isCancelled = true;
          if (callId) {
            void (async () => {
              try {
                const headers = await getHeaders();
                await fetchFn(`${base}/api/v1/cli/${callId}/cancel`, {
                  method: 'POST',
                  headers,
                  body: '{}',
                });
              } catch {
                // ignore cancel failure
              }
            })();
          }
          controller.abort();
        },
      };
    },
  };
}
