import { useEffect, useEffectEvent } from "react";
import { useNavigate } from "react-router-dom";
import { exampleFundApi } from "../../api/examples";
import { createHomeApi } from "../../api/home";
import { useViewportWidth } from "../../design/primitives";
import { breakpoint } from "../../design/tokens/tokens";

// The first run: Home sends a home that holds nothing to `/welcome`, once per browser. Whatever the person chooses there,
// or anything the home already holds, ends it, and `/` is Home from then on.

const KEY = "vt-first-run";

/** `/` is Home from now on. */
export function endFirstRun(): void {
  try {
    localStorage.setItem(KEY, "over");
  } catch {
    // No storage: `firstRunIsOver` answers yes there, so the welcome cannot come back at every visit.
  }
}

function firstRunIsOver(): boolean {
  try {
    return localStorage.getItem(KEY) !== null;
  } catch {
    return true;
  }
}

/** Whether the home holds nothing yet: no example set up or running, and no alpha, dataset or run. */
export async function isEmptyHome(): Promise<boolean> {
  const { phase, busy } = await exampleFundApi.status();
  if (phase !== "not_set_up" || busy) {
    return false;
  }
  const counts = await createHomeApi(() => []).counts();
  return counts.alphas + counts.datasets + counts.runs === 0;
}

/** Home's one question: on the PC's first visit of an empty home, go to the welcome instead. `on` is false while Home
 * was opened for something else. A home that does not answer (a remote, no server) stays on Home and is asked next time. */
export function useFirstRun(on: boolean): void {
  const wide = useViewportWidth() >= breakpoint.desktop;
  const navigate = useNavigate();
  const welcome = useEffectEvent(() => navigate("/welcome", { replace: true }));
  const ask = on && wide;
  useEffect(() => {
    if (!ask || firstRunIsOver()) {
      return undefined;
    }
    let here = true;
    isEmptyHome().then(
      (empty) => {
        if (!here) {
          return;
        }
        if (empty) {
          welcome();
        } else {
          endFirstRun();
        }
      },
      () => undefined,
    );
    return () => {
      here = false;
    };
  }, [ask]);
}
