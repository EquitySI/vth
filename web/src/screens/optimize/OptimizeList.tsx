import { useEffect, useReducer, useRef, useState } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { OptimizeApi } from "../../design/contract/optimize";
import { Screen, Skeleton } from "../../design/primitives";
import type { PeriodFilter } from "../research-home/periodLists";
import { useAddressSync } from "../shared/addressSync";
import { OptimizerMethods } from "../shared/PluginInstalls";
import { useResource } from "../shared/resource";
import { alphaOptimizeAddress, listAddressOf, listQueryOf } from "./address";
import { freshRows, initialListLocal, listReducer, type ListAction, type ListModel } from "./list";
import { OptimizeListView, type OptimizeListViewProps } from "./OptimizeListView";
import type { OptimizeListApi, OptimizeListQuery, OptimizeRunRow } from "./types";

// The Optimize tab of Research as a container: reads the list for the period, filters, sort and page of the address,
// reads it again every 10 s while a row of it runs (a row that is new or changed is marked), and keeps the "New
// optimize" question. All the looks are in OptimizeListView.

/** A list with a running optimization is read again this often. */
export const LIST_REREAD_MS = 10_000;

export interface OptimizeListProps {
  api: OptimizeListApi;
  now: () => string;
  /** The filters, sort and page of the address. */
  query: OptimizeListQuery;
  /** The period keys of the address (`period=30d`), kept on every address the list writes. */
  periodSearch?: string | undefined;
  /** The period control and the words for a period with no optimization. */
  periodFilter?: PeriodFilter | undefined;
  /** Go to an address of the app. `replace` keeps the history as it is: a filter is not a place to go back to. */
  onNavigate: (address: string, options?: { replace?: boolean | undefined }) => void;
  /** The period as a chip of the bar, with what removing it does. */
  periodChip?: OptimizeListViewProps["periodChip"];
}

const RELOADS = new Set<ListAction["type"]>(["filter", "sortColumn", "sortBy", "page", "pageSize", "restore"]);

export function OptimizeList({ api, now, query, periodSearch = "", periodFilter, onNavigate, periodChip }: OptimizeListProps) {
  const [local, dispatch] = useReducer(listReducer, query, initialListLocal);
  const [newAlpha, setNewAlpha] = useState("");
  const [going, setGoing] = useState(false);
  // The rows of the last answer, to mark the ones that are new or changed when the list is read again.
  const seen = useRef<OptimizeRunRow[] | null>(null);
  const resource = useResource<ListModel>(
    async (signal) => {
      const [page, alphas] = await Promise.all([api.list(local.query, signal), api.alphas(signal).catch(() => [])]);
      const fresh = seen.current === null ? {} : freshRows(seen.current, page.items);
      seen.current = page.items;
      setGoing(page.items.some((row) => row.state === "running"));
      return { page, alphas, fresh };
    },
    { now, isEmpty: (model) => model.page.alphas.length === 0 && (model.page.store_total ?? 0) === 0, ...(going ? { refreshMs: LIST_REREAD_MS } : {}) },
  );
  const { refresh } = resource;

  const act = (action: ListAction) => {
    dispatch(action);
    if (RELOADS.has(action.type)) {
      // Another page or filter is another list: nothing on it is marked as new.
      seen.current = null;
      refresh();
    }
  };
  useAddressSync(
    listAddressOf(local.query, periodSearch),
    listAddressOf(query, periodSearch),
    (address) => onNavigate(address, { replace: true }),
    (address) => act({ type: "restore", query: listQueryOf(new URLSearchParams(address.split("?")[1] ?? "")) }),
  );

  const state: ScreenState<ListModel> = resource.state;
  return (
    <OptimizeListView
      state={state}
      query={local.query}
      askingNew={local.askingNew}
      newAlpha={newAlpha}
      periodFilter={periodFilter}
      periodChip={periodChip}
      onFilter={(change) => act({ type: "filter", change })}
      onSortColumn={(key) => act({ type: "sortColumn", key })}
      onSortBy={(key, asc) => act({ type: "sortBy", key, asc })}
      onPage={(page) => act({ type: "page", page })}
      onPageSize={(size) => act({ type: "pageSize", size })}
      onAskNew={() => dispatch({ type: "askNew" })}
      onNewAlpha={setNewAlpha}
      onCancelNew={() => dispatch({ type: "cancelNew" })}
      onRetry={resource.retry}
      onOpen={onNavigate}
      plugins={<OptimizerMethods />}
    />
  );
}

export interface NewOptimizeRedirectProps {
  api: Pick<OptimizeApi, "show">;
  alpha: string | null;
  from: string | null;
  /** Go there in place of this address. */
  onNavigate: (address: string) => void;
}

/** The old form address `/research/optimize/new`: an optimization starts in its alpha's Optimize tab. `?from=` with no
 * alpha reads that optimization for its alpha; with neither, or a `from` that cannot be read, the list asks which alpha. */
export function NewOptimizeRedirect({ api, alpha, from, onNavigate }: NewOptimizeRedirectProps) {
  // The page above draws again every second (its clock): the address is read once, not on every draw.
  const go = useRef(onNavigate);
  go.current = onNavigate;
  useEffect(() => {
    const onNavigate = (address: string) => go.current(address);
    if (alpha) {
      onNavigate(alphaOptimizeAddress(alpha, from));
      return undefined;
    }
    if (!from) {
      onNavigate("/research/optimize");
      return undefined;
    }
    const controller = new AbortController();
    api.show(from, controller.signal).then(
      (view) => {
        if (!controller.signal.aborted) {
          onNavigate(alphaOptimizeAddress(view.alpha, from));
        }
      },
      () => {
        if (!controller.signal.aborted) {
          onNavigate("/research/optimize");
        }
      },
    );
    return () => controller.abort();
  }, [api, alpha, from]);
  return (
    <Screen title="New optimize" subtitle="Opening the Optimize tab of the alpha">
      <Skeleton label="Opening the Optimize tab of the alpha" shape="rows" rows={2} />
    </Screen>
  );
}
