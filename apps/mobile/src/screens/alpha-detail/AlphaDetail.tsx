import type { ResearchApi } from "../../api/research";
import { useResource } from "../shared/resource";
import { nowIso, useActive, useRefreshOnReturn } from "../runs/useResearch";
import { AlphaDetailView } from "./AlphaDetailView";

// S-05 as a container: loads one alpha with its source, latest backtest and runs. The tablet's pane and the phone's
// own screen are both this component.

export interface AlphaDetailProps {
  api: ResearchApi;
  name: string;
  /** Go back to the library (phone), or close the pane (tablet). */
  onClose: () => void;
  /** Go to an address of the app: "/runs/r_67341871", "/runs?alpha=mom_demo". */
  onNavigate: (address: string) => void;
}

export function AlphaDetail({ api, name, onClose, onNavigate }: AlphaDetailProps) {
  const active = useActive();
  const resource = useResource((signal) => api.alpha(name, signal), {
    now: nowIso,
    isEmpty: (detail) => detail.latest === null && detail.runs.length === 0,
  });
  useRefreshOnReturn(active, resource.refresh);
  return <AlphaDetailView name={name} state={resource.state} onClose={onClose} onRetry={resource.retry} onAddress={onNavigate} />;
}
