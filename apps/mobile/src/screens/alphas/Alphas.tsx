import { useReducer } from "react";
import type { ResearchApi } from "../../api/research";
import type { ScreenState } from "../../design/contract/common";
import { useDevice } from "../../design/primitives";
import { AlphaDetail } from "../alpha-detail/AlphaDetail";
import { useResource } from "../shared/resource";
import { nowIso, unpaired, useActive, useRefreshOnReturn } from "../runs/useResearch";
import { AlphasView } from "./AlphasView";
import { alphasReducer, initialAlphasModel } from "./alphasModel";

// S-04 as a container: loads the library and keeps what is searched, sorted and open. The alpha that is open is S-05:
// the pane beside the list on a tablet; a phone goes to its own screen (`/alphas/<name>`).

export interface AlphasProps {
  api: ResearchApi | null;
  /** Go to an address of the app: "/alphas/mom_demo", "/runs?alpha=mom_demo". */
  onNavigate: (address: string) => void;
  /** The alpha to show first where the address is the alpha's own (`/alphas/<name>` on a tablet). */
  open?: string | null;
}

export function Alphas({ api, onNavigate, open: opening = null }: AlphasProps) {
  const { widthClass } = useDevice();
  const [model, dispatch] = useReducer(alphasReducer, opening, initialAlphasModel);
  const active = useActive();
  const resource = useResource((signal) => (api ? api.library(signal) : unpaired()), {
    now: nowIso,
    isEmpty: (library) => library.items.length === 0,
  });
  useRefreshOnReturn(active, resource.refresh);

  const open = (name: string) => {
    if (widthClass === "tablet") {
      dispatch({ type: "open", name });
    } else {
      onNavigate(`/alphas/${encodeURIComponent(name)}`);
    }
  };

  const state: ScreenState<NonNullable<typeof resource.state.data>> = resource.state;
  return (
    <AlphasView
      state={state}
      model={model}
      {...(model.open && api
        ? { detail: <AlphaDetail key={model.open} api={api} name={model.open} onClose={() => dispatch({ type: "close" })} onNavigate={onNavigate} /> }
        : {})}
      onQuery={(value) => dispatch({ type: "query", value })}
      onSortBy={(sort) => dispatch({ type: "sortBy", sort })}
      onMore={() => dispatch({ type: "more" })}
      onOpen={open}
      onRetry={resource.retry}
    />
  );
}
