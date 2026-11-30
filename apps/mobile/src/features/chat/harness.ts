import type { HarnessInfo } from "../../api/types";

/** AsyncStorage key of the last harness a chat was sent with (the web page keeps the same key). */
export const HARNESS_KEY = "vt.chat.harness";

/** A harness the phone can send to; the PC sets the others up (the phone edits nothing, M-9). */
export function isReady(h: HarnessInfo): boolean {
  return h.status === "ready" && h.detected && h.enabled;
}

/** The last harness used while it is still ready, else the first ready one, else none. */
export function pickHarness(harnesses: HarnessInfo[], stored: string | null): string | null {
  const last = harnesses.find((h) => h.name === stored);
  if (last && isReady(last)) return last.name;
  return harnesses.find(isReady)?.name ?? null;
}

/** The `items` of a `vt.chat.harnesses.v1` result. */
export function harnessItems(data: unknown): HarnessInfo[] {
  const items = (data as { items?: unknown } | null)?.items;
  return Array.isArray(items) ? (items as HarnessInfo[]) : [];
}
