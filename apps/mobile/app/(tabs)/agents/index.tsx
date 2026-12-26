import React from "react";
import { useLocalSearchParams } from "expo-router";
import { AgentsScreen } from "../../../src/screens/agents/AgentsScreen";
import { InTabs } from "../../../src/screens/shared/routeChrome";

// `/agents` lists the agents; `/agents?new=1` opens New agent over the list.
export default function AgentsRoute() {
  const { new: fresh } = useLocalSearchParams<{ new?: string }>();
  return (
    <InTabs>
      <AgentsScreen address={{ new: fresh }} />
    </InTabs>
  );
}
