import React from "react";
import { useLocalSearchParams } from "expo-router";
import { useOpenAddress } from "../../../src/screens/app-shell/AppShell";
import { InTabs } from "../../../src/screens/shared/routeChrome";
import { Runs } from "../../../src/screens/runs/Runs";
import { useResearchApi } from "../../../src/screens/runs/useResearch";

export default function RunsRoute() {
  const { alpha } = useLocalSearchParams<{ alpha?: string }>();
  return (
    <InTabs>
      <Runs key={alpha ?? ""} api={useResearchApi()} onNavigate={useOpenAddress()} {...(alpha ? { filters: { alpha } } : {})} />
    </InTabs>
  );
}
