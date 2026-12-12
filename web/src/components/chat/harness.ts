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

/** The harness of the last turn of a chat: the newest message that names one, else the chat's own. */
export function lastTurnHarness(messages: readonly { harness: string | null }[], own: string): string {
  for (let at = messages.length - 1; at >= 0; at -= 1) {
    const named = messages[at]?.harness;
    if (named) return named;
  }
  return own;
}

/** Whether to tell the person that `picked` does not see the earlier messages: a chat that has messages, and a
 * harness other than the one of its last turn. A new chat and a pick back to the last harness show nothing. */
export function harnessSwitched(messages: readonly { harness: string | null }[], picked: string, own: string): boolean {
  return messages.length > 0 && picked !== "" && picked !== lastTurnHarness(messages, own);
}
