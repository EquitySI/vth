import { useLocalSearchParams } from "expo-router";
import React from "react";
import { Activity } from "../../src/screens/activity/Activity";
import { filterOf } from "../../src/screens/activity/activity";
import { InTabs } from "../../src/screens/shared/routeChrome";

// Activity (S-37): `?filter=unread|needs`, and one item at `?item=<id>`; `?alert=<id>` is an alert's address of the web.
export default function ActivityRoute() {
  const { filter, item, alert } = useLocalSearchParams<{ filter?: string; item?: string; alert?: string }>();
  return (
    <InTabs>
      <Activity address={{ filter: filterOf(filter), item: item || alert || undefined }} />
    </InTabs>
  );
}
