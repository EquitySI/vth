import { datasetsListAll, marketsFind, marketsReset, marketsSet } from "../../api/datasets";
import { universeMarkets } from "../../api/alphas";
import type { UniverseApi } from "../../design/contract/universe";
import { guard } from "../runs/client";

// The design's `UniverseApi` over `data markets list`, `set`, `reset` and `find` (Spec 27 section 15.6). The answers are the
// commands' own and nothing is computed: the list a screen shows is the one `data markets` sent. No mock data here.

export function createUniverseApi(): UniverseApi {
  return {
    markets: (signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        return universeMarkets();
      }, "data markets list"),
    setList: (market, symbols, signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        return marketsSet(market, symbols);
      }, "data markets set"),
    resetList: (market, signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        return marketsReset(market);
      }, "data markets reset"),
    find: (market, query, signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        return marketsFind(market, query);
      }, "data markets find"),
  };
}

/** The state of every dataset (`data list --all`), which a list of symbols names beside its symbols; a failed read leaves it to the files. */
export async function datasetStates(signal?: AbortSignal): Promise<{ id: string; state: string }[] | null> {
  try {
    signal?.throwIfAborted();
    return await datasetsListAll();
  } catch {
    return null;
  }
}
