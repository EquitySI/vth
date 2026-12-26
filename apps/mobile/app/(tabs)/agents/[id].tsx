import { useLocalSearchParams } from "expo-router";
import { AgentsScreen } from "../../../src/screens/agents/AgentsScreen";

// `/agents/<id>` opens one agent; `?tab=` names the page of it.
export default function AgentRoute() {
  const { id, tab, created } = useLocalSearchParams<{ id: string; tab?: string; created?: string }>();
  return <AgentsScreen address={{ id: String(id), tab, created }} />;
}
