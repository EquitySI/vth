import { VIEW_TIMING_MS } from "../viewSchema";

/** The watchdog of a worker plugin (Spec 41 section 8.8; the plan of PLG-47, Answer 1): a loop blocks a worker, so the
 *  host pings it every 5 s (`{"vth":"ping","n"}`) and the prelude answers from the worker's event loop (`pong`, same
 *  `n`). When no pong has come for 10 s the watchdog calls `onSilent` once and stops: the tab then removes the bridge
 *  frame, which ends the worker. The 10 s have a timer of their own, which every pong starts again: a look at the clock
 *  on each ping would come up to 5 s late. A pong counts only when it answers a ping this watchdog sent. */

export const PING_MS = VIEW_TIMING_MS.ping;
export const SILENT_MS = VIEW_TIMING_MS.watchdog;

export interface WatchdogOptions {
  /** Sends one ping to the worker. */
  ping: (message: { vth: "ping"; n: number }) => void;
  /** No pong for `SILENT_MS`: the worker must be ended. */
  onSilent: () => void;
}

export interface Watchdog {
  /** A `pong` arrived from the worker. */
  pong: (n: unknown) => void;
  stop: () => void;
}

export function startWatchdog({ ping, onSilent }: WatchdogOptions): Watchdog {
  let sent = 0;
  let stopped = false;
  const silent = () => {
    stop();
    onSilent();
  };
  let silence = setTimeout(silent, SILENT_MS);
  const timer = setInterval(() => {
    sent += 1;
    ping({ vth: "ping", n: sent });
  }, PING_MS);
  const stop = () => {
    stopped = true;
    clearTimeout(silence);
    clearInterval(timer);
  };
  return {
    pong: (n) => {
      if (stopped || typeof n !== "number" || !Number.isInteger(n) || n < 1 || n > sent) return;
      clearTimeout(silence);
      silence = setTimeout(silent, SILENT_MS);
    },
    stop,
  };
}
