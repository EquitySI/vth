import { useLocalSearchParams } from "expo-router";
import React from "react";
import { SchedulesScreen } from "../../../src/screens/schedules/SchedulesScreen";
import { InTabs } from "../../../src/screens/shared/routeChrome";

export default function SchedulesRoute() {
  const { schedule, add, agent } = useLocalSearchParams<{ schedule?: string; add?: string; agent?: string }>();
  return (
    <InTabs>
      <SchedulesScreen address={{ schedule, add, agent }} />
    </InTabs>
  );
}
