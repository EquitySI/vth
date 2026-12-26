import React from "react";
import { useOpenAddress } from "../../src/screens/app-shell/AppShell";
import { Alphas } from "../../src/screens/alphas/Alphas";
import { OutsideTabs } from "../../src/screens/shared/routeChrome";
import { useResearchApi } from "../../src/screens/runs/useResearch";

export default function AlphasRoute() {
  return (
    <OutsideTabs>
      <Alphas api={useResearchApi()} onNavigate={useOpenAddress()} />
    </OutsideTabs>
  );
}
