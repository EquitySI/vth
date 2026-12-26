import React from "react";
import { useOpenAddress } from "../../../src/screens/app-shell/AppShell";
import { SchedulesPlace } from "../../../src/screens/app-shell/PlainPlaces";
import { InTabs } from "../../../src/screens/shared/routeChrome";

export default function SchedulesRoute() {
  return (
    <InTabs>
      <SchedulesPlace onOpen={useOpenAddress()} />
    </InTabs>
  );
}
