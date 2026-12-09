import { EmptyState, GroupCard, Screen, Text, useDevice } from "../../design/primitives";

// A link to a screen the phone and the tablet do not have (Spec 16 section 15): it says so and leads
// to something the app does have. The PC-only table is Spec 16 section 12.2.

export function OpenOnPc({ title, why, onHome }: { title: string; why: string; onHome: () => void }) {
  const app = useDevice().platform === "app";
  const message = (
    <EmptyState icon="monitor" title="Open this on the PC" action={{ label: "Back to Home", onPress: onHome, variant: "secondary" }}>
      <Text tone="muted">{why}</Text>
    </EmptyState>
  );
  return (
    <Screen title={title} large>
      {app ? <GroupCard>{message}</GroupCard> : message}
    </Screen>
  );
}
