import { PaneHint, Screen } from "../../design/primitives";

// The place whose own screen is still to come says so.

export function UsagePlace() {
  return (
    <Screen title="Usage" large host>
      <PaneHint icon="chart" title="Not available yet">
        What your agents use will be here.
      </PaneHint>
    </Screen>
  );
}
