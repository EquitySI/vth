import type { HarnessInfo } from "../../api/commands";

/** The browser key of the last harness a chat was sent with (the phone keeps the same key). */
export const HARNESS_KEY = "vt.chat.harness";

export const isReady = (h: HarnessInfo) => h.status === "ready";

export function readStoredHarness(): string | null {
  try {
    return localStorage.getItem(HARNESS_KEY);
  } catch {
    return null;
  }
}

export function storeHarness(name: string) {
  try {
    localStorage.setItem(HARNESS_KEY, name);
  } catch {
    // A browser without storage keeps the choice for this page only.
  }
}

/** The last harness used while it is still ready, else the first ready one, else none. */
export function pickHarness(harnesses: HarnessInfo[], stored: string | null): string | null {
  const last = harnesses.find((h) => h.name === stored);
  if (last && isReady(last)) return last.name;
  return harnesses.find(isReady)?.name ?? null;
}
