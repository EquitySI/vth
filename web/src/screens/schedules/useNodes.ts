import { useEffect, useState } from "react";
import type { ScheduleNodes } from "./node";

/** Reads the main and its workers (`api/nodes.ts` `scheduleNodes`): for their names, or with one or all of them asked now
 * whether they take a command. */
export type NodesRead = (ask?: "all" | "none" | { id: string }) => Promise<ScheduleNodes>;

/** The nodes a page draws. `wanted` is null while nothing on it names a worker (nothing is read then), `none` for the
 * names, or the node id of the one worker to ask. `tick` changes when the page read its own data again. Until they are
 * read, and when they cannot be, the page draws a worker by its id. */
export function useScheduleNodes(read: NodesRead, wanted: string | null, tick?: string | null): ScheduleNodes | null {
  const [nodes, setNodes] = useState<ScheduleNodes | null>(null);
  useEffect(() => {
    if (wanted === null) {
      return undefined;
    }
    let open = true;
    read(wanted === "none" ? "none" : { id: wanted }).then(
      (answer) => open && setNodes(answer),
      () => undefined,
    );
    return () => {
      open = false;
    };
  }, [read, wanted, tick]);
  return nodes;
}
