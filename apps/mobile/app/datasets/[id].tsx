import React from "react";
import { useLocalSearchParams } from "expo-router";
import { useDevice } from "../../src/design/primitives";
import { useOpenAddress } from "../../src/screens/app-shell/AppShell";
import { DatasetDetail } from "../../src/screens/dataset-detail/DatasetDetail";
import { Datasets } from "../../src/screens/datasets/Datasets";
import { OutsideTabs, useBack } from "../../src/screens/shared/routeChrome";
import { useResearchApi } from "../../src/screens/runs/useResearch";

// A tablet opens the dataset beside the list; a phone gives it a screen of its own with Back.
function DatasetPage({ id }: { id: string }) {
  const api = useResearchApi();
  const open = useOpenAddress();
  const back = useBack("/datasets");
  const { widthClass } = useDevice();
  if (widthClass === "tablet" || !api) {
    return <Datasets api={api} onNavigate={open} open={id} />;
  }
  return <DatasetDetail api={api} id={id} onClose={back} />;
}

export default function DatasetDetailRoute() {
  const { id } = useLocalSearchParams<{ id: string }>();
  return (
    <OutsideTabs>
      <DatasetPage key={String(id)} id={String(id ?? "")} />
    </OutsideTabs>
  );
}
