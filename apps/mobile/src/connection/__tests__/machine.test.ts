import {
  transition,
  getRetryDelay,
  shouldAutoRetry,
  defaultJitter,
  RETRY_DELAYS_S,
  type MachineContext,
} from "../machine";

describe("Connection State Machine (Spec 30 Section 6.6)", () => {
  describe("Retry Backoff Schedule and Jitter", () => {
    it("matches exact delay sequence with jitter 1.0: 1s, 2s, 4s, 8s, 16s, 30s", () => {
      const fixedJitter = () => 1.0;
      expect(getRetryDelay(1, fixedJitter)).toBe(1000);
      expect(getRetryDelay(2, fixedJitter)).toBe(2000);
      expect(getRetryDelay(3, fixedJitter)).toBe(4000);
      expect(getRetryDelay(4, fixedJitter)).toBe(8000);
      expect(getRetryDelay(5, fixedJitter)).toBe(16000);
      expect(getRetryDelay(6, fixedJitter)).toBe(30000);
      expect(getRetryDelay(7, fixedJitter)).toBe(30000);
      expect(getRetryDelay(100, fixedJitter)).toBe(30000);
    });

    it("clamps failureCount <= 0 to first delay", () => {
      const fixedJitter = () => 1.0;
      expect(getRetryDelay(0, fixedJitter)).toBe(1000);
      expect(getRetryDelay(-1, fixedJitter)).toBe(1000);
    });

    it("applies jitter factor within [0.8, 1.2]", () => {
      for (let i = 0; i < 50; i++) {
        const j = defaultJitter();
        expect(j).toBeGreaterThanOrEqual(0.8);
        expect(j).toBeLessThanOrEqual(1.2);

        // For count = 1 (base 1000ms), delay must be between 800 and 1200ms
        const delay = getRetryDelay(1);
        expect(delay).toBeGreaterThanOrEqual(800);
        expect(delay).toBeLessThanOrEqual(1200);

        // For count = 6 (base 30000ms), delay must be between 24000 and 36000ms
        const delayMax = getRetryDelay(6);
        expect(delayMax).toBeGreaterThanOrEqual(24000);
        expect(delayMax).toBeLessThanOrEqual(36000);
      }
    });

    it("verifies RETRY_DELAYS_S constant matches spec", () => {
      expect(RETRY_DELAYS_S).toEqual([1, 2, 4, 8, 16, 30]);
    });
  });

  describe("State Transitions", () => {
    it("transitions on APP_START depending on pairing presence", () => {
      const initial: MachineContext = { state: "checking", failureCount: 0 };
      expect(transition(initial, { type: "APP_START", hasPairing: true })).toEqual({
        state: "checking",
        failureCount: 0,
      });
      expect(transition(initial, { type: "APP_START", hasPairing: false })).toEqual({
        state: "unpaired",
        failureCount: 0,
      });
    });

    it("transitions to connected and resets failureCount on ME_SUCCESS or COMMAND_SUCCESS", () => {
      const reconnecting: MachineContext = { state: "reconnecting", failureCount: 3 };
      expect(transition(reconnecting, { type: "ME_SUCCESS" })).toEqual({
        state: "connected",
        failureCount: 0,
      });
      expect(transition(reconnecting, { type: "COMMAND_SUCCESS" })).toEqual({
        state: "connected",
        failureCount: 0,
      });
    });

    it("transitions from connected to reconnecting on TRANSPORT_FAILURE (count < 5)", () => {
      let ctx: MachineContext = { state: "connected", failureCount: 0 };

      // Failure 1
      ctx = transition(ctx, { type: "TRANSPORT_FAILURE", kind: "NETWORK" });
      expect(ctx).toEqual({ state: "reconnecting", failureCount: 1 });

      // Failure 2
      ctx = transition(ctx, { type: "TRANSPORT_FAILURE", kind: "TIMEOUT" });
      expect(ctx).toEqual({ state: "reconnecting", failureCount: 2 });

      // Failure 3
      ctx = transition(ctx, { type: "TRANSPORT_FAILURE", kind: "SERVER" });
      expect(ctx).toEqual({ state: "reconnecting", failureCount: 3 });

      // Failure 4
      ctx = transition(ctx, { type: "TRANSPORT_FAILURE", kind: "NETWORK" });
      expect(ctx).toEqual({ state: "reconnecting", failureCount: 4 });

      // Failure 5: transitions to unreachable
      ctx = transition(ctx, { type: "TRANSPORT_FAILURE", kind: "NETWORK" });
      expect(ctx).toEqual({ state: "unreachable", failureCount: 5 });

      // Subsequent failure keeps unreachable
      ctx = transition(ctx, { type: "TRANSPORT_FAILURE", kind: "NETWORK" });
      expect(ctx).toEqual({ state: "unreachable", failureCount: 6 });
    });

    it("moves to unreachable at once on a CERTIFICATE failure and does not retry on its own", () => {
      let ctx: MachineContext = { state: "connected", failureCount: 0 };
      expect(shouldAutoRetry({ state: "reconnecting", failureCount: 1 })).toBe(true);
      expect(shouldAutoRetry({ state: "unreachable", failureCount: 6 })).toBe(true);

      ctx = transition(ctx, { type: "TRANSPORT_FAILURE", kind: "CERTIFICATE" });

      expect(ctx).toEqual({ state: "unreachable", failureCount: 1, certificate: true });
      expect(shouldAutoRetry(ctx)).toBe(false);
    });

    it("tries once on Retry after a CERTIFICATE failure and stays unreachable if it fails again", () => {
      let ctx: MachineContext = { state: "unreachable", failureCount: 1, certificate: true };

      ctx = transition(ctx, { type: "USER_RETRY" });
      expect(ctx).toEqual({ state: "checking", failureCount: 1 });

      ctx = transition(ctx, { type: "RETRY_FAIL", kind: "CERTIFICATE" });
      expect(ctx).toEqual({ state: "unreachable", failureCount: 2, certificate: true });
      expect(shouldAutoRetry(ctx)).toBe(false);
    });

    it("clears the certificate failure when the retry succeeds or fails another way", () => {
      const failed: MachineContext = { state: "checking", failureCount: 1, certificate: true };
      expect(transition(failed, { type: "ME_SUCCESS" })).toEqual({ state: "connected", failureCount: 0 });
      expect(transition(failed, { type: "TRANSPORT_FAILURE", kind: "NETWORK" })).toEqual({
        state: "reconnecting",
        failureCount: 2,
      });
    });

    it("never retries on its own while unpaired, offline or checking", () => {
      for (const state of ["unpaired", "offline", "checking", "connected"] as const) {
        expect(shouldAutoRetry({ state, failureCount: 0 })).toBe(false);
      }
    });

    it("handles RETRY_FAIL with explicit failure count", () => {
      const ctx: MachineContext = { state: "reconnecting", failureCount: 2 };
      expect(transition(ctx, { type: "RETRY_FAIL", failureCount: 3 })).toEqual({
        state: "reconnecting",
        failureCount: 3,
      });
      expect(transition(ctx, { type: "RETRY_FAIL", failureCount: 5 })).toEqual({
        state: "unreachable",
        failureCount: 5,
      });
    });

    it("transitions to unpaired on UNAUTHORIZED and resets failureCount", () => {
      const ctx: MachineContext = { state: "connected", failureCount: 2 };
      expect(transition(ctx, { type: "UNAUTHORIZED" })).toEqual({
        state: "unpaired",
        failureCount: 0,
      });
    });

    it("transitions to offline on OFFLINE", () => {
      const ctx: MachineContext = { state: "connected", failureCount: 0 };
      expect(transition(ctx, { type: "OFFLINE" })).toEqual({
        state: "offline",
        failureCount: 0,
      });
    });

    it("transitions to checking on ONLINE, APP_ACTIVE, and USER_RETRY when paired", () => {
      const offline: MachineContext = { state: "offline", failureCount: 0 };
      expect(transition(offline, { type: "ONLINE" })).toEqual({
        state: "checking",
        failureCount: 0,
      });

      const unreachable: MachineContext = { state: "unreachable", failureCount: 5 };
      expect(transition(unreachable, { type: "USER_RETRY" })).toEqual({
        state: "checking",
        failureCount: 5,
      });

      const reconnecting: MachineContext = { state: "reconnecting", failureCount: 2 };
      expect(transition(reconnecting, { type: "APP_ACTIVE" })).toEqual({
        state: "checking",
        failureCount: 2,
      });
    });

    it("does not leave unpaired state on ONLINE, APP_ACTIVE, or USER_RETRY", () => {
      const unpaired: MachineContext = { state: "unpaired", failureCount: 0 };
      expect(transition(unpaired, { type: "ONLINE" })).toEqual({
        state: "unpaired",
        failureCount: 0,
      });
      expect(transition(unpaired, { type: "APP_ACTIVE" })).toEqual({
        state: "unpaired",
        failureCount: 0,
      });
      expect(transition(unpaired, { type: "USER_RETRY" })).toEqual({
        state: "unpaired",
        failureCount: 0,
      });
    });

    it("preserves state on APP_BACKGROUND", () => {
      const ctx: MachineContext = { state: "reconnecting", failureCount: 2 };
      expect(transition(ctx, { type: "APP_BACKGROUND" })).toEqual(ctx);
    });

    it("transitions to unpaired on UNPAIR", () => {
      const ctx: MachineContext = { state: "connected", failureCount: 0 };
      expect(transition(ctx, { type: "UNPAIR" })).toEqual({
        state: "unpaired",
        failureCount: 0,
      });
    });
  });
});
