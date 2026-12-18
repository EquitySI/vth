import { useEffect, useState } from "react";
import type { AlphasApi } from "../../design/contract/alphas";
import type { MarketSymbols, UniverseApi } from "../../design/contract/universe";
import { useResource } from "../shared/resource";
import { AlphaDetailView } from "./AlphaDetailView";

// S-05 as a container: loads one alpha with its source, latest backtest and runs. The dialog, the screen and
// the tablet's pane are all this component; AlphaDetailView picks the form from the device.

export interface AlphaDetailProps {
  api: Pick<AlphasApi, "show">;
  name: string;
  universe: Pick<UniverseApi, "markets">;
  /** The time of the data, from the clock the app uses. */
  now: () => string;
  inPool?: boolean;
  /** Close the dialog (PC), or go back to the library (phone). */
  onClose: () => void;
  onTogglePool?: () => void;
  /** Go to an address of this app: "/research/runs/r_67341871", "/research/alphas/mom_demo". */
  onNavigate: (address: string) => void;
}

export function AlphaDetail({ api, name, universe, now, inPool = false, onClose, onTogglePool, onNavigate }: AlphaDetailProps) {
  const resource = useResource((signal) => api.show(name, signal), {
    now,
    isEmpty: (detail) => detail.latest === null && detail.runs.length === 0,
  });
  // The lists of the markets are read only for an alpha with a universe: one over `instruments` has none to count.
  const [markets, setMarkets] = useState<readonly MarketSymbols[] | undefined>(undefined);
  const wanted = (resource.state.data?.universe ?? null) !== null;
  useEffect(() => {
    if (!wanted) {
      return undefined;
    }
    const controller = new AbortController();
    universe.markets(controller.signal).then(
      (loaded) => {
        if (!controller.signal.aborted) {
          setMarkets(loaded);
        }
      },
      // The data card then shows no symbol count and no missing symbols; the rest of the alpha is whole.
      () => undefined,
    );
    return () => controller.abort();
  }, [wanted, universe]);
  return (
    <AlphaDetailView
      markets={markets}
      name={name}
      state={resource.state}
      inPool={inPool}
      onClose={onClose}
      onTogglePool={onTogglePool ?? (() => undefined)}
      onRetry={resource.retry}
      onAddress={onNavigate}
    />
  );
}
