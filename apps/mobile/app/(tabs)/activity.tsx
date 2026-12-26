import React, { useMemo } from "react";
import { useRouter } from "expo-router";
import { useConnection } from "../../src/connection/provider";
import { useAlertCounts } from "../../src/features/alerts/AlertCountsProvider";
import { Alerts } from "../../src/screens/alerts/Alerts";
import { createAlertsApi } from "../../src/screens/alerts/alertsApi";
import { InTabs } from "../../src/screens/shared/routeChrome";

const UNREACHABLE = new Set(["reconnecting", "unreachable", "offline"]);

// Activity shows the alerts (S-37): the list over the counts the app already polls, and a link that opens through the link table.
export default function ActivityRoute() {
  const { transport, state } = useConnection();
  const { counts, refresh } = useAlertCounts();
  const router = useRouter();
  const api = useMemo(() => (transport ? createAlertsApi(transport) : null), [transport]);
  return (
    <InTabs>
      <Alerts
        api={api}
        counts={counts}
        onRead={() => void refresh()}
        dimmed={UNREACHABLE.has(state)}
        onOpenRoute={(route) => router.push(route as never)}
      />
    </InTabs>
  );
}
