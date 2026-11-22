/**
 * Connection State Machine (Spec 30 Section 6.6)
 * Pure state definitions and transitions.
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
  | { type: "TRANSPORT_FAILURE"; kind: "NETWORK" | "TIMEOUT" | "SERVER" }
  | { type: "RETRY_FAIL"; failureCount: number }
  | { type: "UNAUTHORIZED" }
  | { type: "OFFLINE" }
  | { type: "ONLINE" }
  | { type: "USER_RETRY" }
  | { type: "UNPAIR" };

export interface MachineContext {
  state: ConnectionState;
  failureCount: number;
}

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
      const newCount = current.failureCount + 1;
      return {
        state: newCount >= 5 ? "unreachable" : "reconnecting",
        failureCount: newCount,
      };
    }
    case "RETRY_FAIL":
      return {
        state: event.failureCount >= 5 ? "unreachable" : "reconnecting",
        failureCount: event.failureCount,
      };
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
    case "USER_RETRY":
      return {
        ...current,
        state: "checking",
      };
    case "UNPAIR":
      return {
        state: "unpaired",
        failureCount: 0,
      };
    default:
      return current;
  }
}
