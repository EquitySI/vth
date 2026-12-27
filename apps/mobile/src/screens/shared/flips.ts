import { useState } from "react";
import type { Outcome, Tap } from "./tap";

// Switches of a list. A switch stands at its new side at once, and goes back when the computer refuses or does not confirm.

export type Flips = Readonly<Record<string, boolean>>;

export interface FlipSwitch {
  /** The switches that are on their way, each with its new side. */
  flips: Flips;
  /** Sends the change of one switch; `keep` puts a confirmed one into the data of the page. null: it is on its way already. */
  flip: <T>(id: string, on: boolean, send: (requestId: string) => Promise<T>, keep: (value: T) => void) => Promise<Outcome<T> | null>;
}

export function useFlips(tap: Tap): FlipSwitch {
  const [flips, setFlips] = useState<Flips>({});
  return {
    flips,
    async flip(id, on, send, keep) {
      if (id in flips) {
        return null;
      }
      setFlips((now) => ({ ...now, [id]: on }));
      const outcome = await tap(`switch ${id}`, send);
      if (outcome?.is === "done") {
        keep(outcome.value);
      }
      if (outcome !== null) {
        setFlips(({ [id]: _done, ...rest }) => rest);
      }
      return outcome;
    },
  };
}
