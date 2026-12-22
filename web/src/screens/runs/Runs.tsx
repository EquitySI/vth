import { useEffect, useEffectEvent, useReducer, useRef, useState } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { RunsApi, RunsEvent, RunsView as RunsContent } from "../../design/contract/runs";
import { useDevice } from "../../design/primitives";
import { storeTotalOf } from "../research-home/periodLists";
import { compareAddressOf, limitFor } from "../compare/model";
import { RunDetail } from "../run-detail/RunDetail";
import { useAddressSync } from "../shared/addressSync";
import { useResource } from "../shared/resource";
import { runsAddressOf, runsPlaceOf, type RunsPlace } from "./address";
import { RunsView, type RunsViewProps } from "./RunsView";
import { rowAddress } from "./runsWords";
import {
  appendPage,
  applyRunsEvent,
  freshAfter,
  goneIds,
  hasFilters,
  heldSelection,
  initialLocal,
  modelOf,
  runsReducer,
  withoutRuns,
  type RunsAction,
  type RunsModel,
} from "./runsModel";

// S-08 as a container: loads a page of runs for the query, follows the live feed, and keeps what is
// picked, filtered and sorted. All the looks are in RunsView.

export interface RunsProps {
  api: RunsApi;
  /** The time of the data, from the clock the app uses. */
  now: () => string;
  /** Go to an address of this app: "/research/runs/r_67341871", "/research/alphas". */
  onNavigate: (address: string) => void;
  /** The filters, sort and page of the address (`/research/runs?alpha=mom_demo&page=2`). A change of them (Back, a link)
   * moves the list; a change made in the list is written back through `onNavigate`. */
  place?: RunsPlace;
  /** How often the list is read again while the app is picking runs, so a picked run that was deleted
   * elsewhere is noticed. */
  selectRefreshMs?: number;
  /** The period of the address (Research's period filter), drawn in the header. */
  periodFilter?: RunsViewProps["periodFilter"];
}

export const SELECT_REFRESH_MS = 30_000;
/** A list with a run going is read again this often: the progress and the end of a run show (Spec 16 section 18.8). */
export const RUNNING_REREAD_MS = 10_000;
/** A list with nothing going is read again this often: a run started elsewhere shows, marked New. */
export const IDLE_REREAD_MS = 15_000;

const emptyPage: RunsContent["page"] = { total: 0, page: 1, page_size: 0, items: [] };

/** The actions that ask the server for another page of the list. */
const RELOADS = new Set<RunsAction["type"]>(["filter", "clearFilters", "sortColumn", "sortBy", "page", "pageSize", "restore"]);

export function Runs({ api, now, onNavigate, place, selectRefreshMs = SELECT_REFRESH_MS, periodFilter }: RunsProps) {
  const device = useDevice();
  const { platform, widthClass } = device;
  const limit = limitFor(device);
  const [local, dispatch] = useReducer(runsReducer, undefined, () => initialLocal(place ?? {}));
  const picking = platform === "app" && local.selecting;
  // The list as the last load left it: what a refresh is compared with.
  const lastLoaded = useRef<RunsContent | null>(null);
  // The New and Updated marks since the list was opened.
  const marks = useRef<RunsModel["fresh"]>({});
  const load = (signal: AbortSignal): Promise<RunsModel> =>
    // A refresh loads every page the app's list shows, so the rows it scrolled to stay.
    Promise.all([
      Promise.all(Array.from({ length: local.pages }, (_, index) => api.list({ ...local.query, page: local.query.page + index }, signal))),
      api.alphas(signal),
    ]).then(([pages, alphas]) => {
      const [first, ...later] = pages;
      const model = later.reduce(appendPage, modelOf({ page: first ?? emptyPage, filters: local.query.filters, sort: local.query.sort, alphas }));
      // A picked run that this answer no longer lists is dropped from the pick, and the list says so.
      const ids = signal.aborted ? [] : goneIds(local.selected, lastLoaded.current, model.view);
      if (signal.aborted) {
        return model;
      }
      marks.current = freshAfter(lastLoaded.current, model.view, marks.current);
      lastLoaded.current = model.view;
      if (ids.length > 0) {
        dispatch({ type: "gone", ids });
      }
      return { ...model, fresh: marks.current };
    });
  const [going, setGoing] = useState(false);
  const resource = useResource<RunsModel>(
    load,
    {
      now,
      // A list that is empty for its period is not an empty store: the page says how many runs the store holds.
      isEmpty: (model) => model.view.page.total === 0 && !hasFilters(model.view.filters) && !(storeTotalOf(model.view.page) ?? 0),
      refreshMs: going ? RUNNING_REREAD_MS : picking ? selectRefreshMs : IDLE_REREAD_MS,
    },
  );
  const { patch, refresh } = resource;
  const running = resource.state.data?.view.page.items.some((run) => run.state === "running") ?? false;
  useEffect(() => setGoing(running), [running]);


  const onEvent = useEffectEvent((event: RunsEvent) => {
    if (resource.state.status === "empty" && event.type === "created") {
      refresh();
      return;
    }
    patch((model) => applyRunsEvent(model, event));
  });
  useEffect(() => api.subscribe((event) => onEvent(event)), [api]);

  // A change of the query and the reload it needs are one update, so the load reads the new query.
  const act = (action: RunsAction) => {
    dispatch(action);
    if (RELOADS.has(action.type)) {
      refresh();
    }
  };

  useAddressSync(
    runsAddressOf(local.query),
    place ? runsAddressOf(place) : undefined,
    onNavigate,
    (address) => act({ type: "restore", place: runsPlaceOf(new URLSearchParams(address.split("?")[1] ?? "")) }),
  );

  const showMore = () => {
    const shown = resource.state.data?.view.page;
    if (!shown) {
      return;
    }
    dispatch({ type: "moreStarted" });
    api.list({ ...local.query, page: shown.page + 1 }).then(
      (page) => {
        patch((model) => appendPage(model, page));
        dispatch({ type: "moreDone" });
      },
      () => dispatch({ type: "moreFailed" }),
    );
  };

  const deleting = useRef(false);
  const confirmDelete = () => {
    // A second press while the first is on its way sends nothing.
    if (deleting.current) {
      return;
    }
    deleting.current = true;
    const ids = local.deleteIds ?? local.selected;
    dispatch({ type: "deleting" });
    api.remove(ids).then(
      () => {
        deleting.current = false;
        dispatch({ type: "deleted", ids });
        patch((model) => withoutRuns(model, ids));
        refresh();
      },
      () => {
        deleting.current = false;
        dispatch({ type: "cancelDelete" });
        refresh();
      },
    );
  };

  const compare = () => {
    const ids = heldSelection(local.selected, limit);
    // Compare opens in its own screen; coming back, the list is a normal list again.
    if (platform === "app") {
      dispatch({ type: "endSelect" });
    }
    onNavigate(compareAddressOf(ids));
  };

  const open = (id: string) => {
    if (platform === "app" && widthClass !== "phone") {
      dispatch({ type: "open", id });
    } else {
      const row = resource.state.data?.view.page.items.find((run) => run.id === id);
      onNavigate(row ? rowAddress(row) : `/research/runs/${id}`);
    }
  };

  const state: ScreenState<RunsContent> = { ...resource.state, data: resource.state.data?.view ?? null };
  return (
    <RunsView
      state={state}
      periodFilter={periodFilter}
      fresh={resource.state.data?.fresh ?? {}}
      selected={local.selected}
      selecting={local.selecting}
      dropped={local.dropped}
      openId={local.openId}
      {...(local.openId ? { detail: <RunDetail key={local.openId} api={api} id={local.openId} now={now} onNavigate={onNavigate} /> } : {})}
      confirmDelete={local.confirmDelete}
      deleting={local.deleting}
      loadingMore={local.loadingMore}
      moreFailed={local.moreFailed}
      filtersOpen={local.filtersOpen}
      asked={local.query}
      onToggleFilters={() => dispatch({ type: "toggleFilters" })}
      onFilter={(filters) => act({ type: "filter", filters })}
      onClearFilters={() => act({ type: "clearFilters" })}
      onSortColumn={(key) => act({ type: "sortColumn", key })}
      onSortBy={(sort) => act({ type: "sortBy", sort })}
      onPage={(page) => act({ type: "page", page })}
      onPageSize={(size) => act({ type: "pageSize", size })}
      onMore={showMore}
      onToggle={(id) => dispatch({ type: "toggle", id, limit })}
      onClearSelection={() => dispatch({ type: "clearSelection" })}
      onStartSelect={() => dispatch({ type: "startSelect" })}
      onEndSelect={() => dispatch({ type: "endSelect" })}
      onDismissNote={() => dispatch({ type: "dismissNote" })}
      onCompare={compare}
      onAskDelete={() => dispatch({ type: "askDelete" })}
      onAskDeleteOf={(id) => dispatch({ type: "askDeleteOf", id })}
      deleteIds={local.deleteIds}
      onConfirmDelete={confirmDelete}
      onCancelDelete={() => dispatch({ type: "cancelDelete" })}
      onOpen={open}
      onRetry={resource.retry}
      onAddress={onNavigate}
    />
  );
}
