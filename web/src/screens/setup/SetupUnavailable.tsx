import { EmptyState, Screen, Text } from "../../design/primitives";

// S-32 in a browser: Setup is only in the desktop app (Spec 16 section 12.2 row 35, 12.4). The web is served
// by a vth that is already running, so there is nothing to choose; the page says where Setup is.

export function SetupUnavailable({ onHome }: { onHome: () => void }) {
  return (
    <Screen title="Setup">
      <EmptyState
        icon="monitor"
        title="Setup is in the desktop app"
        action={{ label: "Back to Overview", onPress: onHome, variant: "secondary" }}
      >
        <Text tone="muted">
          This page is served by a vth that is already running, so there is no program to choose. Open the desktop app
          to choose the vth program and the home folder.
        </Text>
      </EmptyState>
    </Screen>
  );
}
