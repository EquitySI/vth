import React from "react";
import { useLocalSearchParams } from "expo-router";
import { AgentsScreen } from "../../../src/screens/agents/AgentsScreen";
import { InTabs } from "../../../src/screens/shared/routeChrome";

// `/agents/<id>` opens one agent; `?tab=` names the page of it.
export default function AgentRoute() {
  const { id, tab, created } = useLocalSearchParams<{ id: string; tab?: string; created?: string }>();
  return (
    <InTabs>
      <AgentsScreen address={{ id: String(id), tab, created }} />
    </InTabs>
  );
}
