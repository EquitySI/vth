import { useEffect, useEffectEvent, useReducer, useRef } from "react";
import type { PoolApi, PoolEvent, PoolView } from "../../design/contract/alphas";
import type { ScreenState } from "../../design/contract/common";
import { useResource } from "../shared/resource";
import { AlphaPoolView } from "./AlphaPoolView";
import { applyPoolEvent, changedMembers, initialPoolLocal, modelOf, poolReducer, type PoolModel } from "./poolModel";

// S-06 as a container: asks for the pool of the ticked alphas, follows the live feed while it is open, and
// asks again (keeping what is drawn, marked as updating) when an alpha is added or removed.

export interface AlphaPoolProps {
  api: PoolApi;
  /** The alphas ticked in the Library. */
  names: readonly string[];
  /** The time of the data, from the clock the app uses. */
  now: () => string;
  onAdd: (name: string) => void;
  onRemove: (name: string) => void;
  onOpenAlpha: (name: string) => void;
  onLibrary: () => void;
}

/** The pool is read again this often while it is open: the PC pushes no events, so a member's new backtest shows by itself. */
export const POOL_REREAD_MS = 30_000;

export function AlphaPool({ api, names, now, onAdd, onRemove, onOpenAlpha, onLibrary }: AlphaPoolProps) {
  const [local, dispatch] = useReducer(poolReducer, undefined, initialPoolLocal);
  const key = names.join("\n");
  // The last read and its marks: what the next read of the same members is compared with.
  const last = useRef<PoolModel | null>(null);
  const load = async (signal: AbortSignal): Promise<PoolModel> => {
    const view = await api.pool(names, signal);
    if (signal.aborted) {
      return modelOf(view);
    }
    last.current = last.current ? applyPoolEvent(last.current, { type: "recomputed", view, changed: changedMembers(last.current.view, view) }) : modelOf(view);
    return last.current;
  };
  const resource = useResource<PoolModel>(load, {
    now,
    isEmpty: (model) => model.view.alphas.length === 0,
    ...(names.length > 0 ? { refreshMs: POOL_REREAD_MS } : {}),
  });
  const { patch, refresh } = resource;

  // The pool of other names is another answer: ask again, and draw the first suggestions again.
  const first = useRef(key);
  useEffect(() => {
    if (first.current !== key) {
      first.current = key;
      dispatch({ type: "resetSuggestions" });
      refresh();
    }
  }, [key, refresh]);

  const onEvent = useEffectEvent((event: PoolEvent) => patch((model) => applyPoolEvent(model, event)));
  useEffect(() => api.subscribe(key === "" ? [] : key.split("\n"), (event) => onEvent(event)), [api, key]);

  const state: ScreenState<PoolView> = { ...resource.state, data: resource.state.data?.view ?? null };
  return (
    <AlphaPoolView
      names={names}
      state={state}
      fresh={resource.state.data?.fresh ?? {}}
      suggestionLimit={local.suggestionLimit}
      onMoreSuggestions={() => dispatch({ type: "moreSuggestions" })}
      onAdd={onAdd}
      onRemove={onRemove}
      onOpenAlpha={onOpenAlpha}
      onLibrary={onLibrary}
      onRetry={resource.retry}
    />
  );
}
