import React from "react";
import { useOpenAddress } from "../../src/screens/app-shell/AppShell";
import { Overview } from "../../src/screens/overview/Overview";
import { HaltProvider, useHalt } from "../../src/screens/trading-shared/useHalt";
import { useLiveApi } from "../../src/screens/trading-shared/useLiveApi";

// Home: its live accounts get Halt back (NEXT-52). The sheet is the one Live and the account open.
export default function HomeRoute() {
  const halt = useHalt(useLiveApi());
  return (
    <HaltProvider value={halt}>
      <Overview onOpen={useOpenAddress()} />
    </HaltProvider>
  );
}
