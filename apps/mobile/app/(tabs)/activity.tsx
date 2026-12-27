import { useLocalSearchParams } from "expo-router";
import { Activity } from "../../src/screens/activity/Activity";
import { filterOf } from "../../src/screens/activity/activity";

// Activity (S-37): `?filter=unread|needs`, and one item at `?item=<id>`; `?alert=<id>` is an alert's address of the web.
export default function ActivityRoute() {
  const { filter, item, alert } = useLocalSearchParams<{ filter?: string; item?: string; alert?: string }>();
  return <Activity address={{ filter: filterOf(filter), item: item || alert || undefined }} />;
}
