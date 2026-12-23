import { useEffect, useEffectEvent, useReducer, useRef } from "react";
import type { AlphasApi, AlphasEvent, LibraryView, PoolApi } from "../../design/contract/alphas";
import type { ScreenState } from "../../design/contract/common";
import type { Period } from "../../design/contract/researchHome";
import type { UniverseApi } from "../../design/contract/universe";
import { samePeriod, useDevice } from "../../design/primitives";
import { AlphaDetail } from "../alpha-detail/AlphaDetail";
import { AlphaPool } from "../alpha-pool/AlphaPool";
import { useAddressSync } from "../shared/addressSync";
import { useResource } from "../shared/resource";
import { alphasAddressOf, alphasPlaceOf, type AlphasPlace } from "./address";
import { AlphasView } from "./AlphasView";
import { alphasReducer, applyAlphasEvent, freshAfter, initialAlphasModel, modelOf, withAutoEval, type AlphasAction, type LibraryModel } from "./alphasModel";

// S-04 as a container: loads the library, follows the live feed, and keeps what is searched, sorted, ticked
// and open. The alpha that is open is S-05 (a dialog on the PC, the pane beside the list on a tablet; a phone
// goes to its own screen), and the Pool tab is S-06. All the looks are in AlphasView.

export interface AlphasProps {
  api: AlphasApi;
  poolApi: PoolApi;
  universe: Pick<UniverseApi, "markets">;
  /** The time of the data, from the clock the app uses. */
  now: () => string;
  /** Go to an address of this app: "/research/alphas/mom_demo", "/research/runs?alpha=mom_demo". */
  onNavigate: (address: string) => void;
  /** The view the address names (see address.ts). A change of it, by Back or a link, moves the screen; a
   * change made on the screen is written back through `onNavigate`. */
  place?: AlphasPlace;
  /** The alpha to show first where the address is the alpha's own (`/research/alphas/:name` on a tablet). */
  open?: string;
}

/** The library is read again this often while it is open: the PC pushes no events, so a backtest that finished or a file
 * that changed shows by itself (Spec 16 section 17.6, a timed re-read), marked New or Updated. */
export const LIBRARY_REREAD_MS = 15_000;

const sameWindow = (a: Period | undefined, b: Period | undefined) => a === b || (a !== undefined && b !== undefined && samePeriod(a, b));

export function Alphas({ api, universe, poolApi, now, onNavigate, place, open: opening }: AlphasProps) {
  const { platform, widthClass } = useDevice();
  const [model, dispatch] = useReducer(alphasReducer, undefined, () => initialAlphasModel(place ?? { open: opening ?? null }));
  // The last read and its marks: what the next read of the same period is compared with.
  const last = useRef<{ period: Period | undefined; model: LibraryModel } | null>(null);
  const load = async (signal: AbortSignal): Promise<LibraryModel> => {
    const period = model.period;
    const loaded = modelOf(await api.library(signal, period));
    if (signal.aborted) {
      return loaded;
    }
    const before = last.current;
    if (before !== null) {
      loaded.fresh = sameWindow(before.period, period) ? freshAfter(before.model.view, loaded.view, before.model.fresh) : before.model.fresh;
    }
    last.current = { period, model: loaded };
    return loaded;
  };
  const resource = useResource<LibraryModel>(load, {
    now,
    isEmpty: (loaded) => loaded.view.items.length === 0,
    refreshMs: LIBRARY_REREAD_MS,
  });
  const { patch, refresh } = resource;

  const onEvent = useEffectEvent((event: AlphasEvent) => {
    if (resource.state.status === "empty" && event.type === "added") {
      refresh();
      return;
    }
    patch((loaded) => applyAlphasEvent(loaded, event));
  });
  useEffect(() => api.subscribe((event) => onEvent(event)), [api]);

  const setAutoEval = (enabled: boolean) => {
    dispatch({ type: "autoEvalStarted" });
    api.setAutoEval(enabled).then(
      (answer) => {
        patch((loaded) => withAutoEval(loaded, answer.enabled));
        dispatch({ type: "autoEvalDone" });
      },
      (error: unknown) => dispatch({ type: "autoEvalFailed", message: error instanceof Error ? error.message : "Cannot reach the PC." }),
    );
  };

  const open = (name: string) => {
    if (platform === "app" && widthClass === "tablet") {
      dispatch({ type: "open", name });
    } else {
      onNavigate(`/research/alphas/${encodeURIComponent(name)}`);
    }
  };

  useAddressSync(
    alphasAddressOf(model),
    place ? alphasAddressOf(place) : undefined,
    onNavigate,
    (address) => {
      const next = alphasPlaceOf(new URLSearchParams(address.split("?")[1] ?? ""));
      dispatch({ type: "restore", place: next });
      // Another period holds other runs: the rows are read again, with the period the address names.
      if (!samePeriod(next.period, model.period)) {
        refresh();
      }
    },
  );

  const act = (action: AlphasAction) => dispatch(action);
  const state: ScreenState<LibraryView> = { ...resource.state, data: resource.state.data?.view ?? null };
  const opened = model.open;
  return (
    <AlphasView
      state={state}
      model={model}
      fresh={resource.state.data?.fresh ?? {}}
      {...(opened && platform === "app"
        ? {
            detail: (
              <AlphaDetail
                key={opened}
                api={api}
                universe={universe}
                name={opened}
                now={now}
                onClose={() => act({ type: "close" })}
                onNavigate={onNavigate}
              />
            ),
          }
        : {})}
      {...(model.tab === "pool"
        ? {
            pool: (
              <AlphaPool
                api={poolApi}
                names={model.pool}
                now={now}
                onAdd={(name) => act({ type: "addToPool", name })}
                onRemove={(name) => act({ type: "removeFromPool", name })}
                onOpenAlpha={open}
                onLibrary={() => act({ type: "tab", tab: "library" })}
              />
            ),
          }
        : {})}
      onQuery={(value) => act({ type: "query", value })}
      onSortColumn={(key) => act({ type: "sortColumn", key })}
      onSortBy={(sort) => act({ type: "sortBy", sort })}
      onMore={() => act({ type: "more" })}
      onTogglePool={(name) => act({ type: "togglePool", name })}
      onFilter={(filters) => act({ type: "filter", ...filters })}
      onClearFilters={() => act({ type: "clearFilters" })}
      onPage={(page) => act({ type: "page", page })}
      onPageSize={(size) => act({ type: "pageSize", size })}
      onClearPool={() => act({ type: "clearPool" })}
      onTab={(tab) => act({ type: "tab", tab })}
      onOpen={open}
      onAutoEval={setAutoEval}
      onRetry={resource.retry}
      onAddress={onNavigate}
    />
  );
}
