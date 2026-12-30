/** `live status ACCOUNT` (`vt.live.session.v1`): what the live session of a demo account does, read from the files of the PC;
 *  no venue is asked. Only this call: nothing here starts or stops a session. */
import { useEffect, useEffectEvent, useRef, useState, useSyncExternalStore } from "react";
import type { LiveSession } from "../design/contract/liveSession";
import { ApiError, run } from "./cli";
import { viewed } from "./settings";

/** How often a session is read again while the page is visible. */
export const SESSION_MS = 15_000;

/** The PC does not let this seat (a paired phone, an operator laptop) run the command: its answer is an envelope, or the
 * gateway's own 403. */
const refusedSeat = (error: unknown): boolean =>
  error instanceof ApiError ? error.kind === "FORBIDDEN_COMMAND" : error instanceof Error && /gateway failed \(403\)/.test(error.message);

/** The answer of `read`, or null when this seat may not ask. */
export const unlessRefused = <T>(read: () => Promise<T>, command: string): Promise<T | null> =>
  viewed(
    () =>
      read().catch((error: unknown) => {
        if (refusedSeat(error)) {
          return null;
        }
        throw error;
      }),
    command,
  );

/** The session of one account; null: this seat may not ask. */
export const liveSession = (account: string): Promise<LiveSession | null> => unlessRefused(() => run<LiveSession>(["live", "status", account]), "live status");

function onVisibility(listener: () => void): () => void {
  document.addEventListener("visibilitychange", listener);
  return () => document.removeEventListener("visibilitychange", listener);
}

const useVisible = (): boolean => useSyncExternalStore(onVisibility, () => document.visibilityState !== "hidden");

/** False until the page has been visible once: a page that opens hidden reads nothing yet. */
export function useOpened(): boolean {
  const visible = useVisible();
  const [opened, setOpened] = useState(visible);
  if (visible && !opened) {
    setOpened(true);
  }
  return opened;
}

/** Calls `read` 15 s after its last answer, one call at a time; at once when the page is visible again and when `changed`
 * counts up. Nothing while the page is hidden or `on` is false. The first read is the caller's. */
export function useSessionTimer(read: () => Promise<unknown>, on: boolean, changed = 0): void {
  const visible = useVisible();
  const readNow = useEffectEvent(read);
  /** What the page shows may be old: read at once when it can be. */
  const behind = useRef(false);
  const seen = useRef(changed);
  useEffect(() => {
    if (!visible || seen.current !== changed) {
      behind.current = true;
      seen.current = changed;
    }
    if (!visible || !on) {
      return undefined;
    }
    let over = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const round = () =>
      void readNow().finally(() => {
        if (!over) {
          timer = setTimeout(round, SESSION_MS);
        }
      });
    if (behind.current) {
      behind.current = false;
      round();
    } else {
      timer = setTimeout(round, SESSION_MS);
    }
    return () => {
      over = true;
      clearTimeout(timer);
    };
  }, [visible, on, changed]);
}
