import { useMemo } from "react";
import { createResearchApi, type ResearchApi } from "../../api/research";
import { useConnection } from "../../connection/provider";

// The reads of the research screens over the paired PC, and the shared helpers those screens import from here.

export { useActive } from "../shared/active";
export { nowIso, unpaired, useRefreshOnReturn } from "../shared/refresh";

/** The reads of the section, or null while no PC is paired. */
export function useResearchApi(): ResearchApi | null {
  const { transport } = useConnection();
  return useMemo(() => (transport ? createResearchApi(transport) : null), [transport]);
}
