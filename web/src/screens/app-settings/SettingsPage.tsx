import type { ReactNode } from "react";
import { Screen, Stack } from "../../design/primitives";

/** What every page of Settings has below 1 024 px: its title and the way back to the list. */
export function SettingsPage({ title, onBack, children }: { title: string; onBack: () => void; children: ReactNode }) {
  return (
    <Screen title={title} large back={{ label: "Back to Settings", onPress: onBack }}>
      <Stack gap={5}>{children}</Stack>
    </Screen>
  );
}
