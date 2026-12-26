import { useConnection } from "../../connection/provider";
import { EmptyState, Screen } from "../../design/primitives";

// The start of the app while the secure storage of the device does not answer. The pairings are still there, so this is not
// Pair: it is tried again here, and by itself when the app comes back to the front.

export function PairingsUnreadable() {
  const { reload } = useConnection();
  return (
    <Screen title="Computers">
      <EmptyState icon="lock" title="The pairings cannot be read now" action={{ label: "Try again", onPress: () => void reload() }}>
        This device did not open its secure storage. Your computers are still paired: unlock the device and try again. If it stays so, restart the device.
      </EmptyState>
    </Screen>
  );
}
