import { useEffect, useRef, useState } from "react";
import { apiError } from "../../design/contract/common";
import type { UniverseApi } from "../../design/contract/universe";
import { toErrorView, useResource } from "../shared/resource";
import { datasetsOf, initialEdit, type ListEdit, type SymbolListData } from "./model";
import { SymbolListView } from "./SymbolListView";

// The container of S-48 (Spec 16 section 18.44): loads the market of the address and the state of its datasets, searches the
// broker's symbols, and replaces or resets the list. Each change is one command and its answer is the market as it now is.

export interface SymbolListProps {
  api: UniverseApi;
  /** `data list --all`: the state of every dataset; `null` when it did not answer. */
  states: (signal: AbortSignal) => Promise<{ id: string; state: string }[] | null>;
  now: () => string;
  market: string;
  /** The search of the list: `q` of the address (Spec 16 section 13.2). */
  search: string;
  onSearch: (text: string) => void;
  navigate: (address: string) => void;
  /** Refresh a dataset of the market by its list (`data refresh ID`); resolves when the job ends. */
  onRefresh: (dataset: string) => Promise<void>;
}

export function SymbolList({ api, states, now, market: id, search, onSearch, navigate, onRefresh }: SymbolListProps) {
  const load = async (signal: AbortSignal): Promise<SymbolListData> => {
    const [markets, rows] = await Promise.all([api.markets(signal), states(signal)]);
    const found = markets.find((item) => item.id === id);
    if (!found) {
      throw apiError("NOT_FOUND", `no market ${id}`, { command: "data markets list" });
    }
    return { market: found, datasets: datasetsOf(found, rows) };
  };
  const resource = useResource(load, { now });
  const [edit, setEdit] = useState<ListEdit>(initialEdit);
  const out = useRef(false);
  const change = (part: Partial<ListEdit>) => setEdit((held) => ({ ...held, ...part }));
  const { query } = edit.adding;

  useEffect(() => {
    if (query.trim() === "") {
      return;
    }
    const controller = new AbortController();
    api.find(id, query, controller.signal).then(
      (found) => setEdit((held) => (held.adding.query === query ? { ...held, adding: { query, found } } : held)),
      (error: unknown) => {
        if (!controller.signal.aborted) {
          setEdit((held) => ({ ...held, adding: { query, found: [] }, error: toErrorView(error).message }));
        }
      },
    );
    return () => controller.abort();
  }, [api, id, query]);

  // One change at a time: a second press while one is out does nothing.
  const send = (call: () => Promise<unknown>, done: (answer: unknown) => void) => {
    if (out.current) {
      return Promise.resolve();
    }
    out.current = true;
    change({ busy: true, error: null });
    return call().then(
      (answer) => {
        out.current = false;
        done(answer);
        change({ busy: false, picked: [], resetting: false });
      },
      (error: unknown) => {
        out.current = false;
        change({ busy: false, error: toErrorView(error).message });
      },
    );
  };
  const market = resource.state.data?.market;
  const symbols = market?.symbols.map((entry) => entry.symbol) ?? [];
  const takeMarket = (answer: unknown) => resource.patch((data) => ({ ...data, market: answer as typeof data.market }));

  return (
    <SymbolListView
      id={id}
      state={resource.state}
      edit={{ ...edit, search }}
      onBack={() => navigate("/research/datasets")}
      onRetry={resource.retry}
      onSearch={onSearch}
      onPick={(symbol) =>
        setEdit((held) => ({
          ...held,
          picked: held.picked.includes(symbol) ? held.picked.filter((item) => item !== symbol) : [...held.picked, symbol],
        }))
      }
      onRemove={() => send(() => api.setList(id, symbols.filter((symbol) => !edit.picked.includes(symbol))), takeMarket)}
      onFind={(text) => setEdit((held) => (held.adding.query === text ? held : { ...held, adding: { query: text, found: null } }))}
      onAdd={(symbol) => send(() => api.setList(id, [...symbols, symbol]), takeMarket)}
      onAddBack={(symbol) => send(() => api.setList(id, [...symbols, symbol]), takeMarket)}
      onResetAsk={() => change({ resetting: true, error: null })}
      onResetConfirm={() => send(() => api.resetList(id), takeMarket)}
      onResetClose={() => change({ resetting: false, error: null })}
      onDownload={(dataset) => navigate(`/research/datasets?q=${encodeURIComponent(dataset)}`)}
      onRefresh={(dataset) =>
        send(
          () => onRefresh(dataset),
          () => resource.refresh(),
        )
      }
    />
  );
}
