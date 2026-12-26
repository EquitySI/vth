import React from "react";
import { useLocalSearchParams } from "expo-router";
import { useOpenAddress } from "../../../src/screens/app-shell/AppShell";
import { RunDetail } from "../../../src/screens/run-detail/RunDetail";
import { InTabs } from "../../../src/screens/shared/routeChrome";
import { Runs } from "../../../src/screens/runs/Runs";
import { useResearchApi } from "../../../src/screens/runs/useResearch";
import { useDevice } from "../../../src/design/primitives";

// A tablet opens the run beside the list of runs; a phone gives it a screen of its own with Back.
function RunPage({ id }: { id: string }) {
  const api = useResearchApi();
  const open = useOpenAddress();
  const { widthClass } = useDevice();
  if (widthClass === "tablet" || !api) {
    return <Runs api={api} onNavigate={open} open={id} />;
  }
  return <RunDetail api={api} id={id} onNavigate={open} />;
}

export default function RunDetailRoute() {
  const { id } = useLocalSearchParams<{ id: string }>();
  return (
    <InTabs>
      <RunPage key={String(id)} id={String(id ?? "")} />
    </InTabs>
  );
}
