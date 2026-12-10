import { useReducer, useState } from "react";
import type { ResearchApi } from "../../api/research";
import type { ScreenState } from "../../design/contract/common";
import type { RunsFilters, RunsPage, RunsView as RunsContent } from "../../design/contract/runs";
import { useDevice } from "../../design/primitives";
import { limitFor } from "../compare/model";
import { RunDetail } from "../run-detail/RunDetail";
import { useResource } from "../shared/resource";
import { RunsView } from "./RunsView";
import { RUNNING_REFRESH_MS, appendPage, hasFilters, heldSelection, initialLocal, runsReducer, type RunsAction } from "./runsModel";
import { nowIso, unpaired, useActive, useRefreshOnReturn } from "./useResearch";

// S-08 as a container: loads a page of runs for the query, reads the first page again while a run is going, and keeps
// what is picked, filtered and sorted. All the looks are in RunsView.

export interface RunsProps {
  api: ResearchApi | null;
  /** Go to an address of the app: "/runs/r_67341871", "/runs/compare?ids=a,b". */
  onNavigate: (address: string) => void;
  /** The filters of the address (`/runs?alpha=mom_demo`). */
  filters?: Partial<RunsFilters>;
  /** The run to show first where the address is the run's own (`/runs/<id>` on a tablet). */
  open?: string | null;
}

const emptyPage: RunsPage = { total: 0, page: 1, page_size: 0, items: [] };

/** The actions that ask the PC for another page of the list. */
const RELOADS = new Set<RunsAction["type"]>(["filter", "clearFilters", "sortBy"]);

export function Runs({ api, onNavigate, filters, open: opening = null }: RunsProps) {
  const device = useDevice();
  const { widthClass } = device;
  const limit = limitFor(device);
  const [local, dispatch] = useReducer(runsReducer, filters, (given) => ({ ...initialLocal(given), openId: opening }));
  const active = useActive();
  // Runs shown beyond page 1 come back with a refresh, so the rows the person scrolled to stay.
  const load = (signal: AbortSignal): Promise<RunsContent> => {
    if (!api) {
      return unpaired();
    }
    return Promise.all([
      Promise.all(Array.from({ length: local.pages }, (_, index) => api.runs({ ...local.query, page: local.query.page + index }, signal))),
      api.runAlphas(signal),
    ]).then(([pages, alphas]) => {
      const [first, ...later] = pages;
      const page = later.reduce<RunsPage>((shown, next) => appendPage(shown, next), first ?? emptyPage);
      return { page, filters: local.query.filters, sort: local.query.sort, alphas };
    });
  };
  // The first page is read again every 10 s while a loaded run is going, the screen is focused and the app is in front.
  const [going, setGoing] = useState(false);
  const resource = useResource<RunsContent>(load, {
    now: nowIso,
    isEmpty: (view) => view.page.total === 0 && !hasFilters(view.filters),
    ...(active && going ? { refreshMs: RUNNING_REFRESH_MS } : {}),
  });
  const running = resource.state.data?.page.items.some((run) => run.state === "running") ?? false;
  if (running !== going) {
    setGoing(running);
  }
  const { patch, refresh } = resource;
  useRefreshOnReturn(active, refresh);

  // A change of the query and the reload it needs are one update, so the load reads the new query.
  const act = (action: RunsAction) => {
    dispatch(action);
    if (RELOADS.has(action.type)) {
      refresh();
    }
  };

  const showMore = () => {
    const shown = resource.state.data?.page;
    if (!shown || !api) {
      return;
    }
    dispatch({ type: "moreStarted" });
    api.runs({ ...local.query, page: shown.page + 1 }).then(
      (page) => {
        patch((view) => ({ ...view, page: appendPage(view.page, page) }));
        dispatch({ type: "moreDone" });
      },
      () => dispatch({ type: "moreFailed" }),
    );
  };

  const compare = () => {
    const ids = heldSelection(local.selected, limit);
    dispatch({ type: "endSelect" });
    onNavigate(`/runs/compare?ids=${ids.map(encodeURIComponent).join(",")}`);
  };

  const open = (id: string) => {
    if (widthClass === "tablet") {
      dispatch({ type: "open", id });
    } else {
      onNavigate(`/runs/${encodeURIComponent(id)}`);
    }
  };

  const state: ScreenState<RunsContent> = resource.state;
  return (
    <RunsView
      state={state}
      selected={local.selected}
      selecting={local.selecting}
      openId={local.openId}
      {...(local.openId && api ? { detail: <RunDetail key={local.openId} api={api} id={local.openId} onNavigate={onNavigate} /> } : {})}
      loadingMore={local.loadingMore}
      moreFailed={local.moreFailed}
      filtersOpen={local.filtersOpen}
      asked={local.query}
      onToggleFilters={() => dispatch({ type: "toggleFilters" })}
      onFilter={(next) => act({ type: "filter", filters: next })}
      onClearFilters={() => act({ type: "clearFilters" })}
      onSortBy={(sort) => act({ type: "sortBy", sort })}
      onMore={showMore}
      onToggle={(id) => dispatch({ type: "toggle", id, limit })}
      onStartSelect={() => dispatch({ type: "startSelect" })}
      onEndSelect={() => dispatch({ type: "endSelect" })}
      onCompare={compare}
      onOpen={open}
      onRetry={resource.retry}
    />
  );
}
