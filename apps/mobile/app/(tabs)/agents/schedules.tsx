import { useLocalSearchParams } from "expo-router";
import { SchedulesScreen } from "../../../src/screens/schedules/SchedulesScreen";

export default function SchedulesRoute() {
  const { schedule, add, agent } = useLocalSearchParams<{ schedule?: string; add?: string; agent?: string }>();
  return <SchedulesScreen address={{ schedule, add, agent }} />;
}
