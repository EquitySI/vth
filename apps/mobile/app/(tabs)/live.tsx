import { useLocalSearchParams } from "expo-router";
import React from "react";
import { InTabs } from "../../src/screens/shared/routeChrome";
import { LiveScreen } from "../../src/screens/trading-live/LiveScreen";

// Live (S-43), with one account at `?account=<key>`.
export default function LiveRoute() {
  const { account } = useLocalSearchParams<{ account?: string }>();
  return (
    <InTabs>
      <LiveScreen account={account || undefined} />
    </InTabs>
  );
}
