/**
 * Connection State Machine (Spec 30 Section 6.6)
 * Pure state definitions, transitions, and backoff delay calculation.
 */

export type ConnectionState =
  | "unpaired"
  | "checking"
  | "connected"
  | "reconnecting"
  | "unreachable"
  | "offline"
  | "unauthorized";

export type ConnectionEvent =
  | { type: "APP_START"; hasPairing: boolean }
  | { type: "ME_SUCCESS" }
  | { type: "COMMAND_SUCCESS" }
  | { type: "TRANSPORT_FAILURE"; kind?: "NETWORK" | "TIMEOUT" | "SERVER" | "CERTIFICATE" }
  | { type: "RETRY_FAIL"; failureCount?: number; kind?: "CERTIFICATE" }
  | { type: "UNAUTHORIZED" }
  | { type: "OFFLINE" }
  | { type: "ONLINE" }
  | { type: "APP_ACTIVE" }
  | { type: "APP_BACKGROUND" }
  | { type: "USER_RETRY" }
  | { type: "UNPAIR" };

export interface MachineContext {
  state: ConnectionState;
  failureCount: number;
  /**
   * Set when the last failure was a certificate that is not the pinned one (Spec 30 section 5.9.4
   * point 5). Waiting does not help, so the connection is `unreachable` at once and nothing retries
   * on its own; the Retry button tries once.
   */
  certificate?: true;
}

/** True when a timer may retry on its own: not after a certificate mismatch, not while unpaired. */
export function shouldAutoRetry(context: MachineContext): boolean {
  return (
    !context.certificate &&
    (context.state === "reconnecting" || context.state === "unreachable")
  );
}

/**
 * Base retry delays in seconds: 1, 2, 4, 8, 16, 30 s (Spec 6.6).
 * After 5 retries fail, retries continue every 30 s.
 */
export const RETRY_DELAYS_S = [1, 2, 4, 8, 16, 30] as const;

/**
 * Default jitter factor generator in [0.8, 1.2].
 */
export function defaultJitter(): number {
  return 0.8 + Math.random() * 0.4;
}

/**
 * Computes retry delay in milliseconds for a given failure count (1-based),
 * with injected jitter factor.
 * Count 1 -> 1 s * jitter
 * Count 2 -> 2 s * jitter
 * Count 3 -> 4 s * jitter
 * Count 4 -> 8 s * jitter
 * Count 5 -> 16 s * jitter
 * Count 6+ -> 30 s * jitter
 */
export function getRetryDelay(
  failureCount: number,
  jitterFn: () => number = defaultJitter
): number {
  const index = Math.min(Math.max(failureCount - 1, 0), RETRY_DELAYS_S.length - 1);
  const baseSeconds = RETRY_DELAYS_S[index];
  const jitter = jitterFn();
  return Math.round(baseSeconds * 1000 * jitter);
}

/**
 * Pure state machine transition function.
 */
export function transition(
  current: MachineContext,
  event: ConnectionEvent
): MachineContext {
  switch (event.type) {
    case "APP_START":
      return {
        state: event.hasPairing ? "checking" : "unpaired",
        failureCount: 0,
      };

    case "ME_SUCCESS":
    case "COMMAND_SUCCESS":
      return {
        state: "connected",
        failureCount: 0,
      };

    case "TRANSPORT_FAILURE": {
      if (event.kind === "CERTIFICATE") {
        return {
          state: "unreachable",
          failureCount: current.failureCount + 1,
          certificate: true,
        };
      }
      const newCount = current.failureCount + 1;
      return {
        state: newCount >= 5 ? "unreachable" : "reconnecting",
        failureCount: newCount,
      };
    }

    case "RETRY_FAIL": {
      if (event.kind === "CERTIFICATE") {
        return {
          state: "unreachable",
          failureCount:
            typeof event.failureCount === "number"
              ? event.failureCount
              : current.failureCount + 1,
          certificate: true,
        };
      }
      const newCount =
        typeof event.failureCount === "number"
          ? event.failureCount
          : current.failureCount + 1;
      return {
        state: newCount >= 5 ? "unreachable" : "reconnecting",
        failureCount: newCount,
      };
    }

    case "UNAUTHORIZED":
      return {
        state: "unpaired",
        failureCount: 0,
      };

    case "OFFLINE":
      return {
        ...current,
        state: "offline",
      };

    case "ONLINE":
    case "APP_ACTIVE":
    case "USER_RETRY":
      if (current.state === "unpaired") {
        return current;
      }
      // One attempt: a failure sets `certificate` again, a success clears it.
      return {
        state: "checking",
        failureCount: current.failureCount,
      };

    case "APP_BACKGROUND":
      return current;

    case "UNPAIR":
      return {
        state: "unpaired",
        failureCount: 0,
      };

    default:
      return current;
  }
}
