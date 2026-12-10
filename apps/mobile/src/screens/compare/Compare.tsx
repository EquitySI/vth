import { useReducer } from "react";
import type { ResearchApi } from "../../api/research";
import { useDevice } from "../../design/primitives";
import { useAddressSync } from "../shared/addressSync";
import { useResource } from "../shared/resource";
import { nowIso, unpaired, useActive, useRefreshOnReturn } from "../runs/useResearch";
import { CompareView } from "./CompareView";
import {
  LIMIT_PHONE,
  MIN_RUNS,
  compareAddressOf,
  compareReducer,
  idsToLoad,
  initialLocal,
  limitFor,
  needsLoad,
  type CompareAction,
  type CompareContent,
} from "./model";

// S-10 as a container: loads the runs of the address and the runs Add run offers, keeps the runs that
// were removed or added, and asks the server again only for a run it does not hold yet. All the looks are
// in CompareView.

export interface CompareProps {
  api: ResearchApi | null;
  /** The run ids of the address (`/runs/compare?ids=a,b,c`). A change of them moves the comparison, and a
   * run removed or added on the screen is written back through `onNavigate`. */
  ids: readonly string[];
  /** Go to an address of this app: "/runs". */
  onNavigate: (address: string) => void;
}

/** Points per curve: the phone asks for fewer (Spec 30 section 6.10.5). */
const PHONE_POINTS = 400;
const WIDE_POINTS = 600;

export function Compare({ api, ids, onNavigate }: CompareProps) {
  const device = useDevice();
  const limit = limitFor(device);
  const [local, dispatch] = useReducer(compareReducer, undefined, () => initialLocal(ids, limit));
  const resource = useResource<CompareContent>(
    (signal) => {
      if (!api) {
        return unpaired();
      }
      const wanted = idsToLoad(local, limit);
      const candidates = api.candidates(signal);
      if (wanted.length < MIN_RUNS) {
        return candidates.then((offered) => ({ view: { runs: [], curves: [], missing: [] }, candidates: offered }));
      }
      return Promise.all([api.compare(wanted, limit === LIMIT_PHONE ? PHONE_POINTS : WIDE_POINTS, signal), candidates]).then(
        ([view, offered]) => ({ view, candidates: offered }),
      );
    },
    { now: nowIso, isEmpty: (content) => content.view.runs.length < MIN_RUNS },
  );

  useRefreshOnReturn(useActive(), resource.refresh);

  // A change of the runs and the reload it needs are one update, so the load reads the new runs.
  const act = (action: CompareAction) => {
    dispatch(action);
    if (needsLoad(resource.state.data, compareReducer(local, action), limit)) {
      resource.refresh();
    }
  };

  useAddressSync(
    compareAddressOf(local.runs.map((run) => run.id)),
    compareAddressOf(ids),
    onNavigate,
    (address) => {
      const named = new URLSearchParams(address.split("?")[1] ?? "").get("ids") ?? "";
      act({ type: "address", ids: named.split(","), limit });
    },
  );

  return (
    <CompareView
      state={resource.state}
      local={local}
      onRemove={(id) => act({ type: "remove", id, limit })}
      onAddBack={(id) => act({ type: "addBack", id, limit })}
      onOpenPicker={() => dispatch({ type: "openPicker" })}
      onClosePicker={() => dispatch({ type: "closePicker" })}
      onSearch={(query) => dispatch({ type: "search", query })}
      onPick={(id) => dispatch({ type: "pick", id, limit })}
      onConfirmPick={() => act({ type: "confirmPick", limit })}
      onRetry={resource.retry}
      onBack={() => onNavigate("/runs")}
    />
  );
}
