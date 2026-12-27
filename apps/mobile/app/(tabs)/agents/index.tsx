import { useLocalSearchParams } from "expo-router";
import { AgentsScreen } from "../../../src/screens/agents/AgentsScreen";

// `/agents` lists the agents; `/agents?new=1` opens New agent over the list.
export default function AgentsRoute() {
  const { new: fresh } = useLocalSearchParams<{ new?: string }>();
  return <AgentsScreen address={{ new: fresh }} />;
}
