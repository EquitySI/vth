import { afterEach, describe, expect, it, vi } from "vitest";
import { PING_MS, SILENT_MS, startWatchdog } from "./watchdog";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

function watch() {
  vi.useFakeTimers();
  const pings: number[] = [];
  const silent = vi.fn();
  const dog = startWatchdog({ ping: (message) => pings.push(message.n), onSilent: silent });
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
    vi.advanceTimersByTime(PING_MS + 5);
    for (const forged of [2, 0, -1, 1.5, "1", null, undefined, Number.NaN]) dog.pong(forged);
    vi.advanceTimersByTime(PING_MS - 5);
    expect(silent).toHaveBeenCalledTimes(1);
  });

  it("ends a worker 10 s after its last answer, also when that answer was late", () => {
    const { dog, pings, silent } = watch();
    vi.advanceTimersByTime(PING_MS + 5);
    dog.pong(pings.at(-1));
    vi.advanceTimersByTime(SILENT_MS - 1);
    expect(silent).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(silent).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(60_000);
    expect(silent).toHaveBeenCalledTimes(1);
  });

  it("does not depend on the clock of the computer", () => {
    const { silent } = watch();
    vi.setSystemTime(Date.now() - 3_600_000);
    vi.advanceTimersByTime(SILENT_MS);
    expect(silent).toHaveBeenCalledTimes(1);
  });

  it("stops before the end: neither timer is left", () => {
    const { dog, pings, silent } = watch();
    vi.advanceTimersByTime(PING_MS);
    dog.stop();
    expect(vi.getTimerCount()).toBe(0);
    dog.pong(pings.at(-1));
    expect(vi.getTimerCount()).toBe(0);
    vi.advanceTimersByTime(60_000);
    expect(silent).not.toHaveBeenCalled();
  });

  it("does nothing once stopped", () => {
    const { dog, pings, silent } = watch();
    dog.stop();
    vi.advanceTimersByTime(60_000);
    expect(pings).toEqual([]);
    expect(silent).not.toHaveBeenCalled();
  });
});

/** The watchdog in a tab that can be hidden for more than 5 minutes: Chrome then runs a repeating timer once a minute and
 *  a timer set while a message is handled on time. The worker answers at once unless it hangs. */
function watchTab() {
  vi.useFakeTimers();
  const tab = { hidden: false, hung: false };
  const every = globalThis.setInterval;
  vi.stubGlobal("setInterval", (run: () => void, ms: number) => {
    let last = performance.now();
    return every(() => {
      if (tab.hidden && performance.now() - last < 60_000) return;
      last = performance.now();
      run();
    }, ms);
  });
  const silent = vi.fn();
  const sent: number[] = [];
  const dog = startWatchdog({
    ping: ({ n }) => {
      sent.push(performance.now());
      if (!tab.hung) setTimeout(() => dog.pong(n), 1);
    },
    onSilent: silent,
  });
  return { tab, silent, sent };
}

describe("the watchdog in a hidden tab, whose timers run late", () => {
  it("keeps a worker that answers, for as long as the tab is hidden and after", () => {
    const { tab, silent, sent } = watchTab();
    vi.advanceTimersByTime(20_000);
    tab.hidden = true;
    vi.advanceTimersByTime(30 * 60_000);
    tab.hidden = false;
    vi.advanceTimersByTime(5 * 60_000);
    expect(silent).not.toHaveBeenCalled();
    // In view again it pings every 5 s, as before.
    const last = sent.slice(-3);
    expect(last.map((at, index) => (index === 0 ? 0 : at - (last[index - 1] ?? 0)))).toEqual([0, PING_MS, PING_MS]);
  });

  it("ends a worker that hangs while the tab is hidden, 10 s after a ping it was really sent", () => {
    const { tab, silent, sent } = watchTab();
    tab.hidden = true;
    vi.advanceTimersByTime(10 * 60_000);
    tab.hung = true;
    const before = sent.length;
    vi.advanceTimersByTime(SILENT_MS * 2 + 1);
    expect(sent.length).toBeGreaterThan(before);
    expect(silent).toHaveBeenCalledTimes(1);
  });

  it("ends a worker that hangs once the tab is in view again, 10 s after its last answer", () => {
    const { tab, silent } = watchTab();
    tab.hidden = true;
    vi.advanceTimersByTime(10 * 60_000);
    tab.hidden = false;
    vi.advanceTimersByTime(60_000 + 1);
    tab.hung = true;
    vi.advanceTimersByTime(SILENT_MS);
    expect(silent).toHaveBeenCalledTimes(1);
  });

  it("asks once more after the whole tab was frozen, then ends a worker 10 s after its last answer", () => {
    for (const hung of [false, true]) {
      const { dog, pings, silent } = watch();
      vi.advanceTimersByTime(PING_MS);
      // The tab was frozen before the answer arrived: its timer runs an hour late.
      const clock = performance.now.bind(performance);
      const spy = vi.spyOn(performance, "now").mockImplementation(() => clock() + 3_600_000);
      vi.advanceTimersByTime(PING_MS);
      expect(silent).not.toHaveBeenCalled();
      if (!hung) {
        dog.pong(pings.at(-1));
        vi.advanceTimersByTime(PING_MS);
        dog.pong(pings.at(-1));
      }
      vi.advanceTimersByTime(SILENT_MS - 1);
      expect(silent).not.toHaveBeenCalled();
      vi.advanceTimersByTime(1);
      // Neither answers from here on, so each is ended 10 s after what it answered, or was asked, last.
      expect(silent).toHaveBeenCalledTimes(1);
      dog.stop();
      spy.mockRestore();
      vi.useRealTimers();
    }
  });
});
