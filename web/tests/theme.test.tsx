import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { applyTheme, useThemePref, type Pref } from "../src/lib/theme";

// The theme a person picked, as every control of it shows it: kept in localStorage "vt-theme", and where the browser keeps
// nothing, until the page closes.

const shown = () => document.documentElement.getAttribute("data-theme");

/** A browser that keeps nothing: the storage itself is refused, or only a write is (it is full). */
const BLOCKED: [name: string, block: () => void][] = [
  [
    "refused",
    () =>
      vi.spyOn(window, "localStorage", "get").mockImplementation(() => {
        throw new DOMException("blocked", "SecurityError");
      }),
  ],
  [
    "full",
    () => {
      for (const write of ["setItem", "removeItem"] as const) {
        vi.spyOn(Storage.prototype, write).mockImplementation(() => {
          throw new DOMException("full", "QuotaExceededError");
        });
      }
    },
  ],
];

beforeEach(() => {
  localStorage.clear();
  applyTheme("auto");
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe.each(BLOCKED)("with the storage %s", (_name, block) => {
  it.each<Pref>(["dark", "light", "auto"])("%s stays the choice that is shown, in every control and in one drawn later", (pick) => {
    // The page starts with another choice at work.
    applyTheme(pick === "dark" ? "light" : "dark");
    block();
    const first = renderHook(() => useThemePref());
    const second = renderHook(() => useThemePref());
    act(() => first.result.current[1](pick));
    expect(shown()).toBe(pick === "auto" ? null : pick);
    expect(first.result.current[0]).toBe(pick);
    expect(second.result.current[0]).toBe(pick);
    first.unmount();
    expect(renderHook(() => useThemePref()).result.current[0]).toBe(pick);
  });

  it("the choice that is kept counts again once a write works", () => {
    block();
    act(() => applyTheme("dark"));
    vi.restoreAllMocks();
    act(() => applyTheme("light"));
    expect(localStorage.getItem("vt-theme")).toBe("light");
    localStorage.setItem("vt-theme", "dark");
    expect(renderHook(() => useThemePref()).result.current[0]).toBe("dark");
  });
});

describe("with a storage that works", () => {
  it("the choice is kept, and Auto takes it out", () => {
    const { result } = renderHook(() => useThemePref());
    act(() => result.current[1]("dark"));
    expect([result.current[0], shown(), localStorage.getItem("vt-theme")]).toEqual(["dark", "dark", "dark"]);
    act(() => result.current[1]("auto"));
    expect([result.current[0], shown(), localStorage.getItem("vt-theme")]).toEqual(["auto", null, null]);
  });
});
