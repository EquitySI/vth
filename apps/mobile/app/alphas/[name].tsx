import React from "react";
import { useLocalSearchParams } from "expo-router";
import { useDevice } from "../../src/design/primitives";
import { AlphaDetail } from "../../src/screens/alpha-detail/AlphaDetail";
import { useOpenAddress } from "../../src/screens/app-shell/AppShell";
import { Alphas } from "../../src/screens/alphas/Alphas";
import { OutsideTabs, useBack } from "../../src/screens/shared/routeChrome";
import { useResearchApi } from "../../src/screens/runs/useResearch";

// A tablet opens the alpha beside the library; a phone gives it a screen of its own with Back.
function AlphaPage({ name }: { name: string }) {
  const api = useResearchApi();
  const open = useOpenAddress();
  const back = useBack("/research");
  const { widthClass } = useDevice();
  if (widthClass === "tablet" || !api) {
    return <Alphas api={api} onNavigate={open} open={name} />;
  }
  return <AlphaDetail api={api} name={name} onClose={back} onNavigate={open} />;
}

export default function AlphaDetailRoute() {
  const { name } = useLocalSearchParams<{ name: string }>();
  return (
    <OutsideTabs>
      <AlphaPage key={String(name)} name={String(name ?? "")} />
    </OutsideTabs>
  );
}
