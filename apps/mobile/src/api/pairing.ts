import { RemoteError, TIMEOUT_MESSAGE, UNPAIRED_MESSAGE } from "./errors";
import { detailsOf, formatBaseUrl, networkError, readJson, selectFetch } from "./http";
import { sendRead } from "./reads";
import { normalizeFingerprint } from "./tls";
import type { Pairing } from "../connection/store";

export interface ServerInfo {
  name: string;
  version: string;
  home_label: string;
}

export interface PairResponse {
  device_id: string;
  token: string;
  scope: "mobile";
  server: ServerInfo;
}

export interface MeResponse {
  device_id: string;
  name: string;
  platform: "ios" | "android";
  scope: "mobile";
  created: string;
  last_seen: string;
  server: ServerInfo;
}

export interface Target {
  scheme: "http" | "https";
  host: string;
  port: number;
  fp?: string;
}

export interface PairingOptions {
  timeoutMs?: number;
  fetchFn?: typeof fetch;
  /** The person stopped waiting (`pair` only). */
  signal?: AbortSignal | undefined;
}

export function normalizePairCode(code: string): string {
  return code.replace(/[-\s]/g, "").toUpperCase();
}

export async function pair(
  target: Target,
  code: string,
  deviceName: string,
  platform: "ios" | "android",
  options?: PairingOptions
): Promise<PairResponse> {
  const fetchFn = selectFetch(target.scheme, target.fp, options?.fetchFn);
  const timeoutMs = options?.timeoutMs ?? 10000;
  if (target.scheme === "https") {
    const fp = target.fp ? normalizeFingerprint(target.fp) : null;
    if (fp === null) {
      throw new RemoteError(
        "BAD_RESPONSE",
        "The encrypted pairing target has no valid certificate fingerprint."
      );
    }
  }
  const base = formatBaseUrl(target.scheme, target.host, target.port);
  const normalizedCode = normalizePairCode(code);

  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  const stop = () => controller.abort();
  options?.signal?.addEventListener("abort", stop);
  if (options?.signal?.aborted) {
    stop();
  }

  try {
    const response = await fetchFn(`${base}/api/v1/remote/pair`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
      },
      body: JSON.stringify({
        code: normalizedCode,
        device_name: deviceName.trim(),
        platform,
      }),
      signal: controller.signal,
      redirect: "error",
    });

    if (response.status === 401) {
      // `answer` says why, and `tries_left` how many wrong codes are left (Spec 30 section 3.3).
      const details = await detailsOf(response, controller.signal);
      throw new RemoteError("PAIR_CODE_INVALID", "The code is wrong, used or expired.", 401, details);
    }

    if (response.status === 429) {
      const details = await detailsOf(response, controller.signal);
      const seconds = parseInt(response.headers.get("retry-after") ?? "", 10) || parseInt(details.retry_after ?? "", 10) || 60;
      throw new RemoteError("PAIR_RATE_LIMITED", `Too many wrong codes. Try again in ${seconds} s.`, 429, details, seconds);
    }

    if (response.status === 422) {
      const body = (await readJson(response, controller.signal).catch(() => null)) as { error?: { message?: string } } | null;
      throw new RemoteError("INVALID_REQUEST", body?.error?.message || "Invalid request", 422);
    }

    if (!response.ok) {
      throw new RemoteError("SERVER", `Pairing failed with status ${response.status}`, response.status);
    }

    return (await readJson(response, controller.signal)) as PairResponse;
  } catch (err: any) {
    if (err instanceof RemoteError) {
      throw err;
    }
    if (options?.signal?.aborted) {
      throw new RemoteError("ABORTED", "The pairing was stopped.");
    }
    throw new RemoteError(timedOut ? "TIMEOUT" : "NETWORK", `Cannot reach ${target.host}:${target.port}.`);
  } finally {
    clearTimeout(timer);
    options?.signal?.removeEventListener("abort", stop);
  }
}

export async function me(
  connection: Pairing,
  options?: PairingOptions
): Promise<MeResponse> {
  const fetchFn = selectFetch(connection.scheme, connection.fp, options?.fetchFn);
  const timeoutMs = options?.timeoutMs ?? 10000;
  const base = formatBaseUrl(connection.scheme, connection.host, connection.port);

  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  const ask = async (): Promise<MeResponse> => {
    const response = await fetchFn(`${base}/api/v1/remote/me`, {
      method: "GET",
      headers: {
        authorization: `Bearer ${connection.token}`,
        "content-type": "application/json",
      },
      signal: controller.signal,
      redirect: "error",
    });
    if (response.status === 401) {
      throw new RemoteError("UNAUTHORIZED", UNPAIRED_MESSAGE, 401, await detailsOf(response, controller.signal));
    }
    if (!response.ok) {
      throw new RemoteError("SERVER", `me request failed with status ${response.status}`, response.status);
    }
    return (await readJson(response, controller.signal)) as MeResponse;
  };

  try {
    return await sendRead(ask, controller.signal);
  } catch (err: any) {
    if (err instanceof RemoteError) {
      throw err;
    }
    if (timedOut) {
      throw new RemoteError("TIMEOUT", TIMEOUT_MESSAGE);
    }
    throw networkError(err, "Failed to reach server");
  } finally {
    clearTimeout(timer);
  }
}

export async function unpair(
  connection: Pairing,
  options?: PairingOptions
): Promise<void> {
  const fetchFn = selectFetch(connection.scheme, connection.fp, options?.fetchFn);
  const timeoutMs = options?.timeoutMs ?? 10000;
  const base = formatBaseUrl(connection.scheme, connection.host, connection.port);

  const controller = new AbortController();
  const timer = setTimeout(() => {
    controller.abort();
  }, timeoutMs);

  try {
    await fetchFn(`${base}/api/v1/remote/unpair`, {
      method: "POST",
      headers: {
        authorization: `Bearer ${connection.token}`,
        "content-type": "application/json",
      },
      signal: controller.signal,
      redirect: "error",
    });
  } catch {
    // Unpair network failures are ignored during unpairing flow
  } finally {
    clearTimeout(timer);
  }
}
