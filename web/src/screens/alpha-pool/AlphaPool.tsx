import { useEffect, useEffectEvent, useReducer, useRef, type ReactNode } from "react";
import type { PoolApi, PoolEvent, PoolView } from "../../design/contract/alphas";
import type { ScreenState } from "../../design/contract/common";
import { useResource } from "../shared/resource";
import { AlphaPoolView } from "./AlphaPoolView";
import { applyPoolEvent, initialPoolLocal, modelOf, poolReducer, type PoolModel } from "./poolModel";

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
  /** What goes under the pool's own blocks, from the pool that was read: the weighted pool, as built. */
  extra?: (view: PoolView) => ReactNode;
}

export function AlphaPool({ api, names, now, onAdd, onRemove, onOpenAlpha, onLibrary, extra }: AlphaPoolProps) {
  const [local, dispatch] = useReducer(poolReducer, undefined, initialPoolLocal);
  const key = names.join("\n");
  const resource = useResource<PoolModel>((signal) => api.pool(names, signal).then(modelOf), {
    now,
    isEmpty: (model) => model.view.alphas.length === 0,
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
      {...(extra ? { extra } : {})}
    />
  );
}
