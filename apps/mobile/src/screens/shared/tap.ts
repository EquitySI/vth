import { useCallback, useEffect, useRef } from "react";
import { errorViewOf } from "../../api/errors";
import { ApiError } from "../../design/contract/common";
import { isUnconfirmed } from "../chat/chat";
import { UPDATE_COMPUTER } from "../chat/client";
import { errorText } from "./refresh";

// A tap that changes something on the computer. Each tap is one call with an id of its own; a button takes no second press
// while its call is on its way; and a call whose answer did not come is never sent again by itself: the page reads the
// computer again and says that the change is not confirmed.

export type Outcome<T> =
  | { is: "done"; value: T }
  /** The computer said no: nothing changed. */
  | { is: "refused"; code: string; text: string }
  /** No answer came: the change may be there or not. */
  | { is: "open"; text: string };

/** The chief of staff and a department head are set up at the computer alone. */
export const SET_ON_COMPUTER = "Set this on the computer.";
export const NOT_CONFIRMED = "The computer did not confirm it. The page was read again: look whether it is done before you try once more.";

let taps = 0;

/** The id of one tap: 8 to 128 characters the computer takes, never the same twice. */
export function requestId(): string {
  taps += 1;
  return `tap-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12).padEnd(10, "0")}-${taps}`;
}

export function failureOf(error: unknown): Exclude<Outcome<never>, { is: "done" }> {
  const view = error instanceof ApiError ? error.view : errorViewOf(error, []);
  if (isUnconfirmed(view.code)) {
    return { is: "open", text: NOT_CONFIRMED };
  }
  if (view.code === "FORBIDDEN_COMMAND") {
    return { is: "refused", code: view.code, text: UPDATE_COMPUTER };
  }
  return { is: "refused", code: view.code, text: errorText(view) };
}

/** Sends the change of one tap. null: the same button is still at work, so nothing was sent. */
export type Tap = <T>(button: string, send: (requestId: string) => Promise<T>) => Promise<Outcome<T> | null>;

/** `readAgain` is called when a change is not confirmed. */
export function createTap(readAgain: () => void): Tap {
  const working = new Set<string>();
  return async (button, send) => {
    if (working.has(button)) {
      return null;
    }
    working.add(button);
    try {
      return { is: "done", value: await send(requestId()) };
    } catch (error) {
      const failure = failureOf(error);
      if (failure.is === "open") {
        readAgain();
      }
      return failure;
    } finally {
      working.delete(button);
    }
  };
}

/** The taps of one screen. */
export function useTap(readAgain: () => void): Tap {
  const latest = useRef(readAgain);
  const taps = useRef<Tap | null>(null);
  useEffect(() => {
    latest.current = readAgain;
  });
  return useCallback((button, send) => {
    taps.current ??= createTap(() => latest.current());
    return taps.current(button, send);
  }, []);
}

/** Whether the page is still there when an answer comes: one that was left takes nobody anywhere. */
export function useStillOpen(): () => boolean {
  const open = useRef(true);
  useEffect(() => {
    open.current = true;
    return () => void (open.current = false);
  }, []);
  return useCallback(() => open.current, []);
}
