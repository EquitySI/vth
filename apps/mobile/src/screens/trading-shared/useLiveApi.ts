import { useMemo } from "react";
import { createLiveApi, type LiveApi } from "../../api/live";
import { useConnection } from "../../connection/provider";

/** The Live tab's reads and its one write over the paired PC, or null while none is paired. The halt names this device. */
export function useLiveApi(): LiveApi | null {
  const { transport, pairing } = useConnection();
  const deviceName = pairing?.deviceName ?? "";
  return useMemo(() => (transport ? createLiveApi(transport, deviceName) : null), [transport, deviceName]);
}
