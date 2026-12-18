import { alphaSetup, type SetupAnswer, type SetupAsk } from "../../../api/alphas";
import { datasetsList } from "../../../api/datasets";
import { runsList } from "../../../api/runs";
import { guard } from "../../runs/client";
import type { AlphaPageApi, SetupRunEvent, SetupRunHandle } from "../client";

// The Setup tab over the commands: `alphas setup NAME` for the declaration and for every setup the person changes (the
// engine answers the checks and the size of the run), `data list` for the datasets an alpha with no data of its own can
// read, and the streamed `alphas setup NAME --run`.

export interface SetupOpened {
  answer: SetupAnswer;
  /** The datasets to choose from, for an alpha with no data of its own; null for one that has. */
  datasets: string[] | null;
}

export interface SetupApi {
  open(name: string, signal?: AbortSignal): Promise<SetupOpened>;
  check(name: string, ask: SetupAsk, signal?: AbortSignal): Promise<SetupAnswer>;
  run(name: string, ask: SetupAsk, confirm: boolean, onEvent: (event: SetupRunEvent) => void): Promise<SetupRunHandle>;
}

export function createSetupApi(page: Pick<AlphaPageApi, "runSetup">): SetupApi {
  return {
    open: (name, signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        const first = await alphaSetup(name, { mode: "grid" });
        const own = first.spec.datasets.length > 0;
        if (own) {
          return { answer: first, datasets: null };
        }
        // No data of its own: the dataset its newest run read, else the first on this computer.
        const [rows, last] = await Promise.all([datasetsList(), runsList({ alpha: name, page_size: 1 })]);
        const datasets = rows.map((row) => row.id);
        const pick = [last.runs[0]?.dataset, datasets[0]].find((id): id is string => typeof id === "string" && datasets.includes(id));
        signal?.throwIfAborted();
        return { answer: pick ? await alphaSetup(name, { mode: "grid", dataset: pick }) : first, datasets };
      }, "alphas setup"),
    check: (name, ask, signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        return alphaSetup(name, ask);
      }, "alphas setup"),
    run: (name, ask, confirm, onEvent) => page.runSetup(name, ask, confirm, onEvent),
  };
}
