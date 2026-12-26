import React from "react";
import { Paper } from "../../src/screens/paper/Paper";
import { InTabs } from "../../src/screens/shared/routeChrome";
import { useLiveApi } from "../../src/screens/trading-shared/useLiveApi";

// Paper (S-17): the paper session, its equity and its controls.
export default function PaperRoute() {
  return (
    <InTabs>
      <Paper api={useLiveApi()} />
    </InTabs>
  );
}
