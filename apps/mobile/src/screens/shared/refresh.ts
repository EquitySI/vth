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

/** Read again when `on` turns true. A page that is built with it true reads by itself, so nothing is asked twice. */
function useRefreshWhen(on: boolean, refresh: () => void): void {
  const was = useRef(on);
  useEffect(() => {
    if (on && !was.current) {
      refresh();
    }
    was.current = on;
    // Only a change of `on` reads again: a new `refresh` function on each render must not.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [on]);
}

/** Read again when the person comes to the screen or back to the app (`useActive`), also the first time when the page was built
 * while nobody looked: by a switch of the computer under another page, or in the background. */
export const useRefreshOnReturn = (active: boolean, refresh: () => void): void => useRefreshWhen(active, refresh);

/** Read again when the computer answers after it did not: a read that failed meanwhile stops the timed ones. */
export const useRefreshOnLink = (connected: boolean, refresh: () => void): void => useRefreshWhen(connected, refresh);

/** The computer's message and its problems, each as a sentence, verbatim. */
export function errorText(error: ErrorView): string {
  const sentence = (text: string) => (/[.!?:]$/.test(text) ? text : `${text}.`);
  return [error.message, ...error.problems.map((problem) => problem.message)].map(sentence).join(" ");
}
