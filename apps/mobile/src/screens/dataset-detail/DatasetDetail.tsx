import type { ResearchApi } from "../../api/research";
import { nowIso, useActive, useRefreshOnReturn } from "../runs/useResearch";
import { useResource } from "../shared/resource";
import { DatasetDetailView } from "./DatasetDetailView";

// S-13 as a container: loads `data show`. The rows and the statistics are read by the parts that draw them, so a slow
// `data stats` (it can take 30 s) never holds the rest of the screen back.

export interface DatasetDetailProps {
  api: ResearchApi;
  id: string;
  /** Go back to the list (phone), or close the pane (tablet). */
  onClose: () => void;
}

export function DatasetDetail({ api, id, onClose }: DatasetDetailProps) {
  const active = useActive();
  const resource = useResource((signal) => api.dataset(id, signal), { now: nowIso });
  useRefreshOnReturn(active, resource.refresh);
  return <DatasetDetailView api={api} id={id} state={resource.state} onClose={onClose} onRetry={resource.retry} />;
}
