import { useState } from "react";
import type { Transport } from "../../api/transport";
import { useConnection } from "../../connection/provider";
import { OnComputer } from "../shared/OnComputer";
import { useActive } from "../shared/active";
import { nowIso, useRefreshOnLink, useRefreshOnReturn } from "../shared/refresh";
import { useResource } from "../shared/resource";
import { UsageView } from "./UsageView";
import { readUsage } from "./client";
import { USAGE_MS, isUnused, type UsagePeriod } from "./usage";

// Usage over the paired computer (`/usage`): the sums of its stored turns, read again on return and every 30 s while it is in
// front. It changes nothing.

export function Usage() {
  return <OnComputer place="usage">{(transport) => <UsagePlace transport={transport} />}</OnComputer>;
}

function UsagePlace({ transport }: { transport: Transport }) {
  const [period, setPeriod] = useState<UsagePeriod>("today");
  const active = useActive();
  const { state: link } = useConnection();
  const { state, refresh, retry } = useResource((signal) => readUsage(transport, new Date(), signal), { now: nowIso, isEmpty: isUnused, ...(active ? { refreshMs: USAGE_MS } : {}) });
  useRefreshOnReturn(active, refresh);
  useRefreshOnLink(link === "connected", refresh);
  return <UsageView state={state} period={period} onPeriod={setPeriod} onRetry={state.data === null ? retry : refresh} />;
}
