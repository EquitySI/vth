import React, { useMemo } from "react";
import { useRouter } from "expo-router";
import { useConnection } from "../src/connection/provider";
import { useAlertCounts } from "../src/features/alerts/AlertCountsProvider";
import { Alerts } from "../src/screens/alerts/Alerts";
import { createAlertsApi } from "../src/screens/alerts/alertsApi";
import { OutsideTabs, useBack } from "../src/screens/runs/RouteChrome";

const UNREACHABLE = new Set(["reconnecting", "unreachable", "offline"]);

// Alerts (S-37): the list over the counts the app already polls, and a link that opens through the link table.
export default function AlertsRoute() {
  const { transport, state } = useConnection();
  const { counts, refresh } = useAlertCounts();
  const router = useRouter();
  const back = useBack("/");
  const api = useMemo(() => (transport ? createAlertsApi(transport) : null), [transport]);
  return (
    <OutsideTabs>
      <Alerts
        api={api}
        counts={counts}
        onRead={() => void refresh()}
        dimmed={UNREACHABLE.has(state)}
        onOpenRoute={(route) => router.push(route as never)}
        onBack={back}
      />
    </OutsideTabs>
  );
}
