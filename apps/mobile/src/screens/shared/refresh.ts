import { useEffect, useRef } from "react";
import { ApiError, type ErrorView } from "../../design/contract/common";

// Reading the paired computer for a screen: the clock of the data, reading again when the person comes back, and what a
// failed read says.

/** What a read or a change says when this device has no key for the computer: nothing was sent, and trying again cannot help.
 * The banner says it, with the way to pair again, so a page says nothing more. */
export const NOT_PAIRED = "NOT_PAIRED";

export const unpaired = (): Promise<never> =>
  Promise.reject(new ApiError({ code: NOT_PAIRED, message: "Not paired with a PC.", problems: [], retryable: false, command: null }));

export const nowIso = (): string => new Date().toISOString();

/** Read again when the person comes back to the screen or the app (never the first time: that is the open itself). */
export function useRefreshOnReturn(active: boolean, refresh: () => void): void {
  const was = useRef(false);
  const opened = useRef(false);
  useEffect(() => {
    if (active && !was.current && opened.current) {
      refresh();
    }
    if (active) {
      opened.current = true;
    }
    was.current = active;
    // Only a change of `active` reads again: a new `refresh` function on each render must not.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active]);
}

/** Read again when the computer answers after it did not: a read that failed meanwhile stops the timed ones. */
export function useRefreshOnLink(connected: boolean, refresh: () => void): void {
  const was = useRef(connected);
  useEffect(() => {
    if (connected && !was.current) {
      refresh();
    }
    was.current = connected;
    // Only a change of the link reads again: a new `refresh` function on each render must not.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [connected]);
}

/** The computer's message and its problems, each as a sentence, verbatim. */
export function errorText(error: ErrorView): string {
  const sentence = (text: string) => (/[.!?:]$/.test(text) ? text : `${text}.`);
  return [error.message, ...error.problems.map((problem) => problem.message)].map(sentence).join(" ");
}
