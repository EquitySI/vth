import React from "react";
import { UsagePlace } from "../../src/screens/app-shell/PlainPlaces";
import { InTabs } from "../../src/screens/shared/routeChrome";

export default function UsageRoute() {
  return (
    <InTabs>
      <UsagePlace />
    </InTabs>
  );
}
