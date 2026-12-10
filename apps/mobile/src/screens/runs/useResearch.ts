import { useEffect, useMemo, useRef } from "react";
import { createResearchApi, type ResearchApi } from "../../api/research";
import { useConnection } from "../../connection/provider";
import { ApiError } from "../../design/contract/common";
import { useActive } from "../overview/useActive";

// What the screens of the Research tab share: the reads over the paired PC, the clock of the data, and the rule of
// Spec 30 section 6.8: a screen reads again only while it is focused and the app is active.

/** The reads of the section, or null while no PC is paired. */
export function useResearchApi(): ResearchApi | null {
  const { transport } = useConnection();
  return useMemo(() => (transport ? createResearchApi(transport) : null), [transport]);
}

export const unpaired = (): Promise<never> =>
  Promise.reject(new ApiError({ code: "NETWORK", message: "Not paired with a PC.", problems: [], retryable: false, command: null }));

export const nowIso = (): string => new Date().toISOString();

/** True while the screen is focused and the app is in the foreground. */
export { useActive };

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
