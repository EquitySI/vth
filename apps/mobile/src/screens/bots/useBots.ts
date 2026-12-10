import { useMemo } from "react";
import { createBotsApi, type BotsApi } from "../../api/bots";
import { useConnection } from "../../connection/provider";

/** The reads of the Bots tab over the paired PC, or null while no PC is paired. */
export function useBotsApi(): BotsApi | null {
  const { transport } = useConnection();
  return useMemo(() => (transport ? createBotsApi(transport) : null), [transport]);
}
