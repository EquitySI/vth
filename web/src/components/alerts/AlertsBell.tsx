import type { AlertCountsState } from "../../api/alerts";
import { AlertBell, BarLink } from "../../design/primitives";

// The alerts bell of the top bar (Spec 16 sections 14.1 and 18.34): the unread count in the colour of the worst unread
// severity. No count until the first answer. Another failure than FORBIDDEN_COMMAND shows `-` with the error as its
// tooltip, and the bell is hidden while the PC runs a vth without alerts.

export interface AlertsBellProps {
  state: AlertCountsState;
  /** Open an address of the app: the Alerts page. */
  onOpen: (address: string) => void;
}

export function AlertsBell({ state, onOpen }: AlertsBellProps) {
  if (state.forbidden) {
    return null;
  }
  if (state.failure !== null) {
    return (
      <BarLink icon="bell" text="Alerts -" short="-" tone="warning" title={`Alerts -, not available: ${state.failure}`} href="/alerts" onPress={() => onOpen("/alerts")} />
    );
  }
  return <AlertBell inline unread={state.counts?.unread ?? 0} worst={state.counts?.worst ?? null} onPress={() => onOpen("/alerts")} />;
}
