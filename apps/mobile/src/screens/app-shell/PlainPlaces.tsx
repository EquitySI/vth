import { PaneHint, Screen } from "../../design/primitives";

// Two places whose own screens are still to come: Schedules leads to the agents, which keep them, and Usage says so.

export function SchedulesPlace({ onOpen }: { onOpen: (address: string) => void }) {
  return (
    <Screen title="Schedules" large host>
      <PaneHint icon="calendar" title="Every agent has its own schedules" action={{ label: "Open Agents", onPress: () => onOpen("/agents") }}>
        Open an agent to see what it runs and when.
      </PaneHint>
    </Screen>
  );
}

export function UsagePlace() {
  return (
    <Screen title="Usage" large host>
      <PaneHint icon="chart" title="Not available yet">
        What your agents use will be here.
      </PaneHint>
    </Screen>
  );
}
