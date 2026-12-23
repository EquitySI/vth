import { useEffect, useMemo, useReducer, useState } from "react";
import type { StudioApi } from "../../design/contract/alphas";
import type { ScreenState } from "../../design/contract/common";
import type { MarketSymbols, UniverseApi } from "../../design/contract/universe";
import { startUpdating } from "../../design/primitives/updating";
import { pageAddress } from "../alpha-detail/pageModel";
import { toErrorView, useResource } from "../shared/resource";
import { readLocalMarkets } from "./client";
import { exclusive, mergeMarkets } from "./localData";
import { NewAlphaView, type NewAlphaContent, type NewAlphaPreview } from "./NewAlphaView";
import { canCreate, initialNewAlphaLocal, newAlphaReducer, pickedTemplate, previewName, symbolCount } from "./newAlphaModel";

// New alpha as a container: loads the templates and the names that exist, and creates the file; the
// page of the new alpha opens on its Results when it is made. The markets list loads on its own: it asks the broker's
// site, so with no network it fails late, and neither the templates nor the Data section wait for it: Data starts from the
// datasets of this PC, and the markets list adds its entries when it arrives. All the looks are in NewAlphaView.

const NO_MARKETS: MarketSymbols[] = [];

export interface NewAlphaProps {
  api: Pick<StudioApi, "templates" | "names" | "create" | "preview">;
  universe: Pick<UniverseApi, "markets">;
  /** The markets the datasets of this PC make, which Data offers first; a read that fails offers none. */
  localMarkets?: (signal: AbortSignal) => Promise<MarketSymbols[]>;
  /** The time of the data, from the clock the app uses. */
  now: () => string;
  /** Go to an address of this app: "/research/alphas", "/research/alphas/gap_fade". */
  onNavigate: (address: string) => void;
}

export function NewAlpha({ api, universe, localMarkets: readLocal = readLocalMarkets, now, onNavigate }: NewAlphaProps) {
  const [local, dispatch] = useReducer(newAlphaReducer, undefined, () => initialNewAlphaLocal());
  const resource = useResource<NewAlphaContent>(
    (signal) => Promise.all([api.templates(signal), api.names(signal)]).then(([templates, names]) => ({ templates, names })),
    { now },
  );
  const markets = useResource<MarketSymbols[]>((signal) => universe.markets(signal), { now });
  const datasets = useResource<MarketSymbols[]>((signal) => readLocal(signal), { now });
  const data = resource.state.data;
  const known = useMemo(() => mergeMarkets(datasets.state.data ?? NO_MARKETS, markets.state.data), [datasets.state.data, markets.state.data]);
  // What Data shows: the markets of the datasets and of the list together, in the list's state (its failure and its wait are its own).
  const shown: ScreenState<MarketSymbols[]> = { ...markets.state, data: markets.state.data !== null || known.length > 0 ? known : null };

  // The file the template writes, read with `alphas new --show` for the name and the data chosen so far. The old file stays on the
  // page while a new one is on its way, and "Updating" says so.
  const [preview, setPreview] = useState<NewAlphaPreview>({ code: null, error: null });
  const [reading, setReading] = useState(false);
  const picked = data ? pickedTemplate(data.templates, local) : null;
  const asked = data && picked ? { name: previewName(local.name, data.names), template: picked.id, chosen: symbolCount(local.universe, known) > 0 } : null;
  const universeKey = JSON.stringify(local.universe);
  useEffect(() => {
    if (!asked) {
      return undefined;
    }
    const controller = new AbortController();
    const timer = setTimeout(() => {
      setReading(true);
      api.preview(asked.name, asked.template, asked.chosen ? local.universe : null, controller.signal).then(
        (code) => {
          if (!controller.signal.aborted) {
            setPreview({ code, error: null });
            setReading(false);
          }
        },
        (error: unknown) => {
          if (!controller.signal.aborted) {
            setPreview((held) => ({ code: held.code, error: toErrorView(error) }));
            setReading(false);
          }
        },
      );
    }, 250);
    return () => {
      controller.abort();
      clearTimeout(timer);
      setReading(false);
    };
  }, [api, asked?.name, asked?.template, asked?.chosen, universeKey]); // eslint-disable-line react-hooks/exhaustive-deps
  const stale = reading && preview.code !== null;
  useEffect(() => (stale ? startUpdating() : undefined), [stale]);

  const create = () => {
    const template = data ? pickedTemplate(data.templates, local) : null;
    if (!data || !template || !canCreate(local, data.names, known)) {
      return;
    }
    dispatch({ type: "creating" });
    // One press makes one file: the button is busy and a second press while it is out does nothing.
    if (local.creating) {
      return;
    }
    api.create({ name: local.name, template: template.id, universe: local.universe }).then(
      (made) => onNavigate(pageAddress(made.name, "results")),
      (error: unknown) => dispatch({ type: "failed", error: toErrorView(error) }),
    );
  };

  return (
    <NewAlphaView
      state={resource.state}
      markets={shown}
      local={local}
      preview={preview}
      onName={(value) => dispatch({ type: "name", value })}
      onTemplate={(value) => dispatch({ type: "template", value })}
      onUniverse={(value) => dispatch({ type: "universe", value: exclusive(value, local.universe) })}
      onAddress={onNavigate}
      onCreate={create}
      onCancel={() => onNavigate("/research/alphas")}
      onRetry={resource.retry}
      onRetryMarkets={markets.retry}
    />
  );
}
