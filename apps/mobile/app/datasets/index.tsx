import React from "react";
import { useOpenAddress } from "../../src/screens/app-shell/AppShell";
import { Datasets } from "../../src/screens/datasets/Datasets";
import { OutsideTabs } from "../../src/screens/shared/routeChrome";
import { useResearchApi } from "../../src/screens/runs/useResearch";

export default function DatasetsRoute() {
  return (
    <OutsideTabs>
      <Datasets api={useResearchApi()} onNavigate={useOpenAddress()} />
    </OutsideTabs>
  );
}
