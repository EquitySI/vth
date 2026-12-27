import type { ReactNode } from "react";
import { Button, RowIcon, Screen, Stack, type GroupRow, type IconName } from "../../design/primitives";
import { useBeside } from "../shared/BesideList";

// What every page of the app's Settings has: the title, the way back to the list (none where the list is beside it) and, on
// a page of choices, its Reset.

export interface SettingsPageProps {
  title: string;
  onBack: () => void;
  /** Puts the page's own choices back; off while there is nothing to put back. */
  reset?: { label: string; off: boolean; onPress: () => void } | undefined;
  children: ReactNode;
}

export function SettingsPage({ title, onBack, reset, children }: SettingsPageProps) {
  const beside = useBeside();
  return (
    <Screen title={title} large back={beside ? undefined : { label: "Back to Settings", onPress: onBack }}>
      <Stack gap={5}>
        {children}
        {reset ? (
          <Stack direction="row" wrap>
            <Button variant="secondary" icon="refresh" label={reset.label} disabled={reset.off} onPress={reset.onPress} />
          </Stack>
        ) : null}
      </Stack>
    </Screen>
  );
}

/** A setting no computer can serve today: it is named, it says so, and it cannot be pressed. */
export function soonRow(id: string, icon: IconName, title: string, why: string): GroupRow {
  return { id, lead: <RowIcon name={icon} />, title, second: "Not available yet", meta: why, wrap: true, muted: true };
}
