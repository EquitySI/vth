import React from "react";
import { useOpenAddress } from "../../src/screens/app-shell/AppShell";
import { useNamedComputer } from "../../src/screens/app-shell/computers";
import { InTabs } from "../../src/screens/shared/routeChrome";
import { TradingLive } from "../../src/screens/trading-live/TradingLive";
import { useLiveApi } from "../../src/screens/trading-shared/useLiveApi";

// Live (S-43): one card for each account. Paper and Accounts are the other views of the tab.
export default function LiveRoute() {
  return (
    <InTabs>
      <TradingLive api={useLiveApi()} navigate={useOpenAddress()} computer={useNamedComputer()} />
    </InTabs>
  );
}
