import type { CliEvent, Envelope, Transport } from "../../api/transport";
import { RemoteError } from "../../api/errors";

/** Waits before each re-attach attempt, in seconds (Spec 30 section 11.11); then the turn fails. */
export const REATTACH_DELAYS_S = [1, 2, 4, 8, 15];

export interface ReattachOptions {
  delaysS?: number[];
  sleep?: (ms: number) => Promise<void>;
  /** The highest `seq` seen so far; read before every attempt. */
  lastSeq: () => number;
  /** False once the screen is gone or the user pressed Stop. */
  active?: () => boolean;
  /** Called with the cancel function of the current attempt, so Stop can reach the PC. */
  onAttempt?: (cancel: () => Promise<void>) => void;
}

const defaultSleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

/** Errors after which another attempt may succeed: the connection, not the call, failed. */
export function isRetryable(error: unknown): boolean {
  return (
    error instanceof RemoteError &&
    (error.kind === "NETWORK" ||
      error.kind === "TIMEOUT" ||
      error.kind === "BAD_RESPONSE" ||
      (error.kind === "SERVER" && error.status >= 500))
  );
}

/**
 * Re-attaches to a detached call until it ends, with a bounded number of attempts. Resolves with
 * the final envelope; rejects with the last error (`CALL_NOT_FOUND` stops at once).
 */
export async function reattach(
  transport: Transport,
  callId: string,
  onEvent: (event: CliEvent) => void,
  options: ReattachOptions
): Promise<Envelope> {
  if (!transport.attach) {
    throw new RemoteError("CALL_NOT_FOUND", "this transport cannot re-attach");
  }
  const delays = options.delaysS ?? REATTACH_DELAYS_S;
  const sleep = options.sleep ?? defaultSleep;
  const active = options.active ?? (() => true);
  let lastError: unknown = new RemoteError("NETWORK", "Connection lost");
  for (const delayS of delays) {
    await sleep(delayS * 1000);
    if (!active()) {
      throw new RemoteError("ABORTED", "Re-attach stopped");
    }
    const handle = transport.attach(callId, options.lastSeq(), onEvent);
    options.onAttempt?.(() => handle.cancel());
    try {
      return await handle.done;
    } catch (error) {
      lastError = error;
      if (!isRetryable(error)) {
        throw error;
      }
    }
  }
  throw lastError;
}
