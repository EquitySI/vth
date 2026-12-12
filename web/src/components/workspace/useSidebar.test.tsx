import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useMinuteClock } from "./useSidebar";

describe("the clock of the sidebar", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("starts at the time now, never at the epoch", () => {
    vi.setSystemTime(new Date("2026-12-12T10:00:00Z"));
    const { result } = renderHook(() => useMinuteClock());
    expect(result.current.toISOString()).toBe("2026-12-12T10:00:00.000Z");
  });

  it("moves on every minute", () => {
    vi.setSystemTime(new Date("2026-12-12T10:00:00Z"));
    const { result } = renderHook(() => useMinuteClock());
    act(() => {
      vi.advanceTimersByTime(60_000);
    });
    expect(result.current.toISOString()).toBe("2026-12-12T10:01:00.000Z");
  });
});
