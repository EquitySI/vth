import React from "react";
import { useOpenAddress } from "../../src/screens/app-shell/AppShell";
import { Alphas } from "../../src/screens/alphas/Alphas";
import { useResearchApi } from "../../src/screens/runs/useResearch";

// Research opens on its first view, the library of alphas (S-04); Runs and Data are the other two views.
export default function ResearchRoute() {
  return <Alphas api={useResearchApi()} onNavigate={useOpenAddress()} />;
}
