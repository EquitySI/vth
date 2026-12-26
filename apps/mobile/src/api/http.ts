import { fetch as expoFetch } from "expo/fetch";
import type { CliEvent, Envelope, RunOptions, StreamHandle, Transport } from "./transport";
import { RemoteError } from "./errors";
import { parseNdjsonStream } from "./ndjson";
import { isDroppedConnection, onlyReads, sendRead } from "./reads";
import { createPinnedFetch, getPinnedHttpNative, normalizeFingerprint } from "./tls";

export interface HttpTransportOptions {
  baseUrl: string;
  getToken?: () => Promise<string | null> | string | null;
  /** The PC refused the token (401); the error has its details, such as `revoked_at`. */
  onUnauthorized?: (error: RemoteError) => void | Promise<void>;
  onCommandSuccess?: () => void;
  onTransportFailure?: (err: RemoteError, argv?: string[]) => void;
  timeoutMs?: number;
  /** Sends every request when given (tests); by default `http` uses `expo/fetch` and `https` the pinning module. */
  fetchFn?: typeof fetch;
  /** The pinned PC's certificate fingerprint; an `https` target needs it. */
  fp?: string;
  /** Sends `https` targets (default: the native pinning module, pinned to `fp`); jest passes a fake module's fetch. */
  pinnedFetchFn?: typeof fetch;
}

/**
 * Every connection closes after its answer. The PC closes an idle one after a few seconds, and a request sent on it just
 * then is lost; the app may hold several of those, so a second try can be lost too. Android's HTTP client also sends
 * such a request again by itself, a Halt too.
 */
const plainFetch = ((url: string, init: RequestInit) =>
  expoFetch(url, { ...init, headers: { ...init.headers, connection: "close" } } as never)) as unknown as typeof fetch;

/**
 * The body of an answer. The wait ends with `signal`: on Android a body that broke off neither arrives nor fails, and a
 * Halt would wait for it forever.
 */
export async function readJson(response: Response, signal: AbortSignal): Promise<unknown> {
  let stop: () => void = () => undefined;
  const stopped = new Promise<never>((_resolve, reject) => {
    stop = () => reject(new Error("Aborted"));
    signal.addEventListener("abort", stop);
  });
  if (signal.aborted) {
    stop();
  }
  try {
    return await Promise.race([response.json(), stopped]);
  } catch (error) {
    if ((error as Error | null)?.name === "SyntaxError") {
      throw new RemoteError("BAD_RESPONSE", "Invalid JSON response from server", response.status);
    }
    throw error;
  } finally {
    signal.removeEventListener("abort", stop);
  }
}

/**
 * The fetch for one target. A `fetchFn` passed in wins (tests and the Node end-to-end runner use it, with
 * their own certificate check). Otherwise `https` goes only through the pinning module, so the platform
 * trust store never decides about a PC's certificate, and `http` goes through `expo/fetch`. An `https`
 * target the build cannot pin fails before any request is made.
 */
export function selectFetch(
  scheme: "http" | "https",
  fp: string | undefined,
  fetchFn?: typeof fetch,
  pinnedFetchFn?: typeof fetch
): typeof fetch {
  if (scheme === "https" && pinnedFetchFn) return pinnedFetchFn;
  if (fetchFn) return fetchFn;
  if (scheme === "http") return plainFetch;
  const native = getPinnedHttpNative();
  if (native && fp && normalizeFingerprint(fp) !== null) {
    return createPinnedFetch(native, fp);
  }
  const refuse = async (): Promise<Response> => {
    throw new RemoteError(
      "NETWORK",
      native
        ? "The encrypted pairing target has no valid certificate fingerprint."
        : "This build cannot check the PC's certificate. Install the development build of the app."
    );
  };
  return refuse as unknown as typeof fetch;
}

export function formatBaseUrl(
  scheme: "http" | "https",
  host: string,
  port: number
): string {
  const formattedHost =
    host.includes(":") && !host.startsWith("[") ? `[${host}]` : host;
  return `${scheme}://${formattedHost}:${port}`;
}

/** The platform's own words for a dropped connection name a Java class or the address: a person gets a sentence. */
export const networkError = (error: Error, fallback: string) =>
  new RemoteError("NETWORK", isDroppedConnection(error) ? "The connection to the PC was lost." : error.message || fallback);

/** The details of a refusal, `error.details` of its body; none when it has no body that can be read. */
export async function detailsOf(response: Response, signal: AbortSignal): Promise<Record<string, string>> {
  const body = (await readJson(response, signal).catch(() => null)) as { error?: { details?: Record<string, string> } } | null;
  return body?.error?.details ?? {};
}

async function mapErrorResponse(
  response: Response,
  signal: AbortSignal,
  onUnauthorized?: HttpTransportOptions["onUnauthorized"]
): Promise<RemoteError> {
  const status = response.status;
  let body: any = null;
  try {
    body = await readJson(response, signal);
  } catch {
    // Non-JSON or empty response body
  }

  const errObj = body?.error;
  const msg =
    errObj?.message ||
    (status === 422
      ? "Invalid request"
      : status === 401
      ? "Unauthorized"
      : status === 403
      ? "Forbidden command"
      : `Server returned status ${status}`);

  const details = (errObj?.details as Record<string, string>) || {};
  const retryHeader = response.headers.get("retry-after");
  const retryAfterS = retryHeader
    ? parseInt(retryHeader, 10) || 0
    : parseInt(details.retry_after || "0", 10) || 0;

  if (status === 401) {
    const refused = new RemoteError("UNAUTHORIZED", msg, status, details, retryAfterS);
    void onUnauthorized?.(refused);
    return refused;
  }

  if (status === 403) {
    return new RemoteError("FORBIDDEN_COMMAND", msg, status, details, retryAfterS);
  }

  if (status === 422) {
    return new RemoteError("INVALID_REQUEST", msg, status, details, retryAfterS);
  }

  if (status === 429) {
    const kind = errObj?.kind === "TOO_MANY_CALLS" ? "TOO_MANY_CALLS" : "PAIR_RATE_LIMITED";
    return new RemoteError(kind, msg, status, details, retryAfterS);
  }

  if (status === 404) {
    const kind = errObj?.kind === "CALL_NOT_FOUND" ? "CALL_NOT_FOUND" : "NOT_FOUND";
    return new RemoteError(kind, msg, status, details, retryAfterS);
  }

  if (errObj?.kind) {
    const validKinds = [
      "UNAUTHORIZED",
      "FORBIDDEN_COMMAND",
      "PAIR_CODE_INVALID",
      "PAIR_RATE_LIMITED",
      "TOO_MANY_CALLS",
      "NOT_FOUND",
      "CALL_NOT_FOUND",
      "INVALID_REQUEST",
      "SERVER",
      "BAD_RESPONSE",
      "TIMEOUT",
      "NETWORK",
      "ABORTED",
    ];
    if (validKinds.includes(errObj.kind)) {
      return new RemoteError(errObj.kind, msg, status, details, retryAfterS);
    }
  }

  return new RemoteError("SERVER", msg, status, details, retryAfterS);
}

/** A `chat send` argv: the one command the PC lets run detached (Spec 30 section 11.2). */
export function isChatSend(argv: string[]): boolean {
  return argv[0] === "chat" && argv[1] === "send";
}

/** The body of a call. A field that was not given is not in it: the PC refuses even an empty `stdin` where none belongs. */
function callBody(argv: string[], options?: RunOptions): Record<string, unknown> {
  return {
    argv,
    ...(options?.stdin === undefined ? {} : { stdin: options.stdin }),
    ...(options?.requestId === undefined ? {} : { request_id: options.requestId }),
  };
}

export function createHttpTransport(options: HttpTransportOptions): Transport {
  const { baseUrl, getToken, onUnauthorized } = options;
  const base = baseUrl.replace(/\/+$/, "");
  const fetchFn = selectFetch(
    base.startsWith("https://") ? "https" : "http",
    options.fp,
    options.fetchFn,
    options.pinnedFetchFn
  );

  const getHeaders = async (): Promise<Record<string, string>> => {
    const headers: Record<string, string> = {
      "content-type": "application/json",
    };
    if (getToken) {
      const token = await getToken();
      if (token) {
        headers.authorization = `Bearer ${token}`;
      }
    }
    return headers;
  };

  const transport: Transport = {
    async run(argv: string[], runOpts?: RunOptions): Promise<Envelope> {
      const isLongRun =
        (argv[0] === "runs" && argv[1] === "compare") ||
        (argv[0] === "data" && argv[1] === "stats");
      const timeoutMs = runOpts?.timeoutMs ?? options.timeoutMs ?? (isLongRun ? 30000 : 15000);

      const controller = new AbortController();
      let timedOut = false;
      const timer = setTimeout(() => {
        timedOut = true;
        controller.abort();
      }, timeoutMs);

      const externalSignal = runOpts?.signal;
      const abortHandler = () => {
        controller.abort();
      };
      if (externalSignal) {
        if (externalSignal.aborted) {
          clearTimeout(timer);
          throw new RemoteError("ABORTED", "Request aborted by caller");
        }
        externalSignal.addEventListener("abort", abortHandler);
      }

      try {
        const headers = await getHeaders();
        const send = async (): Promise<Envelope> => {
          const response = await fetchFn(`${base}/api/v1/cli`, {
            method: "POST",
            headers,
            body: JSON.stringify(callBody(argv, runOpts)),
            signal: controller.signal,
            redirect: "error",
          });
          if (!response.ok) {
            throw await mapErrorResponse(response, controller.signal, onUnauthorized);
          }
          return (await readJson(response, controller.signal)) as Envelope;
        };
        const env = await (onlyReads(argv) ? sendRead(send, controller.signal) : send());
        options.onCommandSuccess?.();
        return env;
      } catch (err: any) {
        let remoteErr: RemoteError;
        if (err instanceof RemoteError) {
          remoteErr = err;
        } else if (timedOut) {
          remoteErr = new RemoteError("TIMEOUT", `Request timed out after ${timeoutMs}ms`);
        } else if (externalSignal?.aborted || err.name === "AbortError") {
          remoteErr = new RemoteError("ABORTED", "Request aborted");
        } else {
          remoteErr = networkError(err, "Network request failed");
        }
        if (
          remoteErr.kind === "NETWORK" ||
          remoteErr.kind === "TIMEOUT" ||
          remoteErr.kind === "CERTIFICATE" ||
          (remoteErr.kind === "SERVER" && (remoteErr.status ?? 500) >= 500)
        ) {
          options.onTransportFailure?.(remoteErr, argv);
        }
        throw remoteErr;
      } finally {
        clearTimeout(timer);
        if (externalSignal) {
          externalSignal.removeEventListener("abort", abortHandler);
        }
      }
    },

    stream(
      argv: string[],
      onEvent: (event: CliEvent) => void,
      runOpts?: RunOptions
    ): StreamHandle {
      const body = callBody(argv, runOpts);
      return openStream(isChatSend(argv) ? { ...body, detach: true } : body, argv, null, onEvent, runOpts);
    },

    attach(
      callId: string,
      after: number,
      onEvent: (event: CliEvent) => void,
      runOpts?: RunOptions
    ): StreamHandle {
      return openStream({ attach: callId, after }, undefined, callId, onEvent, runOpts);
    },
  };

  function openStream(
    requestBody: Record<string, unknown>,
    argv: string[] | undefined,
    attachedCallId: string | null,
    onEvent: (event: CliEvent) => void,
    runOpts?: RunOptions
  ): StreamHandle {
      const initialTimeoutMs = runOpts?.timeoutMs ?? options.timeoutMs ?? 15000;
      const controller = new AbortController();
      let firstEventReceived = false;
      let timedOut = false;

      let timer: ReturnType<typeof setTimeout> | null = setTimeout(() => {
        if (!firstEventReceived) {
          timedOut = true;
          controller.abort();
        }
      }, initialTimeoutMs);

      const externalSignal = runOpts?.signal;
      const abortHandler = () => {
        controller.abort();
      };
      if (externalSignal) {
        if (externalSignal.aborted) {
          if (timer) clearTimeout(timer);
          throw new RemoteError("ABORTED", "Stream aborted by caller");
        }
        externalSignal.addEventListener("abort", abortHandler);
      }

      let resolveCallId!: (id: string | null) => void;
      const callIdPromise = new Promise<string | null>((resolve) => {
        resolveCallId = resolve;
      });

      let knownCallId: string | null = attachedCallId;
      if (attachedCallId) {
        resolveCallId(attachedCallId);
      }
      let isCancelled = false;

      const handleEvent = (event: CliEvent) => {
        if (!firstEventReceived) {
          firstEventReceived = true;
          if (timer) {
            clearTimeout(timer);
            timer = null;
          }
        }
        onEvent(event);
      };

      const handleCallId = (callId: string) => {
        knownCallId = callId;
        resolveCallId(callId);
      };

      const donePromise = (async (): Promise<Envelope> => {
        try {
          const headers = await getHeaders();
          const response = await fetchFn(`${base}/api/v1/cli/stream`, {
            method: "POST",
            headers,
            body: JSON.stringify(requestBody),
            signal: controller.signal,
            redirect: "error",
          });

          if (!response.ok) {
            resolveCallId(null);
            throw await mapErrorResponse(response, controller.signal, onUnauthorized);
          }

          if (!response.body) {
            resolveCallId(null);
            throw new RemoteError("BAD_RESPONSE", "Response body is missing from stream", response.status);
          }

          const env = await parseNdjsonStream(
            response.body as unknown as ReadableStream<Uint8Array>,
            handleEvent,
            handleCallId
          );
          options.onCommandSuccess?.();
          return env;
        } catch (err: any) {
          resolveCallId(null);
          let remoteErr: RemoteError;
          if (err instanceof RemoteError) {
            remoteErr = err;
          } else if (timedOut) {
            remoteErr = new RemoteError(
              "TIMEOUT",
              `Stream timed out waiting for initial event (${initialTimeoutMs}ms)`
            );
          } else if (isCancelled || externalSignal?.aborted || err.name === "AbortError") {
            remoteErr = new RemoteError("ABORTED", "Stream aborted");
          } else {
            remoteErr = networkError(err, "Stream network connection failed");
          }
          if (
            remoteErr.kind === "NETWORK" ||
            remoteErr.kind === "TIMEOUT" ||
            remoteErr.kind === "CERTIFICATE" ||
            (remoteErr.kind === "SERVER" && (remoteErr.status ?? 500) >= 500)
          ) {
            options.onTransportFailure?.(remoteErr, argv);
          }
          throw remoteErr;
        } finally {
          if (timer) {
            clearTimeout(timer);
            timer = null;
          }
          if (externalSignal) {
            externalSignal.removeEventListener("abort", abortHandler);
          }
        }
      })();

      return {
        callId: callIdPromise,
        async cancel(): Promise<void> {
          isCancelled = true;
          if (knownCallId) {
            try {
              const headers = await getHeaders();
              await fetchFn(`${base}/api/v1/cli/${knownCallId}/cancel`, {
                method: "POST",
                headers,
                body: "{}",
                redirect: "error",
              });
            } catch {
              // Ignore failure on server cancel call; abort client connection
            }
          }
          controller.abort();
        },
        done: donePromise,
      };
  }

  return transport;
}
