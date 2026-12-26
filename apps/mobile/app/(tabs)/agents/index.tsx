import React from "react";
import { useOpenAddress } from "../../../src/screens/app-shell/AppShell";
import { Bots } from "../../../src/screens/bots/Bots";
import { useBotsApi } from "../../../src/screens/bots/useBots";
import { InTabs } from "../../../src/screens/shared/routeChrome";

export default function AgentsRoute() {
  return (
    <InTabs>
      <Bots api={useBotsApi()} navigate={useOpenAddress()} />
    </InTabs>
  );
}
