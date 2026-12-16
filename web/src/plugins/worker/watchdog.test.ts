import { afterEach, describe, expect, it, vi } from "vitest";
import { PING_MS, SILENT_MS, startWatchdog } from "./watchdog";

afterEach(() => vi.useRealTimers());

function watch() {
  vi.useFakeTimers();
  const pings: number[] = [];
  const silent = vi.fn();
  const dog = startWatchdog({ ping: (message) => pings.push(message.n), onSilent: silent, now: () => Date.now() });
  return { dog, pings, silent };
}

describe("the watchdog of a worker plugin", () => {
  it("pings every 5 s and ends a worker that has not answered for 10 s, once", () => {
    expect([PING_MS, SILENT_MS]).toEqual([5000, 10_000]);
    const { pings, silent } = watch();
    vi.advanceTimersByTime(4999);
    expect(pings).toEqual([]);
    vi.advanceTimersByTime(1);
    expect(pings).toEqual([1]);
    vi.advanceTimersByTime(4999);
    expect(silent).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(silent).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(60_000);
    expect(silent).toHaveBeenCalledTimes(1);
    expect(pings).toEqual([1]);
  });

  it("keeps a worker that answers each ping", () => {
    const { dog, pings, silent } = watch();
    for (let round = 0; round < 10; round += 1) {
      vi.advanceTimersByTime(PING_MS);
      dog.pong(pings.at(-1));
    }
    expect(silent).not.toHaveBeenCalled();
    expect(pings).toHaveLength(10);
  });

  it("counts only a pong of a ping it sent", () => {
    const { dog, silent } = watch();
    vi.advanceTimersByTime(PING_MS);
    for (const forged of [2, 0, -1, 1.5, "1", null, undefined, Number.NaN]) dog.pong(forged);
    vi.advanceTimersByTime(PING_MS);
    expect(silent).toHaveBeenCalledTimes(1);
  });

  it("does nothing once stopped", () => {
    const { dog, pings, silent } = watch();
    dog.stop();
    vi.advanceTimersByTime(60_000);
    expect(pings).toEqual([]);
    expect(silent).not.toHaveBeenCalled();
  });
});
