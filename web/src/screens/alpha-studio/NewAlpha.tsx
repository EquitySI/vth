import { useEffect, useReducer, useState } from "react";
import type { StudioApi } from "../../design/contract/alphas";
import type { MarketSymbols, UniverseApi } from "../../design/contract/universe";
import { startUpdating } from "../../design/primitives/updating";
import { toErrorView, useResource } from "../shared/resource";
import { NewAlphaView, type NewAlphaContent, type NewAlphaPreview } from "./NewAlphaView";
import { canCreate, initialNewAlphaLocal, newAlphaReducer, pickedTemplate, previewName, symbolCount } from "./newAlphaModel";

// New alpha as a container: loads the templates and the names that exist, and creates the file; the
// Studio of the new alpha opens when it is made. The markets list loads on its own: it asks the broker's
// site, so with no network it fails late, and the templates must not wait for it. All the looks are in NewAlphaView.

const NO_MARKETS: MarketSymbols[] = [];

export interface NewAlphaProps {
  api: Pick<StudioApi, "templates" | "names" | "create" | "preview">;
  universe: Pick<UniverseApi, "markets">;
  /** The time of the data, from the clock the app uses. */
  now: () => string;
  /** Go to an address of this app: "/alphas", "/alphas/gap_fade". */
  onNavigate: (address: string) => void;
}

export function NewAlpha({ api, universe, now, onNavigate }: NewAlphaProps) {
  const [local, dispatch] = useReducer(newAlphaReducer, undefined, () => initialNewAlphaLocal());
  const resource = useResource<NewAlphaContent>(
    (signal) => Promise.all([api.templates(signal), api.names(signal)]).then(([templates, names]) => ({ templates, names })),
    { now },
  );
  const markets = useResource<MarketSymbols[]>((signal) => universe.markets(signal), { now });
  const data = resource.state.data;
  const known = markets.state.data ?? NO_MARKETS;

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
      (made) => onNavigate(`/alphas/${encodeURIComponent(made.name)}`),
      (error: unknown) => dispatch({ type: "failed", error: toErrorView(error) }),
    );
  };

  return (
    <NewAlphaView
      state={resource.state}
      markets={markets.state}
      local={local}
      preview={preview}
      onName={(value) => dispatch({ type: "name", value })}
      onTemplate={(value) => dispatch({ type: "template", value })}
      onUniverse={(value) => dispatch({ type: "universe", value })}
      onAddress={onNavigate}
      onCreate={create}
      onCancel={() => onNavigate("/alphas")}
      onRetry={resource.retry}
      onRetryMarkets={markets.retry}
    />
  );
}
