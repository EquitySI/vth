import {
  isPaperStale,
  getIntervalSeconds,
  INTERVAL_SECONDS,
  DEFAULT_BAR_LENGTH_SECONDS,
} from "../stale";

describe("stale detection (Spec 30 Section 6.10.8)", () => {
  it("resolves interval lengths correctly", () => {
    expect(INTERVAL_SECONDS["1m"]).toBe(60);
    expect(getIntervalSeconds("1m")).toBe(60);
    expect(getIntervalSeconds("5m")).toBe(300);
    expect(getIntervalSeconds("15m")).toBe(900);
    expect(getIntervalSeconds("30m")).toBe(1800);
    expect(getIntervalSeconds("60m")).toBe(3600);
    expect(getIntervalSeconds("120m")).toBe(7200);
    expect(getIntervalSeconds("240m")).toBe(14400);
    expect(getIntervalSeconds("1d")).toBe(86400);
    expect(getIntervalSeconds("unknown_interval")).toBe(DEFAULT_BAR_LENGTH_SECONDS);
    expect(getIntervalSeconds(null)).toBe(DEFAULT_BAR_LENGTH_SECONDS);
  });

  it("returns false if control_state is not running", () => {
    const now = new Date("2024-03-03T16:00:00Z").getTime();
    const oldBar = "2024-03-01T00:00:00Z"; // Very old bar

    expect(isPaperStale("paused", oldBar, "60m", now)).toBe(false);
    expect(isPaperStale("stopped", oldBar, "60m", now)).toBe(false);
    expect(isPaperStale(undefined, oldBar, "60m", now)).toBe(false);
  });

  it("returns false if last_bar is null, undefined, or invalid", () => {
    const now = Date.now();
    expect(isPaperStale("running", null, "60m", now)).toBe(false);
    expect(isPaperStale("running", undefined, "60m", now)).toBe(false);
    expect(isPaperStale("running", "invalid-date", "60m", now)).toBe(false);
  });

  it("returns true when elapsed time exceeds 3 bar lengths", () => {
    // 60m bar = 3600 s. 3 bar lengths = 10,800 s = 3 hours = 10,800,000 ms.
    const lastBar = "2024-03-03T12:00:00Z";
    const lastBarMs = new Date(lastBar).getTime();

    // Exactly 3 hours later -> NOT stale yet (> 3 bar lengths required)
    const exact3Hours = lastBarMs + 3 * 3600 * 1000;
    expect(isPaperStale("running", lastBar, "60m", exact3Hours)).toBe(false);

    // 3 hours + 1 ms later -> STALE
    const staleTime = exact3Hours + 1;
    expect(isPaperStale("running", lastBar, "60m", staleTime)).toBe(true);

    // 2 hours later -> fresh
    const freshTime = lastBarMs + 2 * 3600 * 1000;
    expect(isPaperStale("running", lastBar, "60m", freshTime)).toBe(false);
  });

  it("calculates stale correctly for various interval types", () => {
    const lastBar = "2024-03-03T12:00:00Z";
    const lastBarMs = new Date(lastBar).getTime();

    // 1m bar = 60s. 3 bars = 180s.
    expect(isPaperStale("running", lastBar, "1m", lastBarMs + 180 * 1000)).toBe(false);
    expect(isPaperStale("running", lastBar, "1m", lastBarMs + 181 * 1000)).toBe(true);

    // 1d bar = 86400s. 3 bars = 259,200s (3 days).
    expect(isPaperStale("running", lastBar, "1d", lastBarMs + 3 * 86400 * 1000)).toBe(false);
    expect(isPaperStale("running", lastBar, "1d", lastBarMs + (3 * 86400 + 10) * 1000)).toBe(true);

    // unknown defaults to 3600s
    expect(isPaperStale("running", lastBar, "unknown", lastBarMs + 3 * 3600 * 1000)).toBe(false);
    expect(isPaperStale("running", lastBar, "unknown", lastBarMs + (3 * 3600 + 1) * 1000)).toBe(true);
  });
});
