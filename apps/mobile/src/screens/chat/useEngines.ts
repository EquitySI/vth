import { useEffect, useState } from "react";
import type { HarnessModel, HarnessRow } from "../../design/contract/providers";
import type { ChatClient } from "./client";

export interface Engines {
  /** The harnesses of the computer, each with its models once they were asked for; null until the first read. */
  harnesses: readonly HarnessRow[] | null;
  /** The models of the harness are on their way. */
  loading: boolean;
}

/** What a chat can answer with: the harnesses, and the models of the one that is chosen. A list that does not come leaves
 * the chat usable with what it has. */
export function useEngines(client: Pick<ChatClient, "harnesses" | "models">, harness: string | null): Engines {
  const [rows, setRows] = useState<readonly HarnessRow[] | null>(null);
  /** null: they did not come. */
  const [models, setModels] = useState<Readonly<Record<string, readonly HarnessModel[] | null>>>({});
  useEffect(() => {
    const controller = new AbortController();
    client.harnesses(controller.signal).then(
      (read) => !controller.signal.aborted && setRows(read),
      () => !controller.signal.aborted && setRows([]),
    );
    return () => controller.abort();
  }, [client]);
  const chosen = rows?.find((row) => row.id === harness);
  const waiting = chosen?.state === "ready" && models[chosen.id] === undefined;
  useEffect(() => {
    if (!chosen || !waiting) {
      return undefined;
    }
    const controller = new AbortController();
    const keep = (read: readonly HarnessModel[] | null) => !controller.signal.aborted && setModels((before) => ({ ...before, [chosen.id]: read }));
    client.models(chosen, controller.signal).then(keep, () => keep(null));
    return () => controller.abort();
  }, [client, chosen, waiting]);
  return { harnesses: rows?.map((row) => ({ ...row, models: models[row.id] ?? row.models })) ?? null, loading: rows === null || waiting };
}
