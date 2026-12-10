import { useState } from "react";
import type { ResearchApi } from "../../api/research";
import { useDevice } from "../../design/primitives";
import { DatasetDetail } from "../dataset-detail/DatasetDetail";
import { nowIso, unpaired, useActive, useRefreshOnReturn } from "../runs/useResearch";
import { useResource } from "../shared/resource";
import { DatasetsView } from "./DatasetsView";

// S-12 as a container: loads `data list`. The dataset that is open is S-13: the pane beside the list on a tablet; a
// phone goes to its own screen (`/datasets/<id>`).

export interface DatasetsProps {
  api: ResearchApi | null;
  onNavigate: (address: string) => void;
  /** The dataset to show first where the address is its own (`/datasets/<id>` on a tablet). */
  open?: string | null;
}

export function Datasets({ api, onNavigate, open: opening = null }: DatasetsProps) {
  const { widthClass } = useDevice();
  const [open, setOpen] = useState<string | null>(opening);
  const active = useActive();
  const resource = useResource((signal) => (api ? api.datasets(signal).then((items) => ({ items })) : unpaired()), {
    now: nowIso,
    isEmpty: (data) => data.items.length === 0,
  });
  useRefreshOnReturn(active, resource.refresh);
  const onOpen = (id: string) => {
    if (widthClass === "tablet") {
      setOpen(id);
    } else {
      onNavigate(`/datasets/${encodeURIComponent(id)}`);
    }
  };
  return (
    <DatasetsView
      state={resource.state}
      open={open}
      {...(open && api ? { detail: <DatasetDetail key={open} api={api} id={open} onClose={() => setOpen(null)} /> } : {})}
      onOpen={onOpen}
      onRetry={resource.retry}
    />
  );
}
