import { VIEW_TIMING_MS } from "../viewSchema";

/** The watchdog of a worker plugin (Spec 41 section 8.8; the plan of PLG-47, Answer 1): a loop blocks a worker, so the
 *  host pings it every 5 s (`{"vth":"ping","n"}`) and the prelude answers from the worker's event loop (`pong`, same
 *  `n`). When no pong has come for 10 s the watchdog calls `onSilent` once and stops: the tab then removes the bridge
 *  frame, which ends the worker. The 10 s have a timer of their own, which every pong starts again: a look at the clock
 *  on each ping would come up to 5 s late. A pong counts only when it answers a ping this watchdog sent.
 *
 *  A browser runs the timers of a hidden tab late: after 5 minutes Chrome sends the pings once a minute, while the 10 s
 *  still end on time, so a healthy worker would be ended for a ping it never got. The watchdog therefore judges only a
 *  ping that was really sent and had its time. When there is none, or when its own timer came late, it sends a ping and
 *  waits 10 s for that answer, once: a worker that hangs is ended all the same, in a hidden tab too. */

export const PING_MS = VIEW_TIMING_MS.ping;
export const SILENT_MS = VIEW_TIMING_MS.watchdog;

/** How much later than asked a timer may run in a tab that is in view (or was hidden just now). */
const LATE_MS = 1500;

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
  /** The pings with no answer yet, oldest first, and when each was sent. */
  let open: { n: number; at: number }[] = [];
  /** The extra ping of a late look was sent since the last pong. */
  let asked = false;
  let armed = 0;
  let silence: ReturnType<typeof setTimeout> | undefined;
  const send = () => {
    sent += 1;
    open.push({ n: sent, at: performance.now() });
    ping({ vth: "ping", n: sent });
  };
  const arm = () => {
    clearTimeout(silence);
    armed = performance.now();
    silence = setTimeout(judge, SILENT_MS);
  };
  const judge = () => {
    const now = performance.now();
    const late = now - armed > SILENT_MS + LATE_MS;
    const oldest = open[0];
    const hadItsTime = oldest !== undefined && now - oldest.at >= PING_MS - LATE_MS;
    if (!asked && (late || !hadItsTime)) {
      asked = true;
      arm();
      send();
      return;
    }
    stop();
    onSilent();
  };
  const timer = setInterval(send, PING_MS);
  const stop = () => {
    stopped = true;
    clearTimeout(silence);
    clearInterval(timer);
  };
  arm();
  return {
    pong: (n) => {
      if (stopped || typeof n !== "number" || !Number.isInteger(n) || n < 1 || n > sent) return;
      open = open.filter((one) => one.n > n);
      asked = false;
      arm();
    },
    stop,
  };
}
