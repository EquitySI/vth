import type { Alert } from "../../design/contract/alerts";
import type { ScreenState } from "../../design/contract/common";
import { EmptyState, Notice, Screen, Skeleton, Stack, Text } from "../../design/primitives";
import { AlertDetail } from "./AlertDetail";

// The alert in the other pane of the PC (Spec 16 section 18.34: with two panes, the selected alert's detail in the
// other pane). A pure view of one alert: loading, gone (deleted or replaced by a newer alert), failed, or in full.

export interface AlertDetailViewProps {
  /** The alert, or null when the PC no longer holds it. */
  state: ScreenState<Alert | null>;
  onOpen: (alert: Alert) => void;
  onRetry: () => void;
}

export function AlertDetailView({ state, onOpen, onRetry }: AlertDetailViewProps) {
  if (state.status === "loading") {
    return (
      <Screen title="Alert" subtitle="Loading the alert">
        <Skeleton label="Loading the alert" slow={state.slow} shape="detail" rows={4} />
      </Screen>
    );
  }
  if (state.status === "error" || (state.status !== "empty" && !state.data)) {
    return (
      <Screen title="Alert">
        <Notice tone="danger" title="The alert did not load" action={{ label: "Retry", onPress: onRetry }}>
          <Stack gap={1}>
            <Text>{state.error?.message ?? "The server did not answer."}</Text>
          </Stack>
        </Notice>
      </Screen>
    );
  }
  if (state.status === "empty" || !state.data) {
    return (
      <Screen title="Alert">
        <EmptyState icon="bell" title="This alert is gone">
          <Text tone="muted">It was deleted, or a newer alert of the same kind replaced it. Pick another from the list.</Text>
        </EmptyState>
      </Screen>
    );
  }
  const alert = state.data;
  return <AlertDetail alert={alert} platform="pc" onOpen={() => onOpen(alert)} />;
}
