/**
 * Certificate fingerprint helpers for the optional HTTPS pairing mode (Spec 30
 * Section 5.9). The server publishes the SHA-256 of its DER certificate as 64
 * lower-case hex characters; the app keeps that pin in the secure pairing store.
 */

import { CERTIFICATE_MESSAGE, RemoteError, TIMEOUT_MESSAGE } from "./errors";

export const FINGERPRINT_HEX_LENGTH = 64;

const FINGERPRINT_PATTERN = /^[0-9a-f]{64}$/;

/** Accept lower/upper case, spaces and colons; return the canonical pin or null. */
export function normalizeFingerprint(value: string): string | null {
  const cleaned = value.trim().toLowerCase().replace(/[\s:]/g, "");
  return FINGERPRINT_PATTERN.test(cleaned) ? cleaned : null;
}

/** Group a pin in blocks of eight characters so a human can compare it. */
export function formatFingerprint(value: string): string {
  const normalized = normalizeFingerprint(value);
  if (normalized === null) return value;
  return normalized.match(/.{1,8}/g)?.join(" ") ?? normalized;
}

/** Compare two pins after normalization. */
export function fingerprintsMatch(expected: string, actual: string): boolean {
  const left = normalizeFingerprint(expected);
  const right = normalizeFingerprint(actual);
  return left !== null && right !== null && left === right;
}

/** True when a target carries a usable TLS pin. */
export function hasPinnedFingerprint(
  scheme: "http" | "https",
  fp: string | undefined | null
): boolean {
  return scheme === "https" && fp != null && normalizeFingerprint(fp) !== null;
}

/**
 * What the native pinning module (`modules/vt-pinned-http`) offers. A request resolves once the TLS
 * handshake matched the pin and the response head arrived; the body is then read in base64 chunks.
 */
export interface PinnedHttpRequest {
  id: string;
  url: string;
  method: string;
  headers: Record<string, string>;
  body: string | null;
  fingerprint: string;
  timeoutMs: number;
}

export interface PinnedHttpHead {
  status: number;
  statusText: string;
  headers: Record<string, string>;
}

export interface PinnedHttpNative {
  request(request: PinnedHttpRequest): Promise<PinnedHttpHead>;
  /** The next body chunk as base64, or null at the end of the body. */
  readChunk(id: string): Promise<string | null>;
  cancel(id: string): Promise<void>;
}

/** The module of this build, or null in Expo Go, in jest and in a build made without it. */
export function getPinnedHttpNative(): PinnedHttpNative | null {
  let native: PinnedHttpNative | null = null;
  try {
    // Loaded on demand: the Node end-to-end runner imports this file and cannot load `expo`, where
    // `require` does not exist and the module counts as absent.
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    native = require("../../modules/vt-pinned-http").default as PinnedHttpNative | null;
  } catch {
    native = null;
  }
  return native != null && typeof native.request === "function" ? native : null;
}

/** True when this build can check a certificate pin (the badge rule of Spec 30 section 5.9.4 point 7). */
export function isPinningAvailable(native: PinnedHttpNative | null = getPinnedHttpNative()): boolean {
  return native != null;
}

const BASE64_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

export function base64ToBytes(value: string): Uint8Array {
  const clean = value.replace(/=+$/, "");
  const out = new Uint8Array(Math.floor((clean.length * 3) / 4));
  let buffer = 0;
  let bits = 0;
  let index = 0;
  for (let i = 0; i < clean.length; i += 1) {
    const sextet = BASE64_ALPHABET.indexOf(clean[i]);
    if (sextet < 0) throw new Error("invalid base64 from the pinning module");
    buffer = (buffer << 6) | sextet;
    bits += 6;
    if (bits >= 8) {
      bits -= 8;
      out[index] = (buffer >> bits) & 0xff;
      index += 1;
    }
  }
  return out.subarray(0, index);
}

function abortError(): Error {
  const error = new Error("Aborted");
  error.name = "AbortError";
  return error;
}

function mapNativeError(error: unknown): unknown {
  const code = (error as { code?: unknown } | null)?.code;
  if (code === "ERR_CERTIFICATE_MISMATCH") {
    return new RemoteError("CERTIFICATE", CERTIFICATE_MESSAGE);
  }
  if (code === "ERR_ABORTED") {
    return abortError();
  }
  if (code === "ERR_TIMEOUT") {
    return new RemoteError("TIMEOUT", TIMEOUT_MESSAGE);
  }
  return error;
}

function toHeaderRecord(headers: unknown): Record<string, string> {
  const out: Record<string, string> = {};
  if (headers == null) return out;
  const maybe = headers as { forEach?: (cb: (value: string, key: string) => void) => void };
  if (typeof maybe.forEach === "function" && !Array.isArray(headers)) {
    maybe.forEach.call(headers, (value: string, key: string) => {
      out[key.toLowerCase()] = value;
    });
    return out;
  }
  const entries = Array.isArray(headers) ? headers : Object.entries(headers as Record<string, string>);
  for (const [key, value] of entries as [string, string][]) {
    out[String(key).toLowerCase()] = String(value);
  }
  return out;
}

export interface PinnedFetchOptions {
  /** Time to connect and finish the handshake; the caller's abort signal bounds everything else. */
  connectTimeoutMs?: number;
}

let requestCounter = 0;

/**
 * A `fetch` for one pinned PC. It accepts only the server whose leaf certificate hashes to `fingerprint`,
 * never follows a redirect (a 3xx comes back as the answer) and streams the body.
 */
export function createPinnedFetch(
  native: PinnedHttpNative,
  fingerprint: string,
  options: PinnedFetchOptions = {}
): typeof fetch {
  const pin = normalizeFingerprint(fingerprint);
  if (pin === null) {
    throw new RemoteError("BAD_RESPONSE", "The encrypted pairing target has no valid certificate fingerprint.");
  }

  const pinnedFetch = async (input: unknown, init?: RequestInit): Promise<Response> => {
    const url = typeof input === "string" ? input : String((input as { url?: string }).url ?? input);
    if (!url.startsWith("https://")) {
      throw new RemoteError("NETWORK", "A pinned request needs an https address.");
    }
    const body = init?.body;
    if (body != null && typeof body !== "string") {
      throw new TypeError("A pinned request sends a JSON string body.");
    }
    const signal = init?.signal ?? undefined;
    if (signal?.aborted) throw abortError();

    requestCounter += 1;
    const id = `pinned-${requestCounter}`;
    let aborted = false;
    const onAbort = () => {
      aborted = true;
      void native.cancel(id).catch(() => undefined);
    };
    signal?.addEventListener("abort", onAbort);

    const abortedFirst = new Promise<never>((_resolve, reject) => {
      signal?.addEventListener("abort", () => reject(abortError()), { once: true });
    });
    let head: PinnedHttpHead;
    try {
      // The caller's abort wins at once, without waiting for the module to confirm the cancel.
      head = await Promise.race([
        native.request({
          id,
          url,
          method: (init?.method ?? "GET").toUpperCase(),
          headers: toHeaderRecord(init?.headers),
          body: body ?? null,
          fingerprint: pin,
          timeoutMs: options.connectTimeoutMs ?? 10000,
        }),
        abortedFirst,
      ]);
    } catch (error) {
      signal?.removeEventListener("abort", onAbort);
      throw aborted ? abortError() : mapNativeError(error);
    }

    let done = false;
    const finish = () => {
      done = true;
      signal?.removeEventListener("abort", onAbort);
    };
    const readChunk = async (): Promise<Uint8Array | null> => {
      if (done) return null;
      if (aborted) {
        finish();
        throw abortError();
      }
      try {
        const chunk = await native.readChunk(id);
        if (chunk === null) {
          finish();
          return null;
        }
        return base64ToBytes(chunk);
      } catch (error) {
        finish();
        throw aborted ? abortError() : mapNativeError(error);
      }
    };
    const readAll = async (): Promise<string> => {
      const decoder = new TextDecoder();
      let text = "";
      for (;;) {
        const chunk = await readChunk();
        if (chunk === null) break;
        text += decoder.decode(chunk, { stream: true });
      }
      return text + decoder.decode();
    };

    let stream: ReadableStream<Uint8Array> | undefined;
    const headers = new Map(Object.entries(head.headers).map(([k, v]) => [k.toLowerCase(), v]));
    const response = {
      ok: head.status >= 200 && head.status < 300,
      status: head.status,
      statusText: head.statusText,
      url,
      redirected: false,
      headers: {
        get: (name: string) => headers.get(name.toLowerCase()) ?? null,
        has: (name: string) => headers.has(name.toLowerCase()),
        forEach: (cb: (value: string, key: string) => void) => headers.forEach((v, k) => cb(v, k)),
      },
      get body(): ReadableStream<Uint8Array> {
        // One stream per response: a second read of `body` must not start a second reader.
        stream ??= new ReadableStream<Uint8Array>({
          async pull(controller) {
            try {
              const chunk = await readChunk();
              if (chunk === null) controller.close();
              else controller.enqueue(chunk);
            } catch (error) {
              controller.error(error);
            }
          },
          cancel() {
            finish();
            return native.cancel(id).catch(() => undefined);
          },
        });
        return stream;
      },
      json: async () => JSON.parse(await readAll()),
      text: readAll,
    };
    return response as unknown as Response;
  };

  return pinnedFetch as unknown as typeof fetch;
}
